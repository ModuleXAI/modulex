"""
Database Connection
"""
import asyncio
from typing import AsyncGenerator
from contextlib import asynccontextmanager
from urllib.parse import urlparse, parse_qs, urlencode, urlunparse
import os
import ssl

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.orm import declarative_base
import redis.asyncio as redis

from .config import settings


def _prepare_database_url(url: str) -> tuple[str, dict]:
    """
    Prepare DATABASE_URL for asyncpg.

    asyncpg doesn't accept sslmode in the query string - it needs ssl parameter
    passed via connect_args. This function:
    1. Removes sslmode from query string
    2. Returns connect_args with proper SSL config

    Args:
        url: Original DATABASE_URL

    Returns:
        Tuple of (cleaned_url, connect_args)
    """
    if not url:
        return url, {}

    parsed = urlparse(url)
    query_params = parse_qs(parsed.query)

    # Check for sslmode parameter
    sslmode = query_params.pop('sslmode', [None])[0]
    ssl_param = query_params.pop('ssl', [None])[0]

    # Rebuild query string without ssl params
    new_query = urlencode(query_params, doseq=True) if query_params else ''
    cleaned_url = urlunparse((
        parsed.scheme,
        parsed.netloc,
        parsed.path,
        parsed.params,
        new_query,
        parsed.fragment
    ))

    # Build connect_args based on ssl requirements
    connect_args = {}
    if (parsed.hostname not in ("localhost", "127.0.0.1", "::1")
            or sslmode in ("require", "verify-ca", "verify-full") or ssl_param in ("require", "true")):
        connect_args['ssl'] = ssl.create_default_context(cafile=os.getenv('PGSSLROOTCERT'))

    return cleaned_url, connect_args


# Prepare DATABASE_URL for asyncpg
_db_url, _connect_args = _prepare_database_url(settings.DATABASE_URL)

# Bound concurrency, avoid stale connections and omit SQL parameter values from diagnostics.
engine = create_async_engine(
    _db_url,
    echo=False,
    hide_parameters=True,
    connect_args=_connect_args,
    pool_pre_ping=True,
    pool_recycle=3600,
    pool_size=10,
    max_overflow=5,
    pool_timeout=10,
)

# Create session factory
AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False
)

# Export as async_session_maker for background tasks
async_session_maker = AsyncSessionLocal


async def prewarm_pool() -> int:
    """Pre-open the base pool's connections so the Azure Postgres TCP+TLS handshake
    (~0.6s/connection, measured from inside the container vs ~0.07s to reuse one) is
    paid ONCE at startup rather than by the first ``pool_size`` user requests after
    each deploy.

    SQLAlchemy opens pooled connections lazily on first checkout, so without this a
    freshly-deployed replica makes its first N callers each eat a full handshake. We
    acquire ``pool_size`` connections concurrently (each forces a distinct physical
    connect against the empty pool), run a trivial ``SELECT 1``, then release them so
    they return to the pool already handshaked.

    Returns the number of connections warmed. Best-effort — callers should treat a
    failure as non-fatal (the pool then warms lazily, exactly as before this change).
    """
    size = engine.pool.size()

    async def _warm_one() -> None:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    # return_exceptions=True so one failed connection doesn't abort the rest — warm
    # as many as we can and report the successful count (caller treats it best-effort).
    results = await asyncio.gather(
        *(_warm_one() for _ in range(size)), return_exceptions=True
    )
    return sum(1 for r in results if not isinstance(r, Exception))


# Redis client (bounded pool — see app/core/redis_client.py for the sizing rationale)
redis_client = redis.from_url(
    settings.REDIS_URL, decode_responses=True, max_connections=50
)

# Base class for models
Base = declarative_base()


@asynccontextmanager
async def get_db_context() -> AsyncGenerator[AsyncSession, None]:
    """Get database session as context manager"""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """Get database session for FastAPI dependency"""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


async def get_redis():
    """Get Redis client"""
    return redis_client


async def create_tables():
    """Create all tables"""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def get_db_session():
    """Get database session for direct use (not for FastAPI dependency)"""
    return AsyncSessionLocal()
