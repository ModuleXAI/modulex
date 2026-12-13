"""Add durable workflow-scope and invocation snapshot constraints for MCP publishing."""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy import text

from app.core.database import engine

logger = logging.getLogger(__name__)

# Dedicated transaction-scoped lock. Startup already holds the broader migration lock
# on a separate connection, so this key must not share that session-lock namespace.
MIGRATION_LOCK_KEY = 991002


WORKFLOW_SCOPE_DDL = (
    """
    ALTER TABLE mcp_servers
        ADD COLUMN IF NOT EXISTS workflow_scope VARCHAR(32)
    """,
    """
    ALTER TABLE mcp_workflow_tools
        ADD COLUMN IF NOT EXISTS management_mode VARCHAR(32),
        ALTER COLUMN published_input_schema DROP NOT NULL,
        ALTER COLUMN schema_sha256 DROP NOT NULL
    """,
    """
    ALTER TABLE mcp_invocations
        ADD COLUMN IF NOT EXISTS accepted_workflow_id UUID
    """,
    "UPDATE mcp_servers SET workflow_scope = 'selected' WHERE workflow_scope IS NULL",
    "UPDATE mcp_workflow_tools SET management_mode = 'selected' WHERE management_mode IS NULL",
    """
    UPDATE mcp_invocations AS invocation
       SET accepted_workflow_id = tool.workflow_id,
           accepted_deployment_id = COALESCE(
               invocation.accepted_deployment_id,
               tool.source_deployment_id
           )
      FROM mcp_workflow_tools AS tool
     WHERE invocation.workflow_tool_id = tool.id
       AND invocation.server_id = tool.server_id
       AND invocation.organization_id = tool.organization_id
       AND (
           invocation.accepted_workflow_id IS NULL
           OR invocation.accepted_deployment_id IS NULL
       )
    """,
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_mcp_servers_id_org_scope "
    "ON mcp_servers (id, organization_id, workflow_scope)",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_mcp_workflow_tools_id_workflow_server_org "
    "ON mcp_workflow_tools (id, workflow_id, server_id, organization_id)",
    """
    ALTER TABLE mcp_workflow_tools
        DROP CONSTRAINT IF EXISTS fk_mcp_workflow_tools_server_org
    """,
    """
    DO $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conrelid = 'mcp_servers'::regclass
              AND conname = 'ck_mcp_server_workflow_scope'
        ) THEN
            ALTER TABLE mcp_servers
                ADD CONSTRAINT ck_mcp_server_workflow_scope
                CHECK (workflow_scope IN ('selected', 'all_deployed')) NOT VALID;
        END IF;
    END
    $$
    """,
    """
    DO $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conrelid = 'mcp_workflow_tools'::regclass
              AND conname = 'ck_mcp_workflow_tool_management_mode'
        ) THEN
            ALTER TABLE mcp_workflow_tools
                ADD CONSTRAINT ck_mcp_workflow_tool_management_mode
                CHECK (management_mode IN ('selected', 'all_deployed')) NOT VALID;
        END IF;
    END
    $$
    """,
    """
    DO $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conrelid = 'mcp_workflow_tools'::regclass
              AND conname = 'fk_mcp_workflow_tools_server_org_scope'
        ) THEN
            ALTER TABLE mcp_workflow_tools
                ADD CONSTRAINT fk_mcp_workflow_tools_server_org_scope
                FOREIGN KEY (server_id, organization_id, management_mode)
                REFERENCES mcp_servers(id, organization_id, workflow_scope)
                ON DELETE CASCADE NOT VALID;
        END IF;
    END
    $$
    """,
    """
    DO $$
    BEGIN
        IF EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conrelid = 'mcp_workflow_tools'::regclass
              AND conname = 'fk_mcp_workflow_tools_workflow_org'
              AND confdeltype <> 'r'
        ) THEN
            ALTER TABLE mcp_workflow_tools
                DROP CONSTRAINT fk_mcp_workflow_tools_workflow_org;
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conrelid = 'mcp_workflow_tools'::regclass
              AND conname = 'fk_mcp_workflow_tools_workflow_org'
        ) THEN
            ALTER TABLE mcp_workflow_tools
                ADD CONSTRAINT fk_mcp_workflow_tools_workflow_org
                FOREIGN KEY (workflow_id, organization_id)
                REFERENCES workflows(id, organization_id)
                ON DELETE RESTRICT NOT VALID;
        END IF;
    END
    $$
    """,
    """
    DO $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conrelid = 'mcp_workflow_tools'::regclass
              AND conname = 'ck_mcp_workflow_tool_interface_state'
        ) THEN
            ALTER TABLE mcp_workflow_tools
                ADD CONSTRAINT ck_mcp_workflow_tool_interface_state CHECK (
                    (sync_status = 'current'
                     AND published_input_schema IS NOT NULL
                     AND schema_sha256 IS NOT NULL
                     AND sync_error_code IS NULL)
                    OR
                    (sync_status IN ('stale', 'invalid')
                     AND sync_error_code IS NOT NULL)
                ) NOT VALID;
        END IF;
    END
    $$
    """,
    """
    DO $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conrelid = 'mcp_invocations'::regclass
              AND conname = 'fk_mcp_invocations_workflow_identity'
        ) THEN
            ALTER TABLE mcp_invocations
                ADD CONSTRAINT fk_mcp_invocations_workflow_identity
                FOREIGN KEY (
                    workflow_tool_id,
                    accepted_workflow_id,
                    server_id,
                    organization_id
                )
                REFERENCES mcp_workflow_tools(
                    id,
                    workflow_id,
                    server_id,
                    organization_id
                ) NOT VALID;
        END IF;
    END
    $$
    """,
    """
    DO $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conrelid = 'mcp_invocations'::regclass
              AND conname = 'fk_mcp_invocations_accepted_deployment'
        ) THEN
            ALTER TABLE mcp_invocations
                ADD CONSTRAINT fk_mcp_invocations_accepted_deployment
                FOREIGN KEY (
                    accepted_deployment_id,
                    accepted_workflow_id,
                    organization_id
                )
                REFERENCES workflow_deployments(id, workflow_id, organization_id)
                ON DELETE RESTRICT NOT VALID;
        END IF;
    END
    $$
    """,
    """
    DO $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1 FROM pg_constraint
            WHERE conrelid = 'mcp_invocations'::regclass
              AND conname = 'ck_mcp_invocation_workflow_snapshot'
        ) THEN
            ALTER TABLE mcp_invocations
                ADD CONSTRAINT ck_mcp_invocation_workflow_snapshot CHECK (
                    (workflow_tool_id IS NOT NULL
                     AND accepted_workflow_id IS NOT NULL
                     AND accepted_deployment_id IS NOT NULL)
                    OR
                    (workflow_tool_id IS NULL
                     AND accepted_workflow_id IS NULL
                     AND accepted_deployment_id IS NULL)
                ) NOT VALID;
        END IF;
    END
    $$
    """,
    "ALTER TABLE mcp_servers VALIDATE CONSTRAINT ck_mcp_server_workflow_scope",
    "ALTER TABLE mcp_workflow_tools "
    "VALIDATE CONSTRAINT ck_mcp_workflow_tool_management_mode",
    "ALTER TABLE mcp_workflow_tools "
    "VALIDATE CONSTRAINT fk_mcp_workflow_tools_server_org_scope",
    "ALTER TABLE mcp_workflow_tools "
    "VALIDATE CONSTRAINT fk_mcp_workflow_tools_workflow_org",
    "ALTER TABLE mcp_workflow_tools "
    "VALIDATE CONSTRAINT ck_mcp_workflow_tool_interface_state",
    "ALTER TABLE mcp_invocations "
    "VALIDATE CONSTRAINT fk_mcp_invocations_workflow_identity",
    "ALTER TABLE mcp_invocations "
    "VALIDATE CONSTRAINT fk_mcp_invocations_accepted_deployment",
    "ALTER TABLE mcp_invocations "
    "VALIDATE CONSTRAINT ck_mcp_invocation_workflow_snapshot",
    """
    ALTER TABLE mcp_servers
        ALTER COLUMN workflow_scope SET DEFAULT 'selected',
        ALTER COLUMN workflow_scope SET NOT NULL
    """,
    """
    ALTER TABLE mcp_workflow_tools
        ALTER COLUMN management_mode SET DEFAULT 'selected',
        ALTER COLUMN management_mode SET NOT NULL
    """,
    "CREATE INDEX IF NOT EXISTS ix_mcp_servers_org_workflow_scope "
    "ON mcp_servers (organization_id, workflow_scope, deleted_at)",
    "CREATE INDEX IF NOT EXISTS ix_mcp_workflow_tools_org_workflow_lifecycle "
    "ON mcp_workflow_tools (organization_id, workflow_id, deleted_at)",
    "CREATE INDEX IF NOT EXISTS ix_mcp_workflow_tools_server_sync_lifecycle "
    "ON mcp_workflow_tools (server_id, sync_status, archived_at, deleted_at)",
)


async def run_migration_on_connection(connection) -> None:
    """Apply the workflow-scope migration inside the caller's transaction."""
    await connection.execute(
        text("SELECT pg_advisory_xact_lock(:key)"),
        {"key": MIGRATION_LOCK_KEY},
    )
    for statement in WORKFLOW_SCOPE_DDL:
        await connection.execute(text(statement))


async def run_migration() -> None:
    """Apply the workflow-scope migration through the application engine."""
    async with engine.begin() as connection:
        await run_migration_on_connection(connection)
    logger.info("Migration complete: MCP workflow scopes")


if __name__ == "__main__":
    asyncio.run(run_migration())
