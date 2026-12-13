"""Additive tenancy constraints required by inbound MCP publishing.

New MCP tables are created from SQLAlchemy metadata. Existing workflow tables need
non-partial unique indexes before PostgreSQL can accept the composite tenant foreign
keys on those new tables, so ``prepare_mcp_tenancy_constraints`` runs before
``Base.metadata.create_all`` during startup.
"""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy import text

from app.core.database import AsyncSessionLocal, engine

logger = logging.getLogger(__name__)
MIGRATION_LOCK_KEY = 991001
MIGRATION_LOCK_TIMEOUT_MS = 30_000

PRE_CREATE_SQL = (
    """
    DO $$
    BEGIN
        IF to_regclass('public.workflows') IS NOT NULL THEN
            CREATE UNIQUE INDEX IF NOT EXISTS uq_workflows_id_org
                ON workflows (id, organization_id);
        END IF;
    END
    $$
    """,
    """
    DO $$
    BEGIN
        IF to_regclass('public.workflow_deployments') IS NOT NULL THEN
            CREATE UNIQUE INDEX IF NOT EXISTS uq_workflow_deployments_id_workflow_org
                ON workflow_deployments (id, workflow_id, organization_id);
        END IF;
    END
    $$
    """,
)

LIVE_DEPLOYMENT_PREFLIGHT_SQL = """
SELECT count(*)
FROM workflows AS w
LEFT JOIN workflow_deployments AS d
  ON d.id = w.live_deployment_id
 AND d.workflow_id = w.id
 AND d.organization_id = w.organization_id
WHERE w.live_deployment_id IS NOT NULL
  AND d.id IS NULL
"""

LIVE_DEPLOYMENT_CONSTRAINT_SQL = """
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'fk_workflows_live_deployment_alignment'
    ) THEN
        ALTER TABLE workflows
            ADD CONSTRAINT fk_workflows_live_deployment_alignment
            FOREIGN KEY (live_deployment_id, id, organization_id)
            REFERENCES workflow_deployments(id, workflow_id, organization_id)
            ON DELETE RESTRICT
            DEFERRABLE INITIALLY IMMEDIATE
            NOT VALID;
    END IF;
END
$$
"""

VALIDATE_LIVE_DEPLOYMENT_CONSTRAINT_SQL = """
ALTER TABLE workflows
VALIDATE CONSTRAINT fk_workflows_live_deployment_alignment
"""


ATTRIBUTION_SQL = (
    """
    ALTER TABLE IF EXISTS workflow_runs
        ADD COLUMN IF NOT EXISTS mcp_invocation_id UUID REFERENCES mcp_invocations(id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS mcp_server_id UUID REFERENCES mcp_servers(id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS mcp_service_principal_id UUID REFERENCES mcp_servers(id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS mcp_tool_id UUID,
        ADD COLUMN IF NOT EXISTS mcp_key_id UUID REFERENCES mcp_server_api_keys(id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS mcp_oauth_grant_id UUID REFERENCES mcp_oauth_grants(id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS correlation_id UUID
    """,
    # The Projects migration owns the shared trigger type constraint, including MCP.
    """
    ALTER TABLE IF EXISTS workflow_runs
        DROP CONSTRAINT IF EXISTS check_workflow_run_mcp_attribution,
        ADD CONSTRAINT check_workflow_run_mcp_attribution CHECK (
            (trigger_type = 'mcp' AND mcp_invocation_id IS NOT NULL
             AND mcp_server_id IS NOT NULL AND mcp_service_principal_id = mcp_server_id
             AND mcp_tool_id IS NOT NULL AND correlation_id IS NOT NULL
             AND ((mcp_key_id IS NOT NULL AND mcp_oauth_grant_id IS NULL)
               OR (mcp_key_id IS NULL AND mcp_oauth_grant_id IS NOT NULL)))
            OR
            (trigger_type <> 'mcp' AND mcp_invocation_id IS NULL AND mcp_server_id IS NULL
             AND mcp_service_principal_id IS NULL AND mcp_tool_id IS NULL
             AND mcp_key_id IS NULL AND mcp_oauth_grant_id IS NULL AND correlation_id IS NULL)
        ) NOT VALID
    """,
    "ALTER TABLE workflow_runs VALIDATE CONSTRAINT check_workflow_run_mcp_attribution",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_workflow_runs_mcp_invocation "
    "ON workflow_runs (mcp_invocation_id) WHERE mcp_invocation_id IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS ix_workflow_runs_mcp_server_created ON workflow_runs (mcp_server_id, created_at)",
    """
    ALTER TABLE IF EXISTS credential_usage_logs
        ADD COLUMN IF NOT EXISTS mcp_invocation_id UUID REFERENCES mcp_invocations(id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS mcp_server_id UUID REFERENCES mcp_servers(id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS mcp_service_principal_id UUID REFERENCES mcp_servers(id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS mcp_tool_id UUID,
        ADD COLUMN IF NOT EXISTS mcp_key_id UUID REFERENCES mcp_server_api_keys(id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS mcp_oauth_grant_id UUID REFERENCES mcp_oauth_grants(id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS correlation_id UUID
    """,
    """
    ALTER TABLE IF EXISTS credential_usage_logs
        DROP CONSTRAINT IF EXISTS ck_credential_usage_mcp_attribution,
        ADD CONSTRAINT ck_credential_usage_mcp_attribution CHECK (
            mcp_invocation_id IS NULL OR (mcp_server_id IS NOT NULL
             AND mcp_service_principal_id = mcp_server_id AND mcp_tool_id IS NOT NULL
             AND correlation_id IS NOT NULL
             AND ((mcp_key_id IS NOT NULL AND mcp_oauth_grant_id IS NULL)
               OR (mcp_key_id IS NULL AND mcp_oauth_grant_id IS NOT NULL)))
        ) NOT VALID
    """,
    "ALTER TABLE credential_usage_logs VALIDATE CONSTRAINT ck_credential_usage_mcp_attribution",
    "CREATE INDEX IF NOT EXISTS ix_credential_usage_mcp_invocation ON credential_usage_logs (mcp_invocation_id)",
    "CREATE INDEX IF NOT EXISTS ix_credential_usage_mcp_server_time ON credential_usage_logs (mcp_server_id, executed_at)",
    """
    ALTER TABLE IF EXISTS audit_logs
        ADD COLUMN IF NOT EXISTS mcp_invocation_id UUID REFERENCES mcp_invocations(id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS mcp_server_id UUID REFERENCES mcp_servers(id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS mcp_service_principal_id UUID REFERENCES mcp_servers(id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS mcp_tool_id UUID,
        ADD COLUMN IF NOT EXISTS mcp_key_id UUID REFERENCES mcp_server_api_keys(id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS mcp_oauth_grant_id UUID REFERENCES mcp_oauth_grants(id) ON DELETE SET NULL,
        ADD COLUMN IF NOT EXISTS correlation_id UUID
    """,
    """
    ALTER TABLE IF EXISTS audit_logs
        DROP CONSTRAINT IF EXISTS ck_audit_mcp_identity,
        ADD CONSTRAINT ck_audit_mcp_identity CHECK (
            (mcp_server_id IS NULL AND mcp_service_principal_id IS NULL
             AND mcp_key_id IS NULL AND mcp_oauth_grant_id IS NULL)
            OR
            (mcp_server_id IS NOT NULL AND mcp_service_principal_id = mcp_server_id
             AND NOT (mcp_key_id IS NOT NULL AND mcp_oauth_grant_id IS NOT NULL))
        ) NOT VALID
    """,
    "ALTER TABLE audit_logs VALIDATE CONSTRAINT ck_audit_mcp_identity",
    "CREATE INDEX IF NOT EXISTS ix_audit_mcp_invocation ON audit_logs (mcp_invocation_id)",
    "CREATE INDEX IF NOT EXISTS ix_audit_mcp_server_time ON audit_logs (mcp_server_id, audit_time)",
)


def _tenant_attribution_fk_sql(table: str, prefix: str) -> tuple[str, ...]:
    definitions = (
        (
            f"fk_{prefix}_mcp_invocation_org",
            "(mcp_invocation_id, organization_id)",
            "mcp_invocations(id, organization_id)",
        ),
        (
            f"fk_{prefix}_mcp_server_org",
            "(mcp_server_id, organization_id)",
            "mcp_servers(id, organization_id)",
        ),
        (
            f"fk_{prefix}_mcp_principal_org",
            "(mcp_service_principal_id, organization_id)",
            "mcp_servers(id, organization_id)",
        ),
        (
            f"fk_{prefix}_mcp_key_server_org",
            "(mcp_key_id, mcp_server_id, organization_id)",
            "mcp_server_api_keys(id, server_id, organization_id)",
        ),
        (
            f"fk_{prefix}_mcp_grant_server_org",
            "(mcp_oauth_grant_id, mcp_server_id, organization_id)",
            "mcp_oauth_grants(id, server_id, organization_id)",
        ),
    )
    statements: list[str] = []
    for name, local_columns, reference in definitions:
        statements.append(
            f"""
            DO $$
            BEGIN
                IF to_regclass('public.{table}') IS NOT NULL AND NOT EXISTS (
                    SELECT 1 FROM pg_constraint WHERE conname = '{name}'
                ) THEN
                    ALTER TABLE {table}
                        ADD CONSTRAINT {name}
                        FOREIGN KEY {local_columns} REFERENCES {reference}
                        NOT VALID;
                END IF;
            END
            $$
            """
        )
        statements.append(f"ALTER TABLE {table} VALIDATE CONSTRAINT {name}")
    return tuple(statements)


COMPOSITE_ATTRIBUTION_SQL = (
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_mcp_invocations_id_org "
    "ON mcp_invocations (id, organization_id)",
    *_tenant_attribution_fk_sql("workflow_runs", "workflow_runs"),
    *_tenant_attribution_fk_sql("credential_usage_logs", "credential_usage"),
    *_tenant_attribution_fk_sql("audit_logs", "audit"),
)


async def prepare_mcp_tenancy_constraints(connection) -> None:
    """Install idempotent unique indexes needed before new-table creation."""
    for statement in PRE_CREATE_SQL:
        await connection.execute(text(statement))


async def run_migration() -> None:
    """Validate existing data and install the live-deployment alignment FK."""
    lock_connection = await engine.connect()
    lock_acquired = False
    try:
        await lock_connection.execute(
            text(f"SET statement_timeout = '{MIGRATION_LOCK_TIMEOUT_MS}ms'")
        )
        await lock_connection.execute(
            text("SELECT pg_advisory_lock(:key)"), {"key": MIGRATION_LOCK_KEY}
        )
        lock_acquired = True

        async with engine.begin() as connection:
            await prepare_mcp_tenancy_constraints(connection)

        async with AsyncSessionLocal() as db:
            result = await db.execute(text(LIVE_DEPLOYMENT_PREFLIGHT_SQL))
            invalid_count = int(result.scalar() or 0)
            if invalid_count:
                raise RuntimeError(
                    "Cannot enable inbound MCP publishing: "
                    f"{invalid_count} workflow live-deployment pointers violate tenant alignment"
                )
            await db.execute(text(LIVE_DEPLOYMENT_CONSTRAINT_SQL))
            await db.execute(text(VALIDATE_LIVE_DEPLOYMENT_CONSTRAINT_SQL))
            for statement in ATTRIBUTION_SQL:
                await db.execute(text(statement))
            for statement in COMPOSITE_ATTRIBUTION_SQL:
                await db.execute(text(statement))
            await db.commit()

        logger.info("Migration complete: inbound MCP publishing tenancy constraints")
    finally:
        try:
            if lock_acquired:
                await lock_connection.execute(
                    text("SELECT pg_advisory_unlock(:key)"), {"key": MIGRATION_LOCK_KEY}
                )
        finally:
            await lock_connection.close()


if __name__ == "__main__":
    asyncio.run(run_migration())
