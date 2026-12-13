"""
Sync Missing Indexes Migration

SQLAlchemy's create_all() only creates tables/indexes if they don't exist.
If tables already exist but indexes were added later to models, they won't be created.

This script:
1. Gets all expected indexes from SQLAlchemy model definitions
2. Compares with existing indexes in the database
3. Creates any missing indexes

Safe to run on every startup - all operations are idempotent.

Author: ModuleX Team
Date: 2025-01
"""
import logging as _logging
startup_log = _logging.getLogger(__name__)

import logging
from sqlalchemy import text as sa_text, inspect
from sqlalchemy.schema import CreateIndex

logger = logging.getLogger(__name__)


async def sync_missing_indexes():
    """
    Sync missing indexes from SQLAlchemy models to database.

    This handles the case where:
    - Tables were created before certain indexes were added to models
    - create_all() was run but some indexes weren't created

    Safe to run on every deployment.
    """
    from app.core.database import engine
    from app.models import Base

    startup_log.debug("Local schema initialization step")

    try:
        async with engine.begin() as conn:
            # Get all existing indexes from database
            existing_indexes = await conn.execute(sa_text("""
                SELECT indexname, tablename
                FROM pg_indexes
                WHERE schemaname = 'public'
            """))
            existing_index_set = {row[0] for row in existing_indexes.fetchall()}

            # Get all expected indexes from SQLAlchemy models
            missing_indexes = []

            for table in Base.metadata.tables.values():
                for index in table.indexes:
                    if index.name not in existing_index_set:
                        missing_indexes.append(index)

            if not missing_indexes:
                startup_log.debug("Local schema initialization step")
                return

            startup_log.debug("Local schema initialization step")

            # Create missing indexes
            for index in missing_indexes:
                try:
                    # Generate CREATE INDEX statement
                    create_stmt = CreateIndex(index)

                    # Execute using run_sync for DDL
                    def create_index(sync_conn):
                        sync_conn.execute(create_stmt)

                    await conn.run_sync(create_index)
                    startup_log.debug("Local schema initialization step")

                except Exception as e:
                    error_str = str(e).lower()
                    if "already exists" in error_str:
                        startup_log.debug("Local schema initialization step")
                    else:
                        startup_log.warning("Local schema initialization step")

            startup_log.debug("Local schema initialization step")

    except Exception as e:
        startup_log.warning("Local schema initialization step")
        # Non-critical - indexes improve performance but aren't required
        import traceback
        startup_log.debug("Local schema initialization step")


async def get_missing_indexes_report():
    """
    Get a detailed report of missing indexes (for debugging).

    Returns:
        dict with missing_indexes list and counts
    """
    from app.core.database import engine
    from app.models import Base

    result = {
        "missing_indexes": [],
        "existing_count": 0,
        "expected_count": 0,
        "missing_count": 0
    }

    try:
        async with engine.begin() as conn:
            # Get existing indexes
            existing_indexes = await conn.execute(sa_text("""
                SELECT indexname, tablename
                FROM pg_indexes
                WHERE schemaname = 'public'
            """))
            existing_index_set = {row[0] for row in existing_indexes.fetchall()}
            result["existing_count"] = len(existing_index_set)

            # Count expected indexes and find missing ones
            expected_count = 0
            for table in Base.metadata.tables.values():
                for index in table.indexes:
                    expected_count += 1
                    if index.name not in existing_index_set:
                        result["missing_indexes"].append({
                            "name": index.name,
                            "table": index.table.name,
                            "columns": [col.name for col in index.columns]
                        })

            result["expected_count"] = expected_count
            result["missing_count"] = len(result["missing_indexes"])

    except Exception as e:
        result["error"] = str(e)

    return result


if __name__ == "__main__":
    import asyncio

    async def main():
        # For testing - run sync directly
        await sync_missing_indexes()

        # Print report
        report = await get_missing_indexes_report()
        startup_log.debug("Local schema initialization step")
        startup_log.debug("Local schema initialization step")
        startup_log.debug("Local schema initialization step")
        startup_log.debug("Local schema initialization step")

        if report.get("missing_indexes"):
            startup_log.debug("Local schema initialization step")
            for idx in report["missing_indexes"]:
                startup_log.debug("Local schema initialization step")

    asyncio.run(main())
