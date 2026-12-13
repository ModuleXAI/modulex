"""Contract tests for the additive inbound MCP schema migration."""

from pathlib import Path

import pytest


def test_migration_defines_pre_create_tenant_indexes() -> None:
    from migrations.schema.add_mcp_publishing import PRE_CREATE_SQL

    sql = "\n".join(PRE_CREATE_SQL)
    assert "uq_workflows_id_org" in sql
    assert "uq_workflow_deployments_id_workflow_org" in sql
    assert "CREATE UNIQUE INDEX IF NOT EXISTS" in sql


@pytest.mark.asyncio
async def test_pre_create_migration_is_idempotent() -> None:
    from migrations.schema.add_mcp_publishing import prepare_mcp_tenancy_constraints

    class Connection:
        def __init__(self) -> None:
            self.statements: list[str] = []

        async def execute(self, statement) -> None:
            self.statements.append(str(statement))

    connection = Connection()
    await prepare_mcp_tenancy_constraints(connection)
    await prepare_mcp_tenancy_constraints(connection)

    assert len(connection.statements) == 4
    assert all("IF NOT EXISTS" in statement for statement in connection.statements)


def test_startup_prepares_tenancy_before_create_all() -> None:
    source = Path("app/api/system.py").read_text()
    prepare = source.index("prepare_mcp_tenancy_constraints(conn)")
    create_all = source.index("Base.metadata.create_all")
    assert prepare < create_all


def test_migration_contains_live_deployment_alignment_constraint() -> None:
    from migrations.schema.add_mcp_publishing import LIVE_DEPLOYMENT_CONSTRAINT_SQL

    sql = LIVE_DEPLOYMENT_CONSTRAINT_SQL
    assert "live_deployment_id, id, organization_id" in sql
    assert "workflow_deployments(id, workflow_id, organization_id)" in sql
    assert "NOT VALID" in sql


def test_migration_adds_first_class_mcp_attribution_to_existing_tables() -> None:
    from migrations.schema.add_mcp_publishing import ATTRIBUTION_SQL

    sql = "\n".join(ATTRIBUTION_SQL)
    for table in (
        "workflow_runs",
        "credential_usage_logs",
        "audit_logs",
    ):
        assert f"ALTER TABLE IF EXISTS {table}" in sql
    for column in (
        "mcp_invocation_id",
        "mcp_server_id",
        "mcp_service_principal_id",
        "mcp_tool_id",
        "mcp_key_id",
        "mcp_oauth_grant_id",
        "correlation_id",
    ):
        assert column in sql
    # Never temporarily narrow the constraint while restarting a populated installation.
    from migrations.schema.add_projects_runtime import RUNTIME_DDL
    assert "check_workflow_run_trigger_type" not in sql
    shared = " ".join(RUNTIME_DDL)
    assert "check_workflow_run_trigger_type" in shared
    for trigger in ("manual", "api_key", "scheduled", "composer", "mcp", "project"):
        assert f"'{trigger}'" in shared
    assert "'mcp'" in sql
    assert "CREATE UNIQUE INDEX IF NOT EXISTS uq_workflow_runs_mcp_invocation" in sql
    assert "admission_reservation_id" not in sql


def test_migration_enforces_composite_tenant_identity_on_attribution() -> None:
    from migrations.schema.add_mcp_publishing import COMPOSITE_ATTRIBUTION_SQL

    sql = "\n".join(COMPOSITE_ATTRIBUTION_SQL)
    assert "uq_mcp_invocations_id_org" in sql
    for table in (
        "workflow_runs",
        "credential_usage_logs",
        "audit_logs",
    ):
        assert f"ALTER TABLE {table}" in sql
    assert "FOREIGN KEY (mcp_invocation_id, organization_id)" in sql
    assert "REFERENCES mcp_invocations(id, organization_id)" in sql
    assert "FOREIGN KEY (mcp_key_id, mcp_server_id, organization_id)" in sql
    assert "FOREIGN KEY (mcp_oauth_grant_id, mcp_server_id, organization_id)" in sql
    assert "NOT VALID" in sql
    assert "VALIDATE CONSTRAINT" in sql


def test_mcp_migration_serializes_across_starting_replicas() -> None:
    import inspect

    from migrations.schema.add_mcp_publishing import (
        MIGRATION_LOCK_KEY,
        MIGRATION_LOCK_TIMEOUT_MS,
        run_migration,
    )

    source = inspect.getsource(run_migration)
    assert MIGRATION_LOCK_KEY == 991001
    assert 0 < MIGRATION_LOCK_TIMEOUT_MS <= 30_000
    assert "pg_advisory_lock" in source
    assert "pg_advisory_unlock" in source


def test_startup_only_enables_mcp_after_successful_migration() -> None:
    source = Path("app/api/system.py").read_text()
    migration = source.index("await add_publishing()")
    ready = source.index("set_mcp_schema_ready(True)")
    failed = source.index("set_mcp_schema_ready(False)")
    assert failed < migration < ready


def test_mcp_readiness_has_a_deployment_probe() -> None:
    source = Path("app/api/system.py").read_text()
    assert '@router.get("/health/mcp")' in source
    assert "status_code=200 if ready else 503" in source
