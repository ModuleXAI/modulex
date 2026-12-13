from __future__ import annotations

import uuid

import pytest

from app.models.mcp_publishing import McpBuiltinTool, McpServer
from app.models.workflow import Workflow
from app.models.workflow_deployment import WorkflowDeployment
from app.services.mcp.publication import McpPublicationError, prepare_workflow_tool
from app.services.mcp.tool_catalog import (
    decode_tool_cursor,
    encode_tool_cursor,
    get_builtin_tool_definition,
)


def _workflow_fixture():
    organization_id = uuid.uuid4()
    workflow_id = uuid.uuid4()
    deployment_id = uuid.uuid4()
    server = McpServer(id=uuid.uuid4(), organization_id=organization_id, name="MCP")
    workflow = Workflow(
        id=workflow_id,
        organization_id=organization_id,
        name="Customer Intake",
        status="active",
        workflow_schema={},
        live_deployment_id=deployment_id,
    )
    deployment = WorkflowDeployment(
        id=deployment_id,
        workflow_id=workflow_id,
        organization_id=organization_id,
        deployed_by=uuid.uuid4(),
        name="Customer Intake",
        description="Handle a new customer",
        workflow_schema={
            "state_schema": {
                "fields": {"customer": {"type": "string", "required": True}}
            }
        },
        input={},
        config={},
    )
    return server, workflow, deployment


def test_prepare_workflow_tool_snapshots_only_aligned_live_deployment() -> None:
    server, workflow, deployment = _workflow_fixture()
    tool = prepare_workflow_tool(
        server=server,
        workflow=workflow,
        deployment=deployment,
        actor_user_id=uuid.uuid4(),
        requested_name=None,
        description_override=None,
        timeout_seconds=120,
    )
    assert tool.server_id == server.id
    assert tool.workflow_id == workflow.id
    assert tool.source_deployment_id == workflow.live_deployment_id
    assert tool.external_name == "customer_intake"
    assert tool.published_input_schema["required"] == ["customer"]
    assert len(tool.schema_sha256) == 64


def test_prepare_workflow_tool_rejects_cross_tenant_and_stale_deployment() -> None:
    server, workflow, deployment = _workflow_fixture()
    workflow.organization_id = uuid.uuid4()
    with pytest.raises(McpPublicationError, match="organization"):
        prepare_workflow_tool(
            server=server,
            workflow=workflow,
            deployment=deployment,
            actor_user_id=uuid.uuid4(),
            requested_name=None,
            description_override=None,
            timeout_seconds=120,
        )

    server, workflow, deployment = _workflow_fixture()
    workflow.live_deployment_id = uuid.uuid4()
    with pytest.raises(McpPublicationError, match="active deployment"):
        prepare_workflow_tool(
            server=server,
            workflow=workflow,
            deployment=deployment,
            actor_user_id=uuid.uuid4(),
            requested_name=None,
            description_override=None,
            timeout_seconds=120,
        )


def test_reserved_builtin_names_cannot_be_workflow_names() -> None:
    server, workflow, deployment = _workflow_fixture()
    with pytest.raises(McpPublicationError, match="reserved"):
        prepare_workflow_tool(
            server=server,
            workflow=workflow,
            deployment=deployment,
            actor_user_id=uuid.uuid4(),
            requested_name="files_list",
            description_override=None,
            timeout_seconds=120,
        )


def test_cursor_round_trip_is_server_version_bound() -> None:
    tool_id = uuid.uuid4()
    cursor = encode_tool_cursor("knowledge_search", tool_id, server_version=7)
    assert decode_tool_cursor(cursor, expected_server_version=7) == (
        "knowledge_search",
        tool_id,
    )
    with pytest.raises(ValueError, match="stale"):
        decode_tool_cursor(cursor, expected_server_version=8)
    with pytest.raises(ValueError, match="Invalid"):
        decode_tool_cursor("not-a-cursor", expected_server_version=7)


def test_builtin_tool_schemas_are_closed_and_bounded() -> None:
    definition = get_builtin_tool_definition("files_write_text")
    assert definition.name == "files_write_text"
    assert definition.inputSchema["additionalProperties"] is False
    assert definition.inputSchema["required"] == ["file_name", "content"]
    with pytest.raises(ValueError):
        get_builtin_tool_definition("files_delete")


def test_workflow_discovery_copy_matches_both_workflow_scope_modes() -> None:
    definition = get_builtin_tool_definition("workflows_list_available")
    assert definition.description == "List workflows available on this MCP server."


def test_builtin_model_is_an_explicit_capability_not_implicit_server_access() -> None:
    builtin = McpBuiltinTool(
        server_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        tool_name="knowledge_list",
    )
    assert builtin.is_discoverable


def test_builtin_tools_advertise_truthful_safety_annotations() -> None:
    read_tool = get_builtin_tool_definition("files_get_content")
    write_tool = get_builtin_tool_definition("files_append_text")
    assert read_tool.annotations.readOnlyHint is True
    assert read_tool.annotations.destructiveHint is False
    assert read_tool.annotations.idempotentHint is True
    assert write_tool.annotations.readOnlyHint is False
    assert write_tool.annotations.destructiveHint is False
    assert write_tool.annotations.idempotentHint is False
