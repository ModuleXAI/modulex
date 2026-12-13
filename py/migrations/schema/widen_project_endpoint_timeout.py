"""Raise the Project endpoint timeout ceiling from 180 to 230 seconds.

``Base.metadata.create_all`` only CREATES missing tables — it never alters an
existing CHECK. So changing the constraint in ``app/models/project.py`` updates
fresh databases and silently leaves every deployed one at the old ceiling. This
module is what actually moves it.

Why 230 and not something rounder: Azure Container Apps' HTTP ingress documents
a hard, non-configurable **240 second** request timeout. Past that the platform
severs the connection and the caller sees a 504 that our logs cannot explain,
because our own code never ran out of time. 230 leaves headroom for TLS setup
and response serialisation while staying underneath it.

Widening only — every existing row already satisfies the new bound — so the
constraint can be added NOT VALID and validated separately without taking a long
ACCESS EXCLUSIVE lock, and is never absent for more than one statement.
"""

from __future__ import annotations

import logging

from sqlalchemy import text

from app.core.database import engine

logger = logging.getLogger(__name__)

# 991004 = projects runtime attribution. This claims the next free key.
MIGRATION_LOCK_KEY = 991005

_CONSTRAINT = "ck_project_endpoint_timeout"
_TABLE = "project_endpoints"
_NEW_BOUND = "timeout_seconds BETWEEN 1 AND 230"


async def run_migration() -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": MIGRATION_LOCK_KEY})

        exists = (
            await conn.execute(
                text(
                    "SELECT 1 FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_name = :table"
                ),
                {"table": _TABLE},
            )
        ).scalar_one_or_none()
        if exists is None:
            logger.info("%s does not exist yet; nothing to widen", _TABLE)
            return

        current = (
            await conn.execute(
                text(
                    "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    # CAST(...) rather than `:table::regclass`: SQLAlchemy's bind
                    # parser stops at the `::` and leaves the parameter unbound,
                    # so Postgres receives a literal ':table::regclass' and
                    # answers "syntax error at or near ':'".
                    "WHERE conname = :name AND conrelid = CAST(:table AS regclass)"
                ),
                {"name": _CONSTRAINT, "table": _TABLE},
            )
        ).scalar_one_or_none()

        if current is not None and "230" in current:
            logger.info("%s already allows 230s; skipping", _CONSTRAINT)
            return

        await conn.execute(text(f"ALTER TABLE {_TABLE} DROP CONSTRAINT IF EXISTS {_CONSTRAINT}"))
        await conn.execute(
            text(
                f"ALTER TABLE {_TABLE} ADD CONSTRAINT {_CONSTRAINT} "
                f"CHECK ({_NEW_BOUND}) NOT VALID"
            )
        )
        await conn.execute(text(f"ALTER TABLE {_TABLE} VALIDATE CONSTRAINT {_CONSTRAINT}"))
        logger.info("%s widened to 230 seconds", _CONSTRAINT)
