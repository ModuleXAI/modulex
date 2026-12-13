"""
Procrastinate Application Configuration

PostgreSQL-based async job queue for background processing.
Used primarily for Knowledge Base document ingestion.

Usage:
    # Start worker (from project root)
    procrastinate worker --app=app.workers.procrastinate_app

    # Or programmatically
    from app.workers import procrastinate_app
    await procrastinate_app.run_worker_async()

Author: ModuleX Team
Date: 2025-01-XX
"""
import os
import logging
from procrastinate import App
from procrastinate.contrib.aiopg import AiopgConnector

logger = logging.getLogger(__name__)

# Database connection URL
# Convert asyncpg URL to aiopg format if needed
DATABASE_URL = os.getenv(
    "DATABASE_URL", ""
)

# Convert SQLAlchemy format to procrastinate format
# From: postgresql+asyncpg://user:pass@host:port/db
# To: postgresql://user:pass@host:port/db
def get_procrastinate_dsn() -> str:
    """Convert SQLAlchemy DATABASE_URL to procrastinate-compatible DSN."""
    import re
    from urllib.parse import urlparse, parse_qs, urlencode, urlunparse

    url = DATABASE_URL
    if "+asyncpg" in url:
        url = url.replace("+asyncpg", "")
    if "+psycopg2" in url:
        url = url.replace("+psycopg2", "")

    # Parse URL and fix SSL parameters properly
    parsed = urlparse(url)
    query_params = parse_qs(parsed.query, keep_blank_values=True)

    # Only the bundled loopback database may use a non-TLS connection.
    tls = query_params.pop("ssl", None)
    if parsed.hostname not in ("127.0.0.1", "localhost", "::1") or tls or "sslmode" in query_params:
        query_params["sslmode"] = ["verify-full"]

    # Rebuild URL with fixed query params
    # parse_qs returns lists, so flatten for urlencode
    flat_params = {k: v[0] if len(v) == 1 else v for k, v in query_params.items()}
    new_query = urlencode(flat_params, doseq=True)

    url = urlunparse((
        parsed.scheme,
        parsed.netloc,
        parsed.path,
        parsed.params,
        new_query,
        parsed.fragment
    ))

    return url


# Create procrastinate app with aiopg connector
app = App(
    connector=AiopgConnector(
        dsn=get_procrastinate_dsn(),
        # Connection pool settings
        minsize=1,
        maxsize=10,
    ),
    # Import paths for task discovery
    import_paths=["app.workers.tasks"],
)


# ==================== App Lifecycle ====================
# Note: In procrastinate 2.x+, lifecycle hooks are handled differently.
# Use app.open_async() and app.close_async() for connection management.


# ==================== Schema Setup ====================

async def setup_procrastinate_schema():
    """
    Set up procrastinate schema in database.

    Run this once during deployment/migration:
        python -c "import asyncio; from app.workers.procrastinate_app import setup_procrastinate_schema; asyncio.run(setup_procrastinate_schema())"
    """
    async with app.open_async() as app_context:
        await app_context.connector.execute_query_async(
            """
            -- Create procrastinate schema if not exists
            CREATE SCHEMA IF NOT EXISTS procrastinate;
            """
        )

    # Run procrastinate schema creation
    await app.connector.open_async()
    try:
        from procrastinate.schema import SchemaManager
        schema_manager = SchemaManager(connector=app.connector)
        await schema_manager.apply_schema_async()
        logger.info("Procrastinate schema applied successfully")
    finally:
        await app.connector.close_async()


# ==================== Helper Functions ====================

async def defer_task(task_name: str, **kwargs):
    """
    Defer a task for background processing.

    Usage:
        from app.workers.procrastinate_app import defer_task

        await defer_task(
            "ingest_document",
            document_id="doc_123",
            knowledge_base_id="kb_456"
        )
    """
    # The API and worker each own one connector for their full lifetime.
    # Closing a nested context here also closes the pool of the running job.
    await app.configure_task(task_name).defer_async(**kwargs)


async def get_job_status(job_id: int) -> dict:
    """
    Get status of a job.

    Returns:
        dict with status, attempts, scheduled_at, etc.
    """
    job = await app.job_manager.get_job_by_id_async(job_id)
    if job:
        return {
            "id": job.id,
            "task_name": job.task_name,
            "status": job.status,
            "attempts": job.attempts,
            "scheduled_at": job.scheduled_at,
            "queue": job.queue,
        }
    return None
