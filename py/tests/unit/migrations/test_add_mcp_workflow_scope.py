"""Contract tests for the additive MCP workflow-scope migration."""

from pathlib import Path

import pytest


def test_workflow_scope_migration_defines_backfills_and_constraints() -> None:
    from migrations.schema.add_mcp_workflow_scope import WORKFLOW_SCOPE_DDL

    sql = "\n".join(WORKFLOW_SCOPE_DDL)
    assert "ADD COLUMN IF NOT EXISTS workflow_scope" in sql
    assert "ADD COLUMN IF NOT EXISTS management_mode" in sql
    assert "ADD COLUMN IF NOT EXISTS accepted_workflow_id" in sql
    assert "SET workflow_scope = 'selected'" in sql
    assert "SET management_mode = 'selected'" in sql
    assert "fk_mcp_workflow_tools_server_org_scope" in sql
    assert "fk_mcp_invocations_workflow_identity" in sql
    assert "fk_mcp_invocations_accepted_deployment" in sql
    assert "ck_mcp_invocation_workflow_snapshot" in sql
    assert "VALIDATE CONSTRAINT" in sql


@pytest.mark.asyncio
async def test_workflow_scope_connection_migration_is_repeatable() -> None:
    from migrations.schema.add_mcp_workflow_scope import (
        MIGRATION_LOCK_KEY,
        WORKFLOW_SCOPE_DDL,
        run_migration_on_connection,
    )

    class Connection:
        def __init__(self) -> None:
            self.calls: list[tuple[str, dict | None]] = []

        async def execute(self, statement, parameters=None) -> None:
            self.calls.append((str(statement), parameters))

    connection = Connection()
    await run_migration_on_connection(connection)
    await run_migration_on_connection(connection)

    assert len(connection.calls) == 2 * (len(WORKFLOW_SCOPE_DDL) + 1)
    assert connection.calls[0] == (
        "SELECT pg_advisory_xact_lock(:key)",
        {"key": MIGRATION_LOCK_KEY},
    )
    assert connection.calls[len(WORKFLOW_SCOPE_DDL) + 1] == connection.calls[0]


def test_cli_and_startup_share_the_same_schema_migration():
    assert "await run_migrations()" in Path("migrate.py").read_text()
    source = Path("app/api/system.py").read_text()
    assert source.index("Base.metadata.create_all") < source.index("run_mcp_workflow_scope_migration(conn)")


def test_startup_readiness_waits_for_scope_migration() -> None:
    source = Path("app/api/system.py").read_text()
    migration = source.index("await add_scope()")
    ready = source.index("set_mcp_schema_ready(True)")
    assert migration < ready
    startup_repair = source.index("await reconcile_mcp_workflow_publications()")
    assert ready < startup_repair
