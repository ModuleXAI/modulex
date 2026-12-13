"""
LangGraph Checkpointer Service

Singleton service for managing LangGraph PostgreSQL checkpoint storage.
Provides a shared checkpointer instance across all workflow executions.
"""
import asyncio
from typing import Optional
from sqlalchemy.ext.asyncio import AsyncEngine
import logging

logger = logging.getLogger(__name__)


class CheckpointerService:
    """
    Singleton service for LangGraph checkpoint management.

    This service provides a shared AsyncPostgresSaver instance that is used
    by all workflow executions for persistent state storage.

    Key Features:
    - Singleton pattern ensures single checkpointer instance
    - Uses same PostgreSQL database as main application
    - Stores checkpoints in 'public' schema (default)
    - Thread-safe for concurrent workflow executions
    - Auto-setup creates required tables on first initialization
    """

    _instance: Optional['AsyncPostgresSaver'] = None
    _pool: Optional[object] = None  # AsyncConnectionPool backing the checkpointer
    _initialized: bool = False
    _init_lock: asyncio.Lock = None  # Lock for thread-safe initialization

    @classmethod
    def _get_lock(cls) -> asyncio.Lock:
        """Get or create the initialization lock."""
        if cls._init_lock is None:
            cls._init_lock = asyncio.Lock()
        return cls._init_lock

    @classmethod
    async def get_checkpointer(cls, engine: AsyncEngine) -> 'AsyncPostgresSaver':
        """
        Get or create the shared checkpointer instance.

        Args:
            engine: SQLAlchemy async engine

        Returns:
            AsyncPostgresSaver instance

        Note:
            This method is idempotent - safe to call multiple times.
            First call initializes the checkpointer and creates tables.
            Subsequent calls return the same instance.
            Uses async lock to prevent race conditions during initialization.
        """
        # Quick check without lock - if already initialized, return immediately
        if cls._instance is not None and cls._initialized:
            return cls._instance

        # Use lock for initialization to prevent race conditions
        async with cls._get_lock():
            # Double-check after acquiring lock
            if cls._instance is not None and cls._initialized:
                return cls._instance

            await cls._initialize_checkpointer(engine)

        return cls._instance

    @classmethod
    async def _initialize_checkpointer(cls, engine: AsyncEngine) -> None:
        """
        Initialize the PostgreSQL checkpointer over a CONNECTION POOL.

        This method:
        1. Imports AsyncPostgresSaver + psycopg AsyncConnectionPool
        2. Extracts connection string from the SQLAlchemy engine
        3. Builds a self-healing pool (pre-ping + recycle) and wraps it in
           AsyncPostgresSaver (default 'public' schema)
        4. Runs setup() to create required tables

        Why a pool instead of `AsyncPostgresSaver.from_conn_string` (a single
        connection): that single psycopg connection is a process-wide singleton
        with no health check or recycle. When Azure PG / the load balancer closes
        it on an idle timeout, EVERY subsequent checkpointer op on this replica
        raises "the connection is closed" until the process restarts — surfacing
        as the intermittent assistant/composer "Something went wrong" (the only
        DB op during a no-tool stream is the checkpointer). A pool with
        `check=check_connection` pre-pings each connection before handing it out
        (a dead one is discarded + replaced), and max_idle/max_lifetime recycle
        connections before they go stale. A small max_size also relieves the
        old single-connection serialization of checkpoint I/O across concurrent
        runs. Mirrors the audit's F9 / "Fix 13 — checkpointer connection pool".

        Tables created (in public schema):
        - checkpoints, checkpoint_blobs, checkpoint_writes, checkpoint_migrations
        """
        try:
            from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
            from psycopg_pool import AsyncConnectionPool
            from psycopg.rows import dict_row

            from psycopg.conninfo import make_conninfo

            # Preserve special characters in passwords and the installation's TLS settings.
            url = engine.url
            conn_string = make_conninfo(
                user=url.username, password=url.password, host=url.host, port=url.port, dbname=url.database
            )

            # Connection kwargs MUST mirror what AsyncPostgresSaver.from_conn_string
            # sets on its single connection — langgraph requires all three (it builds
            # SQL assuming autocommit + dict rows; prepare_threshold=0 avoids prepared-
            # statement reuse issues across pooled/recycled connections + PgBouncer).
            cls._pool = AsyncConnectionPool(
                conninfo=conn_string,
                min_size=1,
                max_size=10,
                kwargs={
                    "autocommit": True,
                    "prepare_threshold": 0,
                    "row_factory": dict_row,
                },
                # Pre-ping: validate a connection before handing it out; a dead one
                # (Azure idle-closed) is discarded + replaced instead of raising
                # "the connection is closed" to the caller. This is the core fix.
                check=AsyncConnectionPool.check_connection,
                max_idle=300,       # close idle conns >5min (under Azure's idle cutoff)
                max_lifetime=1800,  # recycle every 30min regardless
                open=False,         # open explicitly below (psycopg3 async pattern)
            )
            await cls._pool.open(wait=True, timeout=30)

            # AsyncPostgresSaver accepts a pool as `conn`; it acquires a (pre-pinged)
            # connection from the pool per operation.
            cls._instance = AsyncPostgresSaver(cls._pool)

            # Setup tables (idempotent - safe to call multiple times)
            await cls._instance.setup()

            cls._initialized = True
            logger.info("✅ LangGraph PostgreSQL checkpointer pool initialized successfully")
            logger.info("   • Schema: public (default) · pool min=1 max=10 · pre-ping on")
            logger.info("   • Tables: checkpoints, checkpoint_blobs, checkpoint_writes, checkpoint_migrations")

        except ImportError as e:
            logger.error(f"❌ Failed to import langgraph-checkpoint-postgres / psycopg_pool: {e}")
            logger.error("   Please install: pip install langgraph-checkpoint-postgres psycopg-pool")
            raise
        except Exception as e:
            logger.error(f"❌ Failed to initialize checkpointer: {e}", exc_info=True)
            raise

    @classmethod
    def is_initialized(cls) -> bool:
        """Check if checkpointer is initialized"""
        return cls._initialized and cls._instance is not None

    @classmethod
    async def reset(cls) -> None:
        """
        Reset the checkpointer instance.

        Warning: This should only be used in testing.
        """
        if cls._pool is not None:
            try:
                await cls._pool.close()
            except Exception as e:
                logger.warning(f"Error while closing checkpointer pool: {e}")

        cls._instance = None
        cls._pool = None
        cls._initialized = False

    @classmethod
    async def cleanup(cls) -> None:
        """
        Cleanup checkpointer resources.

        Should be called during application shutdown.
        """
        if cls._pool is not None:
            try:
                logger.info("🔄 Closing LangGraph checkpointer pool...")
                await cls._pool.close()
                logger.info("✅ LangGraph checkpointer pool closed successfully")
            except Exception as e:
                logger.error(f"❌ Error while closing checkpointer pool: {e}")

        cls._instance = None
        cls._pool = None
        cls._initialized = False


# Convenience function for easy access
async def get_checkpointer(engine: AsyncEngine) -> 'AsyncPostgresSaver':
    """
    Get the shared LangGraph checkpointer instance.

    This is a convenience function that delegates to CheckpointerService.

    Args:
        engine: SQLAlchemy async engine

    Returns:
        AsyncPostgresSaver instance

    Example:
        ```python
        from app.services.checkpointer_service import get_checkpointer
        from app.core.database import engine

        checkpointer = await get_checkpointer(engine)
        graph = workflow.compile(checkpointer=checkpointer)
        ```
    """
    return await CheckpointerService.get_checkpointer(engine)
