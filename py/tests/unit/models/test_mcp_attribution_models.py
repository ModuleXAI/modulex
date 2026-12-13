from __future__ import annotations

from app.models.audit_log import AuditLog
from app.models.credential import CredentialUsageLog
from app.models.workflow_run import WorkflowRun

MCP_COLUMNS = {
    "mcp_invocation_id",
    "mcp_server_id",
    "mcp_service_principal_id",
    "mcp_tool_id",
    "mcp_key_id",
    "mcp_oauth_grant_id",
    "correlation_id",
}


def test_workflow_run_has_first_class_mcp_trigger_and_attribution() -> None:
    assert MCP_COLUMNS <= set(WorkflowRun.__table__.columns.keys())
    trigger = next(
        constraint
        for constraint in WorkflowRun.__table__.constraints
        if constraint.name == "check_workflow_run_trigger_type"
    )
    assert "mcp" in str(trigger.sqltext)
    assert any(
        constraint.name == "check_workflow_run_mcp_attribution"
        for constraint in WorkflowRun.__table__.constraints
    )


def test_usage_models_have_joinable_mcp_attribution() -> None:
    assert MCP_COLUMNS <= set(CredentialUsageLog.__table__.columns.keys())
    assert CredentialUsageLog.__table__.c.user_id.nullable is True


def test_audit_events_have_first_class_mcp_identity() -> None:
    expected = MCP_COLUMNS - {"mcp_invocation_id"}
    expected.add("mcp_invocation_id")
    assert expected <= set(AuditLog.__table__.columns.keys())
    assert any(
        constraint.name == "ck_audit_mcp_identity"
        for constraint in AuditLog.__table__.constraints
    )
