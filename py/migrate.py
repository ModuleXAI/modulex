"""Reconcile the schema of an operator-controlled, stopped installation."""
import asyncio
import os
from urllib.parse import urlsplit


async def run():
    url = os.environ.get("DATABASE_URL", "").replace("postgresql://", "postgresql+asyncpg://", 1)
    target = urlsplit(url)
    if target.scheme != "postgresql+asyncpg" or not target.hostname:
        raise ValueError("A dedicated PostgreSQL database is required")
    os.environ["DATABASE_URL"] = url

    from app.core.safe_logging import configure_logging
    configure_logging()
    from app.api.system import run_migrations, setup_procrastinate_schema
    from app.core.database import engine
    try:
        await run_migrations()
        await setup_procrastinate_schema()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except Exception:
        raise SystemExit("Migration failed. Check database permissions, configuration and TLS.") from None
    print("Database schema ready.")
