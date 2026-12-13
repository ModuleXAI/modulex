"""Contract tests for inbound MCP publishing persistence models."""

from datetime import UTC, datetime, timedelta
from importlib.util import find_spec

from sqlalchemy import CheckConstraint, UniqueConstraint


def test_mcp_publishing_model_module_exists() -> None:
    assert find_spec("app.models.mcp_publishing") is not None


def test_declares_all_publishing_tables() -> None:
    from app.models.mcp_publishing import (
        McpBuiltinTool,
        McpInvocation,
        McpOAuthGrant,
        McpOAuthRefreshToken,
        McpServer,
        McpServerApiKey,
        McpWorkflowTool,
    )

    assert {
        model.__tablename__
        for model in (
            McpServer,
            McpServerApiKey,
            McpWorkflowTool,
            McpBuiltinTool,
            McpOAuthGrant,
            McpOAuthRefreshToken,
            McpInvocation,
        )
    } == {
        "mcp_servers",
        "mcp_server_api_keys",
        "mcp_workflow_tools",
        "mcp_server_builtin_tools",
        "mcp_oauth_grants",
        "mcp_oauth_refresh_tokens",
        "mcp_invocations",
    }


def test_server_is_the_stable_service_principal() -> None:
    from app.models.mcp_publishing import McpServer

    server = McpServer()
    assert server.service_principal_id == server.id
    assert "service_principal_id" not in McpServer.__table__.columns


def test_server_key_model_never_has_plaintext_storage() -> None:
    from app.models.mcp_publishing import McpServerApiKey

    columns = set(McpServerApiKey.__table__.columns.keys())
    assert "key_hash" in columns
    assert "key_hint" in columns
    assert not columns.intersection({"key", "secret", "plaintext", "encrypted_key"})


def test_server_key_validity_respects_window_and_revocation() -> None:
    from app.models.mcp_publishing import McpServerApiKey

    now = datetime.now(UTC)
    key = McpServerApiKey(
        not_before=now - timedelta(minutes=1),
        expires_at=now + timedelta(minutes=1),
    )
    assert key.is_valid_at(now)

    key.revoked_at = now
    assert not key.is_valid_at(now)


def test_invocation_authentication_constraint_is_declared() -> None:
    from app.models.mcp_publishing import McpInvocation

    checks = {
        constraint.name
        for constraint in McpInvocation.__table__.constraints
        if isinstance(constraint, CheckConstraint)
    }
    assert "ck_mcp_invocation_auth_subject" in checks
    assert "ck_mcp_invocation_service_principal" in checks
    assert "ck_mcp_invocation_tool_identity" in checks
    assert "ck_mcp_replay_response_bytes" in checks
    assert not any(key.startswith("admission_") for key in McpInvocation.__table__.columns.keys())


def test_server_and_child_models_expose_composite_tenant_keys() -> None:
    from app.models.mcp_publishing import McpInvocation, McpServer, McpServerApiKey

    uniques = {
        tuple(constraint.columns.keys())
        for constraint in McpServer.__table__.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert ("id", "organization_id") in uniques

    invocation_uniques = {
        tuple(constraint.columns.keys())
        for constraint in McpInvocation.__table__.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert ("id", "organization_id") in invocation_uniques

    key_fks = {
        tuple(fk.parent.name for fk in constraint.elements)
        for constraint in McpServerApiKey.__table__.foreign_key_constraints
    }
    assert ("server_id", "organization_id") in key_fks


def test_workflow_scope_and_mapping_mode_are_database_aligned() -> None:
    from app.models.mcp_publishing import McpServer, McpWorkflowTool

    assert McpServer.__table__.c.workflow_scope.default.arg == "selected"
    assert McpWorkflowTool.__table__.c.management_mode.default.arg == "selected"

    server_uniques = {
        tuple(constraint.columns.keys())
        for constraint in McpServer.__table__.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert ("id", "organization_id", "workflow_scope") in server_uniques

    mapping_fks = {
        tuple(element.parent.name for element in constraint.elements)
        for constraint in McpWorkflowTool.__table__.foreign_key_constraints
    }
    assert ("server_id", "organization_id", "management_mode") in mapping_fks


def test_workflow_invocation_pins_workflow_and_deployment() -> None:
    from app.models.mcp_publishing import McpInvocation

    assert "accepted_workflow_id" in McpInvocation.__table__.columns
    assert "accepted_deployment_id" in McpInvocation.__table__.columns

    checks = {
        constraint.name
        for constraint in McpInvocation.__table__.constraints
        if isinstance(constraint, CheckConstraint)
    }
    assert "ck_mcp_invocation_workflow_snapshot" in checks

    invocation_fks = {
        tuple(element.parent.name for element in constraint.elements)
        for constraint in McpInvocation.__table__.foreign_key_constraints
    }
    assert (
        "workflow_tool_id",
        "accepted_workflow_id",
        "server_id",
        "organization_id",
    ) in invocation_fks
    assert (
        "accepted_deployment_id",
        "accepted_workflow_id",
        "organization_id",
    ) in invocation_fks
