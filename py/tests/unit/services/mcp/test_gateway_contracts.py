from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.models.mcp_publishing import McpInvocation
from app.services.knowledge import (
    KnowledgeBaseAccessDeniedError,
    KnowledgeBaseNotFoundError,
    SearchAccessDeniedError,
)
from app.services.mcp import gateway
from app.services.mcp.auth import McpAuthenticatedPrincipal
from app.services.mcp.identity import McpServiceIdentity
from app.services.mcp.context import McpExecutionContext
from app.services.mcp.gateway import (
    McpToolExecutionError,
    bounded_call_result,
    safe_file_metadata,
    safe_knowledge_metadata,
    validate_tool_arguments,
)
from app.services.mcp.tool_catalog import ResolvedMcpTool, get_builtin_tool_definition
from app.services.workflow_executor_service import WorkflowExecutionOutcome


def test_argument_validation_applies_defaults_and_rejects_extra_or_bad_uuid() -> None:
    tool = get_builtin_tool_definition("knowledge_search")
    valid = validate_tool_arguments(
        tool.inputSchema,
        {"knowledge_base_id": str(uuid.uuid4()), "query": "security controls"},
    )
    assert valid["result_count"] == 5
    assert valid["max_context_characters"] == 20_000
    with pytest.raises(McpToolExecutionError, match="arguments"):
        validate_tool_arguments(
            tool.inputSchema,
            {"knowledge_base_id": "not-a-uuid", "query": "x", "organization_id": "forged"},
        )


def test_file_projection_never_exposes_blob_key_or_tenant_column() -> None:
    projected = safe_file_metadata(
        {
            "id": str(uuid.uuid4()),
            "organization_id": str(uuid.uuid4()),
            "key": "tenant/private/blob-key",
            "original_name": "notes.md",
            "content_type": "text/markdown",
            "size": 12,
            "folder_id": None,
            "uploaded_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-01-01T00:00:00Z",
        }
    )
    assert projected["name"] == "notes.md"
    assert "key" not in projected
    assert "organization_id" not in projected


def test_knowledge_projection_drops_credentials_and_embedding_configuration() -> None:
    projected = safe_knowledge_metadata(
        {
            "id": str(uuid.uuid4()),
            "name": "Policies",
            "description": "Internal policies",
            "status": "active",
            "credential_id": str(uuid.uuid4()),
            "embedding_config": {"credential_id": "secret-reference"},
            "document_count": 3,
            "created_at": "2026-01-01T00:00:00Z",
        }
    )
    assert projected["name"] == "Policies"
    assert "credential_id" not in projected
    assert "embedding_config" not in projected


@pytest.mark.parametrize(
    "service_error",
    [
        KnowledgeBaseNotFoundError("sensitive missing identifier"),
        KnowledgeBaseAccessDeniedError("sensitive tenant details"),
        SearchAccessDeniedError("sensitive race details"),
    ],
)
@pytest.mark.asyncio
async def test_gateway_maps_inaccessible_knowledge_base_to_non_retryable_not_found(
    monkeypatch, service_error
) -> None:
    server_id = uuid.uuid4()
    organization_id = uuid.uuid4()
    invocation_id = uuid.uuid4()
    principal = McpAuthenticatedPrincipal(
        server_id=server_id,
        organization_id=organization_id,
        service_principal_id=server_id,
        authentication_method="server_key",
        credential_id=uuid.uuid4(),
        actor_type="service_principal",
        actor_user_id=None,
        auth_epoch=1,
        rate_limit_per_minute=60,
    )
    definition = get_builtin_tool_definition("knowledge_search")
    tool = ResolvedMcpTool(
        kind="builtin",
        id=uuid.uuid4(),
        name=definition.name,
        input_schema=definition.inputSchema,
        timeout_seconds=30,
    )
    finishes: list[dict] = []

    async def resolve_tool(*_args, **_kwargs):
        return tool

    async def claim_invocation(**_kwargs):
        return SimpleNamespace(id=invocation_id), None

    async def execute_builtin(*_args, **_kwargs):
        raise service_error

    async def finish_invocation(_context, **kwargs):
        finishes.append(kwargs)

    monkeypatch.setattr(gateway.McpToolCatalog, "resolve_tool", resolve_tool)
    monkeypatch.setattr(gateway, "_claim_invocation", claim_invocation)
    monkeypatch.setattr(gateway, "_execute_builtin", execute_builtin)
    monkeypatch.setattr(gateway, "_finish_invocation", finish_invocation)

    result = await gateway.McpExecutionGateway().call_tool(
        principal=principal,
        name="knowledge_search",
        arguments={
            "knowledge_base_id": str(uuid.uuid4()),
            "query": "tenant-safe lookup",
        },
        idempotency_key=None,
        correlation_id=uuid.uuid4(),
    )

    assert result["isError"] is True
    assert json.loads(result["content"][0]["text"]) == {
        "error": {"code": "knowledge_not_found", "retryable": False}
    }
    assert finishes == [
        {
            "status": "failed",
            "result": result,
            "error_code": "knowledge_not_found",
            "retryable": False,
        }
    ]


def test_call_result_is_json_text_and_respects_byte_budget() -> None:
    result = bounded_call_result({"ok": True, "items": [1, 2]})
    assert result["isError"] is False
    assert result["content"][0]["type"] == "text"
    assert json.loads(result["content"][0]["text"])["ok"] is True
    with pytest.raises(McpToolExecutionError, match="output"):
        bounded_call_result({"value": "x" * 600_000})
    with pytest.raises(McpToolExecutionError, match="output"):
        # The inner JSON fits, but JSON-escaping it inside CallToolResult does not.
        bounded_call_result({"value": '"' * 240_000})


class _SessionContext:
    def __init__(self) -> None:
        self.session = object()

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, *_args):
        return None


def _execution_context() -> McpExecutionContext:
    server_id = uuid.uuid4()
    organization_id = uuid.uuid4()
    return McpExecutionContext(
        server_id=server_id,
        organization_id=organization_id,
        service_principal_id=server_id,
        authentication_method="server_key",
        credential_id=uuid.uuid4(),
        actor_type="service_principal",
        actor_user_id=None,
        tool_id=uuid.uuid4(),
        tool_name="published_workflow",
        invocation_id=uuid.uuid4(),
        correlation_id=uuid.uuid4(),
        resource_organization_id=organization_id,
        trigger_source="mcp",
        deadline_at=datetime.now(UTC) + timedelta(seconds=60),
    )


@pytest.mark.asyncio
async def test_workflow_gateway_limits_before_execution(monkeypatch) -> None:
    context = _execution_context()
    tool = SimpleNamespace(
        id=context.tool_id,
        workflow_id=uuid.uuid4(),
        deployment_id=uuid.uuid4(),
        timeout_seconds=60,
    )
    # The real dataclass, not a stand-in: a hand-rolled namespace silently keeps the shape the
    # test was written against, so the gateway can start reading a field the fake never grows.
    resolved = gateway._ResolvedWorkflowSnapshot(
        workflow_def=SimpleNamespace(config=SimpleNamespace(recursion_limit=17)),
        default_input={"default": True},
        config={"recursion_limit": 12, "configurable": {"forged": True}},
    )
    calls: list[tuple[str, dict]] = []

    async def fake_resolve(*_args, **_kwargs):
        return resolved

    async def fake_consume(**kwargs):
        calls.append(("consume", kwargs))

    async def fake_execute(**kwargs):
        calls.append(("execute", kwargs))
        return WorkflowExecutionOutcome("succeeded", "answer", {"value": 42})

    monkeypatch.setattr(gateway, "_resolve_workflow_snapshot", fake_resolve)
    monkeypatch.setattr(gateway, "consume_sync_exec", fake_consume)
    monkeypatch.setattr(gateway, "execute_workflow_awaitable", fake_execute)

    result = await gateway._execute_workflow(tool, {"question": "hi"}, context)
    assert [name for name, _ in calls] == ["consume", "execute"]
    assert calls[0][1]["user_id"] is None
    assert isinstance(calls[0][1]["request_identity"], McpServiceIdentity)
    assert calls[0][1]["organization_id"] == str(context.organization_id)
    execution = calls[1][1]
    assert execution["input_data"] == {"default": True, "question": "hi"}
    assert execution["config"]["configurable"] == {
        "thread_id": f"mcp_{context.invocation_id.hex}"
    }
    assert result == {
        "run_id": f"mcp_{context.invocation_id.hex}",
        "status": "succeeded",
        "final_node": "answer",
        "output": {"value": 42},
    }


@pytest.mark.asyncio
async def test_workflow_gateway_prevents_execution_on_rate_denial(monkeypatch) -> None:
    context = _execution_context()
    tool = SimpleNamespace(
        id=context.tool_id,
        workflow_id=uuid.uuid4(),
        deployment_id=uuid.uuid4(),
        timeout_seconds=60,
    )
    async def fake_resolve(*_args, **_kwargs):
        return gateway._ResolvedWorkflowSnapshot(
            workflow_def=SimpleNamespace(config=SimpleNamespace(recursion_limit=17)),
            default_input={},
            config={},
        )

    from app.core.limit_errors import rate_denied

    async def reject(**kwargs):
        raise rate_denied(key="sync_exec")

    async def unexpected(**kwargs):
        pytest.fail("A rate-limited workflow must not execute")

    monkeypatch.setattr(gateway, "_resolve_workflow_snapshot", fake_resolve)
    monkeypatch.setattr(gateway, "consume_sync_exec", reject)
    monkeypatch.setattr(gateway, "execute_workflow_awaitable", unexpected)
    with pytest.raises(gateway.LimitExceeded) as denial:
        await gateway._execute_workflow(tool, {}, context)
    assert denial.value.http_status == 429


async def _async_none():
    return None


class _ScalarValue:
    def __init__(self, value: int) -> None:
        self.value = value

    def scalar_one(self) -> int:
        return self.value


@pytest.mark.asyncio
async def test_invocation_capacity_is_serialized_and_bounded_per_org_and_server() -> None:
    principal = SimpleNamespace(
        organization_id=uuid.uuid4(),
        server_id=uuid.uuid4(),
    )
    db = SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                _ScalarValue(0),
                _ScalarValue(0),
                _ScalarValue(0),
                _ScalarValue(49),
                _ScalarValue(9),
            ]
        )
    )

    assert await gateway._invocation_capacity_available(
        db,
        principal=principal,
        now=datetime.now(UTC),
    )
    assert db.execute.await_count == 5


@pytest.mark.asyncio
async def test_invocation_capacity_rejects_at_the_organization_limit() -> None:
    principal = SimpleNamespace(
        organization_id=uuid.uuid4(),
        server_id=uuid.uuid4(),
    )
    db = SimpleNamespace(
        execute=AsyncMock(
            side_effect=[
                _ScalarValue(0),
                _ScalarValue(0),
                _ScalarValue(0),
                _ScalarValue(50),
            ]
        )
    )

    assert not await gateway._invocation_capacity_available(
        db,
        principal=principal,
        now=datetime.now(UTC),
    )
    assert db.execute.await_count == 4


@pytest.mark.asyncio
async def test_invocation_claim_sets_lock_timeout_before_idempotency_lookup(monkeypatch) -> None:
    events: list[str] = []

    class Session:
        async def execute(self, statement, *_args, **_kwargs):
            events.append(str(statement))
            raise RuntimeError("stop after first database operation")

    class SessionContext:
        async def __aenter__(self):
            return Session()

        async def __aexit__(self, *_args):
            return None

    monkeypatch.setattr(gateway, "AsyncSessionLocal", SessionContext)
    principal = SimpleNamespace(
        organization_id=uuid.uuid4(),
        server_id=uuid.uuid4(),
        authentication_method="server_key",
        credential_id=uuid.uuid4(),
    )
    tool = SimpleNamespace(
        id=uuid.uuid4(), kind="builtin", name="files_list", timeout_seconds=30
    )

    with pytest.raises(RuntimeError, match="first database operation"):
        await gateway._claim_invocation(
            principal=principal,
            tool=tool,
            arguments={},
            idempotency_key="retry-key",
            correlation_id=uuid.uuid4(),
        )

    assert events == ["SET LOCAL lock_timeout = '1s'"]


@pytest.mark.asyncio
async def test_workflow_invocation_claim_pins_workflow_and_deployment(monkeypatch) -> None:
    captured: list[McpInvocation] = []

    class Session:
        async def execute(self, *_args, **_kwargs):
            return None

        def add(self, invocation: McpInvocation) -> None:
            captured.append(invocation)

        async def commit(self) -> None:
            return None

    class SessionContext:
        async def __aenter__(self):
            return Session()

        async def __aexit__(self, *_args):
            return None

    async def capacity_available(*_args, **_kwargs) -> bool:
        return True

    monkeypatch.setattr(gateway, "AsyncSessionLocal", SessionContext)
    monkeypatch.setattr(gateway, "_invocation_capacity_available", capacity_available)

    server_id = uuid.uuid4()
    workflow_id = uuid.uuid4()
    deployment_id = uuid.uuid4()
    principal = McpAuthenticatedPrincipal(
        server_id=server_id,
        organization_id=uuid.uuid4(),
        service_principal_id=server_id,
        authentication_method="server_key",
        credential_id=uuid.uuid4(),
        actor_type="service_principal",
        actor_user_id=None,
        auth_epoch=1,
        rate_limit_per_minute=60,
    )
    tool = SimpleNamespace(
        id=uuid.uuid4(),
        kind="workflow",
        name="published_workflow",
        workflow_id=workflow_id,
        deployment_id=deployment_id,
        timeout_seconds=30,
    )

    invocation, replay = await gateway._claim_invocation(
        principal=principal,
        tool=tool,
        arguments={"question": "hello"},
        idempotency_key=None,
        correlation_id=uuid.uuid4(),
    )

    assert replay is None
    assert captured == [invocation]
    assert invocation.accepted_workflow_id == workflow_id
    assert invocation.accepted_deployment_id == deployment_id


@pytest.mark.asyncio
async def test_redeploy_replays_old_invocation_but_new_key_pins_new_snapshot(
    monkeypatch,
) -> None:
    captured: list[McpInvocation] = []

    class Session:
        async def execute(self, *_args, **_kwargs):
            return None

        def add(self, invocation: McpInvocation) -> None:
            captured.append(invocation)

        async def commit(self) -> None:
            return None

        async def rollback(self) -> None:
            return None

    class SessionContext:
        async def __aenter__(self):
            return Session()

        async def __aexit__(self, *_args):
            return None

    server_id = uuid.uuid4()
    workflow_id = uuid.uuid4()
    mapping_id = uuid.uuid4()
    old_deployment_id = uuid.uuid4()
    new_deployment_id = uuid.uuid4()
    principal = McpAuthenticatedPrincipal(
        server_id=server_id,
        organization_id=uuid.uuid4(),
        service_principal_id=server_id,
        authentication_method="server_key",
        credential_id=uuid.uuid4(),
        actor_type="service_principal",
        actor_user_id=None,
        auth_epoch=1,
        rate_limit_per_minute=60,
    )
    tool = ResolvedMcpTool(
        kind="workflow",
        id=mapping_id,
        name="stable_workflow",
        input_schema={"type": "object"},
        timeout_seconds=30,
        workflow_id=workflow_id,
        deployment_id=new_deployment_id,
    )
    arguments = {"question": "hello"}
    request_sha256, _ = gateway._request_hash(tool.name, arguments)
    old_result = {"content": [{"type": "text", "text": "old result"}]}
    existing = McpInvocation(
        id=uuid.uuid4(),
        organization_id=principal.organization_id,
        server_id=server_id,
        workflow_tool_id=mapping_id,
        accepted_workflow_id=workflow_id,
        accepted_deployment_id=old_deployment_id,
        canonical_request_hash=request_sha256,
        status="succeeded",
        replay_response=old_result,
        idempotency_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    existing_results = iter([existing, None])

    async def existing_invocation(*_args, **_kwargs):
        return next(existing_results)

    async def capacity_available(*_args, **_kwargs) -> bool:
        return True

    monkeypatch.setattr(gateway, "AsyncSessionLocal", SessionContext)
    monkeypatch.setattr(gateway, "_existing_invocation", existing_invocation)
    monkeypatch.setattr(gateway, "_invocation_capacity_available", capacity_available)

    replayed_invocation, replay = await gateway._claim_invocation(
        principal=principal,
        tool=tool,
        arguments=arguments,
        idempotency_key="same-key",
        correlation_id=uuid.uuid4(),
    )
    new_invocation, new_replay = await gateway._claim_invocation(
        principal=principal,
        tool=tool,
        arguments=arguments,
        idempotency_key="new-key",
        correlation_id=uuid.uuid4(),
    )

    assert replayed_invocation is existing
    assert replay == old_result
    assert existing.accepted_deployment_id == old_deployment_id
    assert new_replay is None
    assert captured == [new_invocation]
    assert new_invocation.accepted_workflow_id == workflow_id
    assert new_invocation.accepted_deployment_id == new_deployment_id


def test_idempotency_disposition_replays_terminal_errors_and_expires_scope() -> None:
    now = datetime.now(UTC)
    invocation = McpInvocation(
        canonical_request_hash="a" * 64,
        status="failed",
        error_code="provider_unavailable",
        retryable=True,
        replay_response={"content": [], "isError": True},
        idempotency_expires_at=now + timedelta(hours=1),
    )
    disposition, replay = gateway._idempotency_disposition(
        invocation, request_sha256="a" * 64, now=now
    )
    assert disposition == "replay"
    assert replay == invocation.replay_response

    invocation.idempotency_expires_at = now - timedelta(seconds=1)
    disposition, replay = gateway._idempotency_disposition(
        invocation, request_sha256="a" * 64, now=now
    )
    assert disposition == "expired"
    assert replay is None


def test_idempotency_disposition_rejects_key_reuse_with_changed_arguments() -> None:
    invocation = McpInvocation(
        canonical_request_hash="a" * 64,
        status="succeeded",
        replay_response={"content": []},
        idempotency_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    with pytest.raises(McpToolExecutionError) as caught:
        gateway._idempotency_disposition(
            invocation,
            request_sha256="b" * 64,
            now=datetime.now(UTC),
        )
    assert caught.value.code == "idempotency_conflict"


@pytest.mark.asyncio
async def test_workflow_snapshot_flattens_stored_input_envelopes(monkeypatch) -> None:
    """A published default must equal the value an omitting caller inherits.

    Deployment input is persisted as {"type", "value"}; publication flattens it
    into the advertised `default`, but the snapshot handed to execution did not.
    A tool argument the caller omitted therefore reached the workflow as the
    envelope dict where the published schema promised a string. Asserted on the
    snapshot so that unwiring the call site fails here rather than silently.
    """
    schema = {
        "metadata": {"name": "W"},
        "nodes": [],
        "edges": [],
        "state_schema": {"fields": {"language": {"type": "string"}}},
    }
    deployment = SimpleNamespace(
        workflow_schema=schema,
        input={
            "language": {"type": "string", "value": "Turkish"},
            "already_flat": "plain",
        },
        config={},
    )

    class _Result:
        def one_or_none(self):
            return (object(), object(), deployment)

    class _Session:
        async def execute(self, *_args, **_kwargs):
            return _Result()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

    monkeypatch.setattr(gateway, "AsyncSessionLocal", _Session)

    tool = SimpleNamespace(
        id=uuid.uuid4(),
        workflow_id=uuid.uuid4(),
        deployment_id=uuid.uuid4(),
        timeout_seconds=60,
    )
    snapshot = await gateway._resolve_workflow_snapshot(tool, _execution_context())

    assert snapshot.default_input["language"] == "Turkish", (
        "the snapshot carried the storage envelope into execution; a caller that "
        "omits `language` would hand the workflow a dict, not a string"
    )
    assert snapshot.default_input["already_flat"] == "plain"
