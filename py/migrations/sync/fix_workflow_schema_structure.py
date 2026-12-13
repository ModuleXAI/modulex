"""
Fix Workflow Schema Structure

This migration normalizes all workflow_schema structures to the flat format
expected by WorkflowDefinition (Python backend).

Some workflows have a nested 'workflow' object inside workflow_schema:
- Nested: { workflow: { nodes, edges, metadata, ... } }
- Flat: { nodes, edges, metadata, ... }

This script converts nested structures to flat structures.
"""
import asyncio
import logging
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession
from sqlalchemy.orm import sessionmaker
import os
import json

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def fix_workflow_schema_structure():
    """
    Find and fix all workflows with nested 'workflow' structure.
    """
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        logger.error("DATABASE_URL not set")
        return

    # Convert to async URL
    if database_url.startswith("postgresql://"):
        database_url = database_url.replace("postgresql://", "postgresql+asyncpg://", 1)

    engine = create_async_engine(database_url)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as session:
        # Find all workflows
        result = await session.execute(
            text("SELECT id, name, workflow_schema FROM workflows")
        )
        workflows = result.fetchall()

        fixed_count = 0
        skipped_count = 0

        for row in workflows:
            workflow_id = row[0]
            workflow_name = row[1]
            schema = row[2]

            if not isinstance(schema, dict):
                logger.warning(f"Skipping {workflow_id} - schema is not a dict")
                skipped_count += 1
                continue

            # Check if schema has nested 'workflow' object
            if "workflow" in schema and isinstance(schema["workflow"], dict):
                nested_workflow = schema["workflow"]

                # Check if it's the problematic nested structure
                # (has nodes/edges inside 'workflow' instead of at root)
                if "nodes" in nested_workflow or "edges" in nested_workflow:
                    logger.info(f"Fixing workflow: {workflow_id} ({workflow_name})")

                    # Create flat structure by extracting from nested
                    flat_schema = {
                        "metadata": nested_workflow.get("metadata", schema.get("metadata", {})),
                        "config": nested_workflow.get("config", schema.get("config", {})),
                        "state_schema": nested_workflow.get("state_schema", schema.get("state_schema", {})),
                        "nodes": nested_workflow.get("nodes", []),
                        "edges": nested_workflow.get("edges", []),
                        "entry_point": nested_workflow.get("entry_point", "__start__"),
                    }

                    # Preserve any additional fields from root that aren't in workflow
                    for key in ["input_parameters", "end_points"]:
                        if key in nested_workflow:
                            flat_schema[key] = nested_workflow[key]
                        elif key in schema:
                            flat_schema[key] = schema[key]

                    # Update in database
                    await session.execute(
                        text("""
                            UPDATE workflows
                            SET workflow_schema = :schema,
                                updated_at = NOW()
                            WHERE id = :id
                        """),
                        {"id": workflow_id, "schema": json.dumps(flat_schema)}
                    )

                    fixed_count += 1
                    logger.info(f"  -> Fixed: {len(flat_schema.get('nodes', []))} nodes, "
                               f"{len(flat_schema.get('edges', []))} edges")
                else:
                    # Has 'workflow' key but it doesn't contain nodes/edges
                    # This might be a different use case
                    skipped_count += 1
            else:
                # Already flat structure
                skipped_count += 1

        await session.commit()

        logger.info("=" * 60)
        logger.info(f"Migration complete:")
        logger.info(f"  Fixed: {fixed_count} workflows")
        logger.info(f"  Skipped: {skipped_count} workflows (already flat or invalid)")
        logger.info("=" * 60)


async def verify_workflow_schemas():
    """
    Verify all workflow schemas are in flat format.
    """
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        logger.error("DATABASE_URL not set")
        return

    if database_url.startswith("postgresql://"):
        database_url = database_url.replace("postgresql://", "postgresql+asyncpg://", 1)

    engine = create_async_engine(database_url)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with async_session() as session:
        result = await session.execute(
            text("SELECT id, name, workflow_schema FROM workflows")
        )
        workflows = result.fetchall()

        issues = []
        for row in workflows:
            workflow_id = row[0]
            workflow_name = row[1]
            schema = row[2]

            if isinstance(schema, dict):
                if "workflow" in schema and isinstance(schema["workflow"], dict):
                    nested = schema["workflow"]
                    if "nodes" in nested or "edges" in nested:
                        issues.append({
                            "id": str(workflow_id),
                            "name": workflow_name,
                            "structure": "nested"
                        })
                elif "nodes" not in schema and "edges" not in schema:
                    issues.append({
                        "id": str(workflow_id),
                        "name": workflow_name,
                        "structure": "missing_nodes_edges"
                    })

        if issues:
            logger.warning(f"Found {len(issues)} workflows with issues:")
            for issue in issues:
                logger.warning(f"  - {issue['id']} ({issue['name']}): {issue['structure']}")
        else:
            logger.info("All workflows have correct flat structure!")

        return issues


if __name__ == "__main__":
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "verify":
        asyncio.run(verify_workflow_schemas())
    else:
        asyncio.run(fix_workflow_schema_structure())
