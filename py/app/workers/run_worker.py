#!/usr/bin/env python3
"""
Run Procrastinate Worker

Starts the background job worker for processing Knowledge Base document ingestion.

Usage:
    # From project root
    python -m app.workers.run_worker

    # Or with procrastinate CLI
    procrastinate worker --app=app.workers.procrastinate_app

    # Run specific queue
    python -m app.workers.run_worker --queue=ingest

Author: ModuleX Team
Date: 2025-01-XX
"""
import asyncio
import logging
import argparse
import signal
import sys
from pathlib import Path

# Add parent directory for imports
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.workers.procrastinate_app import app

from app.core.safe_logging import configure_logging

logger = logging.getLogger(__name__)


async def run_worker(
    queues: list[str] = None,
    concurrency: int = 5,
):
    """
    Run the procrastinate worker.

    Args:
        queues: List of queue names to process (None = all queues)
        concurrency: Number of concurrent jobs to process
    """
    logger.info("=" * 60)
    logger.info("ModuleX Background Worker")
    logger.info("=" * 60)
    logger.info(f"Queues: {queues or 'all'}")
    logger.info(f"Concurrency: {concurrency}")
    logger.info("=" * 60)

    # Handle shutdown signals
    shutdown_event = asyncio.Event()

    def signal_handler(sig, frame):
        logger.info(f"Received signal {sig}, shutting down...")
        shutdown_event.set()

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    try:
        async with app.open_async():
            # Run worker
            await app.run_worker_async(
                queues=queues,
                concurrency=concurrency,
                wait=True,
            )
    except asyncio.CancelledError:
        logger.info("Worker cancelled")
    except Exception as e:
        logger.exception(f"Worker error: {e}")
        raise
    finally:
        logger.info("Worker stopped")


async def setup_schema():
    """
    Set up procrastinate database schema using SQLAlchemy.

    Note: We use SQLAlchemy instead of aiopg because:
    1. Azure PostgreSQL has SSL compatibility issues with aiopg's connection string
    2. Azure PostgreSQL doesn't allow CREATE EXTENSION plpgsql (it's already installed)
    """
    logger.info("Setting up procrastinate schema via SQLAlchemy...")

    try:
        # Import SQLAlchemy engine from our core database module
        from app.core.database import engine
        from sqlalchemy import text as sa_text
        from procrastinate.schema import SchemaManager
        import re

        # Get schema SQL from procrastinate
        schema_manager = SchemaManager(connector=None)
        schema_sql = schema_manager.get_schema()

        # Remove CREATE EXTENSION plpgsql - Azure PostgreSQL doesn't allow this
        # (plpgsql is already available, just can't be explicitly created)
        lines = schema_sql.split('\n')
        filtered_lines = []
        for line in lines:
            if 'CREATE EXTENSION' in line.upper() and 'plpgsql' in line.lower():
                logger.info("Skipping CREATE EXTENSION plpgsql (already available in Azure)")
                continue
            filtered_lines.append(line)
        filtered_schema_sql = '\n'.join(filtered_lines)

        # Execute the entire schema as one statement
        # PostgreSQL supports multiple statements in a single execute when separated by semicolons
        async with engine.begin() as conn:
            try:
                # Use raw_connection for multi-statement execution
                raw_conn = await conn.get_raw_connection()
                await raw_conn.driver_connection.execute(filtered_schema_sql)
                logger.info("Procrastinate schema applied successfully!")
            except Exception as e:
                error_str = str(e).lower()
                # Ignore "already exists" errors - schema may already exist
                if "already exists" in error_str or "duplicate" in error_str:
                    logger.info("Procrastinate schema already exists, skipping.")
                else:
                    raise

    except Exception as e:
        logger.error(f"Failed to setup procrastinate schema: {e}")
        raise


def main():
    parser = argparse.ArgumentParser(
        description="Run ModuleX Background Worker"
    )
    parser.add_argument(
        "--queue", "-q",
        action="append",
        dest="queues",
        help="Queue(s) to process (can be specified multiple times)",
    )
    parser.add_argument(
        "--concurrency", "-c",
        type=int,
        default=5,
        help="Number of concurrent jobs (default: 5)",
    )
    parser.add_argument(
        "--setup-schema",
        action="store_true",
        help="Set up procrastinate database schema and exit",
    )

    args = parser.parse_args()

    if args.setup_schema:
        asyncio.run(setup_schema())
    else:
        asyncio.run(run_worker(
            queues=args.queues,
            concurrency=args.concurrency,
        ))


if __name__ == "__main__":
    configure_logging()
    main()
