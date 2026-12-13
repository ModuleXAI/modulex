from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.services import workflow_executor_service as executor
from app.services.mcp.identity import McpServiceIdentity
from app.services.mcp.context import McpExecutionContext


def _context() -> McpExecutionContext:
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
        deadline_at=datetime.now(UTC) + timedelta(seconds=30),
    )


@pytest.mark.asyncio
async def test_awaitable_runner_persists_mcp_identity_and_uses_shared_core(monkeypatch) -> None:
    context = _context()
    starts: list[dict] = []
    core_calls: list[dict] = []
    order: list[str] = []

    async def fake_start(_maker, **kwargs):
        order.append("start")
        starts.append(kwargs)

    expected = executor.WorkflowExecutionOutcome(
        status="succeeded", final_node="done", output={"answer": 42}
    )

    async def fake_core(**kwargs):
        order.append("core")
        core_calls.append(kwargs)
        return expected

    monkeypatch.setattr(executor, "persist_run_start", fake_start)
    monkeypatch.setattr(executor, "_execute_workflow_core", fake_core)

    result = await executor.execute_workflow_awaitable(
        workflow_def=SimpleNamespace(),
        input_data={"question": "hello"},
        config={"configurable": {"thread_id": "thread"}},
        run_id=f"mcp_{context.invocation_id.hex}",
        thread_id="thread",
        workflow_id=uuid.uuid4(),
        deployment_id=uuid.uuid4(),
        db_session_maker=object(),
        execution_context=context,
        timeout=20,
    )

    assert result is expected
    assert starts[0]["trigger_type"] == "mcp"
    assert starts[0]["strict"] is True
    # No human is attributable to an MCP invocation, and the column stays empty whether the caller
    # passes it as None or leaves it out — the identity supplies the attribution columns now, and
    # an MCP identity has no user among them.
    assert starts[0].get("user_id") is None
    assert starts[0].get("api_key_id") is None
    assert starts[0]["mcp_invocation_id"] == context.invocation_id
    assert starts[0]["mcp_server_id"] == context.server_id
    assert starts[0]["mcp_tool_id"] == context.tool_id
    assert starts[0]["mcp_key_id"] == context.credential_id
    assert starts[0]["mcp_oauth_grant_id"] is None
    assert core_calls[0]["organization_id"] == str(context.organization_id)
    assert core_calls[0]["user_id"] == str(context.service_principal_id)
    assert core_calls[0]["raise_on_error"] is True
    assert core_calls[0]["strict_persistence"] is True
    assert isinstance(core_calls[0]["mcp_request_identity"], McpServiceIdentity)
    assert order == ["start", "core"]


@pytest.mark.asyncio
async def test_awaitable_runner_records_timeout_and_does_not_hide_it(monkeypatch) -> None:
    context = _context()
    terminals: list[dict] = []

    async def fake_start(*_args, **_kwargs):
        return None

    async def fake_terminal(_maker, **kwargs):
        terminals.append(kwargs)

    async def timeout_core(**_kwargs):
        raise TimeoutError

    monkeypatch.setattr(executor, "persist_run_start", fake_start)
    monkeypatch.setattr(executor, "persist_run_terminal", fake_terminal)
    monkeypatch.setattr(executor, "_execute_workflow_core", timeout_core)

    with pytest.raises(TimeoutError):
        await executor.execute_workflow_awaitable(
            workflow_def=SimpleNamespace(),
            input_data={},
            config={},
            run_id=f"mcp_{context.invocation_id.hex}",
            thread_id="thread",
            workflow_id=uuid.uuid4(),
            deployment_id=uuid.uuid4(),
            db_session_maker=object(),
            execution_context=context,
            timeout=1,
        )

    assert terminals == [
        {
            "run_id": f"mcp_{context.invocation_id.hex}",
            "organization_id": str(context.organization_id),
            "status": "failed",
            "error": "Workflow execution timed out",
            "strict": True,
        }
    ]


def test_service_request_identity_is_threaded_through_builder_and_tool_executor() -> None:
    import inspect

    from app.services.workflow_engine import NodeFunctionFactory, WorkflowBuilder, record_llm_usage
    from app.tools.auto_loader import AutoToolFactory, create_tools_from_db_list
    from app.tools.tool_executor import ToolExecutor

    for callable_ in (
        WorkflowBuilder.__init__,
        NodeFunctionFactory.__init__,
        record_llm_usage,
        AutoToolFactory.__init__,
        create_tools_from_db_list,
        ToolExecutor.__init__,
    ):
        assert "mcp_request_identity" in inspect.signature(callable_).parameters
