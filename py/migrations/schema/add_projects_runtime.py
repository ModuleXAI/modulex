"""Enforce project attribution for workflow runs and local credential usage."""

from __future__ import annotations

import logging

from sqlalchemy import text

from app.core.database import engine

logger = logging.getLogger(__name__)

# 991001 = startup + MCP publishing, 991002 = MCP workflow scope,
# 991003 = MCP gateway. Projects runtime claims the next free key.
MIGRATION_LOCK_KEY = 991004

_PROJECT_ATTRIBUTION_COLUMNS = (
    ("project_request_log_id", "UUID"),
    ("project_id", "UUID"),
    ("project_endpoint_id", "UUID"),
    ("project_external_user_id", "UUID"),
    ("project_correlation_id", "UUID"),
)


def _add_columns_sql(table: str) -> str:
    additions = ", ".join(
        f"ADD COLUMN IF NOT EXISTS {name} {sql_type}"
        for name, sql_type in _PROJECT_ATTRIBUTION_COLUMNS
    )
    return f"ALTER TABLE IF EXISTS {table} {additions}"


# The project bundle is all-or-nothing, exactly like the MCP one: either this is
# a project-attributed row and the anchor + its scope columns are all present, or
# none of them are.
def _project_bundle_present(prefix: str = "") -> str:
    return (
        f"{prefix}project_request_log_id IS NOT NULL "
        f"AND {prefix}project_id IS NOT NULL "
        f"AND {prefix}project_endpoint_id IS NOT NULL "
        f"AND {prefix}project_correlation_id IS NOT NULL"
    )


def _project_bundle_absent(prefix: str = "") -> str:
    return (
        f"{prefix}project_request_log_id IS NULL "
        f"AND {prefix}project_id IS NULL "
        f"AND {prefix}project_endpoint_id IS NULL "
        f"AND {prefix}project_external_user_id IS NULL "
        f"AND {prefix}project_correlation_id IS NULL"
    )


RUNTIME_DDL: tuple[str, ...] = (
    """
    ALTER TABLE IF EXISTS projects
        DROP CONSTRAINT IF EXISTS ck_project_verifier_provider,
        ADD CONSTRAINT ck_project_verifier_provider CHECK (
            verifier_provider IN ('local', 'clerk', 'firebase', 'auth0', 'supabase')
        )
    """,
    """
    ALTER TABLE IF EXISTS project_auth_verifiers
        DROP CONSTRAINT IF EXISTS ck_project_verifier_provider_value,
        ADD CONSTRAINT ck_project_verifier_provider_value CHECK (
            provider IN ('local', 'clerk', 'firebase', 'auth0', 'supabase')
        ),
        DROP CONSTRAINT IF EXISTS ck_project_verifier_jwks_https,
        ADD CONSTRAINT ck_project_verifier_jwks_https CHECK (
            (provider = 'local' AND jwks_uri LIKE 'data:application/jwk+json;base64,%')
            OR (provider <> 'local' AND jwks_uri LIKE 'https://%')
        )
    """,
    """
    ALTER TABLE IF EXISTS project_external_users
        DROP CONSTRAINT IF EXISTS ck_project_external_user_provider,
        ADD CONSTRAINT ck_project_external_user_provider CHECK (
            provider IN ('local', 'clerk', 'firebase', 'auth0', 'supabase')
        )
    """,
    # ---------------------------------------------------------------- columns
    _add_columns_sql("workflow_runs"),
    _add_columns_sql("credential_usage_logs"),
    # ------------------------------------------------- workflow_runs triggers
    """
    ALTER TABLE IF EXISTS workflow_runs
        DROP CONSTRAINT IF EXISTS check_workflow_run_trigger_type,
        ADD CONSTRAINT check_workflow_run_trigger_type CHECK (
            trigger_type IN ('manual', 'api_key', 'scheduled', 'composer', 'mcp', 'project')
        ) NOT VALID
    """,
    "ALTER TABLE workflow_runs VALIDATE CONSTRAINT check_workflow_run_trigger_type",
    # A project run satisfies the existing MCP check's "everything NULL" branch,
    # so that constraint is left untouched; this is its project counterpart.
    f"""
    ALTER TABLE IF EXISTS workflow_runs
        DROP CONSTRAINT IF EXISTS check_workflow_run_project_attribution,
        ADD CONSTRAINT check_workflow_run_project_attribution CHECK (
            (trigger_type = 'project' AND {_project_bundle_present()})
            OR (trigger_type <> 'project' AND {_project_bundle_absent()})
        ) NOT VALID
    """,
    "ALTER TABLE workflow_runs VALIDATE CONSTRAINT check_workflow_run_project_attribution",
    # ------------------------------------------------ credential_usage_logs
    # The MCP constraint there is already conditional on mcp_invocation_id, so a
    # project row satisfies it untouched. Only the coherence of the project
    # bundle itself needs asserting.
    f"""
    ALTER TABLE IF EXISTS credential_usage_logs
        DROP CONSTRAINT IF EXISTS ck_credential_usage_project_attribution,
        ADD CONSTRAINT ck_credential_usage_project_attribution CHECK (
            project_request_log_id IS NULL
            OR (project_id IS NOT NULL AND project_endpoint_id IS NOT NULL
                AND project_correlation_id IS NOT NULL)
        ) NOT VALID
    """,
    "ALTER TABLE credential_usage_logs VALIDATE CONSTRAINT ck_credential_usage_project_attribution",
    # -------------------------------------------------------------- indexes
    "CREATE INDEX IF NOT EXISTS ix_workflow_runs_project_created "
    "ON workflow_runs (project_id, created_at)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_workflow_runs_project_request_log "
    "ON workflow_runs (project_request_log_id) WHERE project_request_log_id IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS ix_credential_usage_project_request_log "
    "ON credential_usage_logs (project_request_log_id)",
)


def _tenant_fk_sql(table: str) -> tuple[str, ...]:
    """Composite org-aligned FKs so an attribution row cannot cite another tenant.

    Mirrors ``_tenant_attribution_fk_sql`` in add_mcp_publishing.py.
    """
    return (
        f"""
        DO $$
        BEGIN
            IF to_regclass('public.{table}') IS NOT NULL
               AND to_regclass('public.projects') IS NOT NULL
               AND NOT EXISTS (
                   SELECT 1 FROM pg_constraint WHERE conname = 'fk_{table}_project_org'
               ) THEN
                ALTER TABLE {table}
                    ADD CONSTRAINT fk_{table}_project_org
                    FOREIGN KEY (project_id, organization_id)
                    REFERENCES projects(id, organization_id)
                    ON DELETE SET NULL NOT VALID;
            END IF;
        END
        $$
        """,
        f"""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conname = 'fk_{table}_project_org' AND NOT convalidated
            ) THEN
                ALTER TABLE {table} VALIDATE CONSTRAINT fk_{table}_project_org;
            END IF;
        END
        $$
        """,
    )


COMPOSITE_FK_SQL: tuple[str, ...] = (
    *_tenant_fk_sql("workflow_runs"),
    *_tenant_fk_sql("credential_usage_logs"),
)


async def run_migration_on_connection(connection) -> None:
    """Apply the runtime attribution DDL inside the caller's transaction."""
    locked = (
        await connection.execute(
            text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": MIGRATION_LOCK_KEY}
        )
    ).scalar()
    if not locked:
        logger.info("Projects runtime migration already running elsewhere; skipping")
        return
    for statement in RUNTIME_DDL:
        await connection.execute(text(statement))
    for statement in COMPOSITE_FK_SQL:
        await connection.execute(text(statement))
    logger.info("Projects runtime attribution migration applied")


async def run_migration() -> None:
    async with engine.begin() as connection:
        await run_migration_on_connection(connection)
