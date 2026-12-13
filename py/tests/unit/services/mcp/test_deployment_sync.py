from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from app.models.mcp_publishing import McpWorkflowTool
from app.services.mcp.deployment_sync import transition_workflow_publications


class _ScalarRows:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def all(self) -> list[object]:
        return self._rows


class _Result:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def scalars(self) -> _ScalarRows:
        return _ScalarRows(self._rows)


def _workflow(
    *,
    organization_id: uuid.UUID,
    deployment_id: uuid.UUID | None,
    status: str = "active",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        organization_id=organization_id,
        live_deployment_id=deployment_id,
        status=status,
        name="Customer Intake",
    )


def _deployment(
    workflow: SimpleNamespace,
    *,
    deployment_id: uuid.UUID,
    schema: dict | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=deployment_id,
        workflow_id=workflow.id,
        organization_id=workflow.organization_id,
        name="Customer Intake",
        description="Collect a customer request.",
        version="2.0.0",
        workflow_schema=schema
        or {
            "state_schema": {
                "fields": {"query": {"type": "string", "required": True}}
            }
        },
        input={},
    )


def _server(
    *, organization_id: uuid.UUID, workflow_scope: str, version: int
) -> SimpleNamespace:
    server_id = uuid.uuid4()
    return SimpleNamespace(
        id=server_id,
        organization_id=organization_id,
        workflow_scope=workflow_scope,
        version=version,
        updated_at=None,
        deleted_at=None,
    )


def _mapping(
    *,
    server: SimpleNamespace,
    workflow: SimpleNamespace,
    external_name: str,
) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        server_id=server.id,
        organization_id=workflow.organization_id,
        management_mode=server.workflow_scope,
        workflow_id=workflow.id,
        source_deployment_id=uuid.uuid4(),
        external_name=external_name,
        published_description="Old description",
        description_overridden=False,
        published_input_schema={"type": "object"},
        parameter_description_overrides={},
        schema_sha256="0" * 64,
        sync_status="current",
        sync_error_code=None,
        synced_at=None,
        timeout_seconds=120,
        archived_at=None,
        deleted_at=None,
        updated_at=None,
    )


def _db(
    *,
    servers: list[object],
    mappings: list[object],
    builtins: list[object] | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                _Result(servers),
                _Result(mappings),
                _Result(builtins or []),
            ]
        ),
        flush=AsyncMock(),
        add=Mock(),
    )


@pytest.mark.asyncio
async def test_transition_advances_selected_and_scope_managed_tools_in_place() -> None:
    organization_id = uuid.uuid4()
    deployment_id = uuid.uuid4()
    workflow = _workflow(
        organization_id=organization_id,
        deployment_id=deployment_id,
    )
    deployment = _deployment(workflow, deployment_id=deployment_id)
    selected_server = _server(
        organization_id=organization_id,
        workflow_scope="selected",
        version=4,
    )
    broad_server = _server(
        organization_id=organization_id,
        workflow_scope="all_deployed",
        version=8,
    )
    selected_tool = _mapping(
        server=selected_server,
        workflow=workflow,
        external_name="explicit_customer_intake",
    )
    broad_tool = _mapping(
        server=broad_server,
        workflow=workflow,
        external_name="customer_intake",
    )
    original_identities = [
        (selected_tool.id, selected_tool.external_name),
        (broad_tool.id, broad_tool.external_name),
    ]
    db = _db(
        servers=[selected_server, broad_server],
        mappings=[selected_tool, broad_tool],
    )

    summary = await transition_workflow_publications(
        db,
        organization_id=organization_id,
        workflow=workflow,
        live_deployment=deployment,
        actor_user_id=uuid.uuid4(),
        cause="deploy",
    )

    assert summary.created == 0
    assert summary.updated == 2
    assert summary.invalid == 0
    assert summary.unmaterialized == 0
    assert [
        (selected_tool.id, selected_tool.external_name),
        (broad_tool.id, broad_tool.external_name),
    ] == original_identities
    assert selected_tool.source_deployment_id == deployment_id
    assert broad_tool.source_deployment_id == deployment_id
    assert selected_tool.sync_status == broad_tool.sync_status == "current"
    assert [selected_server.version, broad_server.version] == [5, 9]
    db.flush.assert_awaited()


@pytest.mark.asyncio
async def test_first_deployment_materializes_broad_scope_tool() -> None:
    organization_id = uuid.uuid4()
    deployment_id = uuid.uuid4()
    workflow = _workflow(
        organization_id=organization_id,
        deployment_id=deployment_id,
    )
    deployment = _deployment(workflow, deployment_id=deployment_id)
    server = _server(
        organization_id=organization_id,
        workflow_scope="all_deployed",
        version=2,
    )
    db = _db(servers=[server], mappings=[])

    summary = await transition_workflow_publications(
        db,
        organization_id=organization_id,
        workflow=workflow,
        live_deployment=deployment,
        actor_user_id=uuid.uuid4(),
        cause="first_deploy",
    )

    created_tools = [
        call.args[0]
        for call in db.add.call_args_list
        if isinstance(call.args[0], McpWorkflowTool)
    ]
    assert summary.created == 1
    assert summary.updated == 0
    assert summary.invalid == 0
    assert len(created_tools) == 1
    assert created_tools[0].workflow_id == workflow.id
    assert created_tools[0].source_deployment_id == deployment_id
    assert created_tools[0].management_mode == "all_deployed"
    assert created_tools[0].sync_status == "current"
    assert server.version == 3


@pytest.mark.asyncio
async def test_invalid_replacement_fails_closed_without_rejecting_deployment() -> None:
    organization_id = uuid.uuid4()
    deployment_id = uuid.uuid4()
    workflow = _workflow(
        organization_id=organization_id,
        deployment_id=deployment_id,
    )
    deployment = _deployment(
        workflow,
        deployment_id=deployment_id,
        schema={"nodes": []},
    )
    server = _server(
        organization_id=organization_id,
        workflow_scope="selected",
        version=1,
    )
    tool = _mapping(
        server=server,
        workflow=workflow,
        external_name="stable_name",
    )
    db = _db(servers=[server], mappings=[tool])

    summary = await transition_workflow_publications(
        db,
        organization_id=organization_id,
        workflow=workflow,
        live_deployment=deployment,
        actor_user_id=uuid.uuid4(),
        cause="deploy",
    )

    assert summary.created == 0
    assert summary.updated == 0
    assert summary.invalid == 1
    assert tool.source_deployment_id == deployment_id
    assert tool.external_name == "stable_name"
    assert tool.sync_status == "invalid"
    assert tool.sync_error_code == "INVALID_TOOL_INTERFACE"
    assert tool.published_input_schema is None
    assert tool.schema_sha256 is None
    assert server.version == 2


@pytest.mark.asyncio
async def test_deactivation_invalidates_existing_mapping_without_creating_new_one() -> None:
    organization_id = uuid.uuid4()
    workflow = _workflow(organization_id=organization_id, deployment_id=None)
    server = _server(
        organization_id=organization_id,
        workflow_scope="all_deployed",
        version=5,
    )
    tool = _mapping(
        server=server,
        workflow=workflow,
        external_name="customer_intake",
    )
    previous_deployment_id = tool.source_deployment_id
    db = _db(servers=[server], mappings=[tool])

    summary = await transition_workflow_publications(
        db,
        organization_id=organization_id,
        workflow=workflow,
        live_deployment=None,
        actor_user_id=uuid.uuid4(),
        cause="deactivate",
    )

    assert summary.created == 0
    assert summary.updated == 0
    assert summary.invalid == 1
    assert tool.source_deployment_id == previous_deployment_id
    assert tool.sync_status == "invalid"
    assert tool.sync_error_code == "WORKFLOW_NOT_DEPLOYED"
    assert server.version == 6


@pytest.mark.asyncio
async def test_repeating_current_transition_is_a_noop() -> None:
    organization_id = uuid.uuid4()
    deployment_id = uuid.uuid4()
    workflow = _workflow(
        organization_id=organization_id,
        deployment_id=deployment_id,
    )
    deployment = _deployment(workflow, deployment_id=deployment_id)
    server = _server(
        organization_id=organization_id,
        workflow_scope="selected",
        version=3,
    )
    tool = _mapping(
        server=server,
        workflow=workflow,
        external_name="stable_name",
    )
    first_db = _db(servers=[server], mappings=[tool])
    await transition_workflow_publications(
        first_db,
        organization_id=organization_id,
        workflow=workflow,
        live_deployment=deployment,
        actor_user_id=uuid.uuid4(),
        cause="deploy",
    )
    version_after_first_transition = server.version
    second_db = _db(servers=[server], mappings=[tool])

    summary = await transition_workflow_publications(
        second_db,
        organization_id=organization_id,
        workflow=workflow,
        live_deployment=deployment,
        actor_user_id=uuid.uuid4(),
        cause="retry",
    )

    assert summary.created == summary.updated == summary.invalid == 0
    assert summary.affected_server_ids == ()
    assert server.version == version_after_first_transition
    second_db.flush.assert_not_awaited()


@pytest.mark.asyncio
async def test_archiving_workflow_invalidates_publication_but_preserves_live_snapshot() -> None:
    organization_id = uuid.uuid4()
    deployment_id = uuid.uuid4()
    workflow = _workflow(
        organization_id=organization_id,
        deployment_id=deployment_id,
        status="archived",
    )
    deployment = _deployment(workflow, deployment_id=deployment_id)
    server = _server(
        organization_id=organization_id,
        workflow_scope="all_deployed",
        version=1,
    )
    tool = _mapping(
        server=server,
        workflow=workflow,
        external_name="customer_intake",
    )
    db = _db(servers=[server], mappings=[tool])

    summary = await transition_workflow_publications(
        db,
        organization_id=organization_id,
        workflow=workflow,
        live_deployment=deployment,
        actor_user_id=uuid.uuid4(),
        cause="workflow_archived",
    )

    assert summary.invalid == 1
    assert tool.source_deployment_id == deployment_id
    assert tool.sync_status == "invalid"
    assert tool.sync_error_code == "WORKFLOW_ARCHIVED"
