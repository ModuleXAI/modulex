"""
Index Utilities for Production-Safe Index Creation

This module provides utilities for creating database indexes from SQLAlchemy models
with CONCURRENTLY support for production environments.

Author: ModuleX Team
Date: 2025-10-28
"""
import logging
from sqlalchemy import text, inspect
from sqlalchemy.schema import CreateIndex
from typing import Optional

logger = logging.getLogger(__name__)


async def index_exists(conn, index_name: str) -> bool:
    """
    Check if an index already exists in the database.

    Args:
        conn: SQLAlchemy async connection
        index_name: Name of the index to check

    Returns:
        bool: True if index exists, False otherwise
    """
    result = await conn.execute(
        text("""
            SELECT EXISTS (
                SELECT 1 FROM pg_indexes
                WHERE indexname = :index_name
            )
        """),
        {"index_name": index_name}
    )
    return result.scalar()


async def create_index_concurrently(conn, index, table_name: str):
    """
    Create a single index using CONCURRENTLY (production-safe, no table locks).

    Args:
        conn: SQLAlchemy async connection
        index: SQLAlchemy Index object
        table_name: Name of the table

    Returns:
        bool: True if index was created, False if it already existed
    """
    index_name = index.name

    # Check if index already exists
    if await index_exists(conn, index_name):
        logger.info(f"⏭️  Index {index_name} already exists, skipping")
        return False

    # Build CREATE INDEX statement
    try:
        # Get base SQL from SQLAlchemy
        create_stmt = CreateIndex(index)
        index_sql = str(create_stmt.compile(
            dialect=conn.dialect,
            compile_kwargs={"literal_binds": True}
        ))

        # Add CONCURRENTLY keyword (safe for production)
        index_sql = index_sql.replace('CREATE INDEX', 'CREATE INDEX CONCURRENTLY IF NOT EXISTS')

        # Extract index info for logging
        info = index.info if hasattr(index, 'info') else {}
        priority = info.get('priority', 'N/A')
        impact = info.get('impact', 'N/A')

        logger.info(f"🔨 Creating index: {index_name}")
        logger.info(f"   Table: {table_name}")
        logger.info(f"   Priority: {priority}")
        logger.info(f"   Impact: {impact}")

        # Execute index creation
        # CONCURRENTLY requires autocommit mode (no transaction block)
        await conn.execute(text("COMMIT"))
        await conn.execute(text(index_sql))

        logger.info(f"✅ Index {index_name} created successfully")
        return True

    except Exception as e:
        logger.error(f"❌ Failed to create index {index_name}: {e}")
        raise


async def create_model_indexes_concurrently(engine, base_class, table_name: Optional[str] = None):
    """
    Create all indexes from SQLAlchemy models using CONCURRENTLY.

    This function extracts index definitions from model __table_args__ and creates
    them in the database using CREATE INDEX CONCURRENTLY, which is safe for
    production (no table locks).

    Args:
        engine: SQLAlchemy async engine
        base_class: SQLAlchemy Base class (e.g., Base from database.py)
        table_name: Optional table name to create indexes for (if None, creates for all tables)

    Returns:
        dict: Statistics about created/skipped indexes

    Example:
        from app.core.database import engine
        from app.models import Base

        stats = await create_model_indexes_concurrently(engine, Base)
        print(f"Created: {stats['created']}, Skipped: {stats['skipped']}")
    """
    stats = {
        'total': 0,
        'created': 0,
        'skipped': 0,
        'failed': 0
    }

    logger.info("=" * 80)
    logger.info("Creating Model Indexes (CONCURRENTLY)")
    logger.info("=" * 80)

    async with engine.connect() as conn:
        # Get all tables from Base metadata
        tables = base_class.metadata.sorted_tables

        # Filter by table_name if specified
        if table_name:
            tables = [t for t in tables if t.name == table_name]

        for table in tables:
            if not table.indexes:
                continue

            logger.info(f"\n📋 Table: {table.name}")
            logger.info(f"   Indexes: {len(table.indexes)}")

            for index in table.indexes:
                stats['total'] += 1

                try:
                    created = await create_index_concurrently(conn, index, table.name)
                    if created:
                        stats['created'] += 1
                    else:
                        stats['skipped'] += 1
                except Exception as e:
                    logger.error(f"   Error creating index {index.name}: {e}")
                    stats['failed'] += 1

    # Summary
    logger.info("\n" + "=" * 80)
    logger.info("Index Creation Summary")
    logger.info("=" * 80)
    logger.info(f"Total indexes: {stats['total']}")
    logger.info(f"✅ Created: {stats['created']}")
    logger.info(f"⏭️  Skipped (already exist): {stats['skipped']}")
    logger.info(f"❌ Failed: {stats['failed']}")

    return stats


async def drop_index_concurrently(conn, index_name: str):
    """
    Drop an index using CONCURRENTLY (production-safe, no table locks).

    Args:
        conn: SQLAlchemy async connection
        index_name: Name of the index to drop

    Returns:
        bool: True if index was dropped, False if it didn't exist
    """
    # Check if index exists
    if not await index_exists(conn, index_name):
        logger.info(f"⏭️  Index {index_name} does not exist, skipping drop")
        return False

    try:
        logger.info(f"🗑️  Dropping index: {index_name}")

        # Drop with CONCURRENTLY
        drop_sql = f"DROP INDEX CONCURRENTLY IF EXISTS {index_name}"

        # CONCURRENTLY requires autocommit mode
        await conn.execute(text("COMMIT"))
        await conn.execute(text(drop_sql))

        logger.info(f"✅ Index {index_name} dropped successfully")
        return True

    except Exception as e:
        logger.error(f"❌ Failed to drop index {index_name}: {e}")
        raise


async def verify_model_indexes(engine, base_class):
    """
    Verify that all indexes defined in models exist in the database.

    Args:
        engine: SQLAlchemy async engine
        base_class: SQLAlchemy Base class

    Returns:
        dict: Report of missing/existing indexes
    """
    report = {
        'total_expected': 0,
        'existing': [],
        'missing': []
    }

    async with engine.connect() as conn:
        for table in base_class.metadata.sorted_tables:
            for index in table.indexes:
                report['total_expected'] += 1

                if await index_exists(conn, index.name):
                    report['existing'].append(index.name)
                else:
                    report['missing'].append(index.name)

    # Print report
    logger.info("\n" + "=" * 80)
    logger.info("Index Verification Report")
    logger.info("=" * 80)
    logger.info(f"Total indexes expected: {report['total_expected']}")
    logger.info(f"✅ Existing: {len(report['existing'])}")
    logger.info(f"❌ Missing: {len(report['missing'])}")

    if report['missing']:
        logger.warning("\nMissing indexes:")
        for idx in report['missing']:
            logger.warning(f"  - {idx}")

    return report


async def list_all_indexes(engine, schema: str = 'public'):
    """
    List all indexes in the database with their sizes.

    Args:
        engine: SQLAlchemy async engine
        schema: Database schema (default: 'public')

    Returns:
        list: List of index information dictionaries
    """
    async with engine.connect() as conn:
        result = await conn.execute(
            text("""
                SELECT
                    schemaname,
                    tablename,
                    indexname,
                    pg_size_pretty(pg_relation_size(indexname::regclass)) as index_size,
                    idx_scan as scans,
                    idx_tup_read as tuples_read,
                    idx_tup_fetch as tuples_fetched
                FROM pg_indexes
                LEFT JOIN pg_stat_user_indexes USING (schemaname, tablename, indexname)
                WHERE schemaname = :schema
                ORDER BY tablename, indexname
            """),
            {"schema": schema}
        )

        indexes = []
        for row in result:
            indexes.append({
                'schema': row.schemaname,
                'table': row.tablename,
                'index': row.indexname,
                'size': row.index_size,
                'scans': row.scans,
                'tuples_read': row.tuples_read,
                'tuples_fetched': row.tuples_fetched
            })

        # Print summary
        logger.info("\n" + "=" * 80)
        logger.info(f"Database Indexes ({schema} schema)")
        logger.info("=" * 80)
        logger.info(f"Total indexes: {len(indexes)}\n")

        logger.info(f"{'Table':<40} {'Index':<45} {'Size':<10}")
        logger.info("-" * 95)
        for idx in indexes:
            logger.info(f"{idx['table']:<40} {idx['index']:<45} {idx['size']:<10}")

        return indexes
