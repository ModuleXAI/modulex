"""Mark per-organization gateway-managed MCP servers.

The universal MCP gateway provisions ONE hidden ``mcp_servers`` row per
organization (``workflow_scope='all_deployed'``) so the existing catalog,
execution, billing and invocation-audit machinery is reused unchanged. This
migration adds the marker column that keeps those rows out of the org-admin
control plane, plus a partial unique index guaranteeing at most one live
gateway server per organization.
"""

from __future__ import annotations

import logging

from sqlalchemy import text

from app.core.database import engine

logger = logging.getLogger(__name__)

# Dedicated transaction-scoped lock; must not collide with 991001/991002.
MIGRATION_LOCK_KEY = 991003

GATEWAY_DDL = (
    """
    ALTER TABLE mcp_servers
        ADD COLUMN IF NOT EXISTS is_gateway_managed BOOLEAN NOT NULL DEFAULT FALSE
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_mcp_servers_org_gateway
        ON mcp_servers (organization_id)
        WHERE is_gateway_managed AND deleted_at IS NULL
    """,
)


async def run_migration() -> None:
    async with engine.begin() as conn:
        locked = (
            await conn.execute(
                text("SELECT pg_try_advisory_xact_lock(:key)"),
                {"key": MIGRATION_LOCK_KEY},
            )
        ).scalar()
        if not locked:
            logger.info("MCP gateway migration already running elsewhere; skipping")
            return
        for statement in GATEWAY_DDL:
            await conn.execute(text(statement))
    logger.info("MCP gateway marker migration applied")
