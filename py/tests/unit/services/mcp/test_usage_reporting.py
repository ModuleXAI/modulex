from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy.exc import IntegrityError

from app.core.db_errors import is_postgres_unique_constraint, postgres_sqlstate
from app.services.mcp.identity import McpServiceIdentity
from app.services.workflow_engine import record_llm_usage
from app.tools import tool_executor


def _request_identity() -> McpServiceIdentity:
    server_id = uuid.uuid4()
    return McpServiceIdentity(
        resource_organization_id=uuid.uuid4(),
        service_principal_id=server_id,
        mcp_server_id=server_id,
        mcp_tool_id=uuid.uuid4(),
        mcp_invocation_id=uuid.uuid4(),
        mcp_key_id=uuid.uuid4(),
        mcp_oauth_grant_id=None,
        correlation_id=uuid.uuid4(),
    )


def test_only_the_expected_postgres_unique_constraint_is_a_duplicate() -> None:
    expected = SimpleNamespace(
        sqlstate="23505", constraint_name="uq_usage_idempotency"
    )
    wrong_constraint = SimpleNamespace(sqlstate="23505", constraint_name="some_other_key")
    foreign_key = SimpleNamespace(
        sqlstate="23503", constraint_name="uq_usage_idempotency"
    )

    assert is_postgres_unique_constraint(
        IntegrityError("insert", {}, expected), "uq_usage_idempotency"
    )
    assert not is_postgres_unique_constraint(
        IntegrityError("insert", {}, wrong_constraint),
        "uq_usage_idempotency",
    )
    assert not is_postgres_unique_constraint(
        IntegrityError("insert", {}, foreign_key), "uq_usage_idempotency"
    )
    assert postgres_sqlstate(IntegrityError("lock", {}, SimpleNamespace(sqlstate="55P03"))) == "55P03"


@pytest.mark.asyncio
async def test_llm_usage_recording_failure_is_strict_for_mcp(monkeypatch) -> None:
    class CreditService:
        def __init__(self, _db):
            pass

        async def record_usage(self, **_kwargs):
            raise RuntimeError("usage write failed")

    monkeypatch.setattr(
        "app.services.workflow_engine.UsageService", CreditService
    )

    with pytest.raises(RuntimeError, match="usage write failed"):
        await record_llm_usage(
            db=object(),
            organization_id=str(uuid.uuid4()),
            user_id=str(uuid.uuid4()),
            llm_config=SimpleNamespace(integration_name="modulexai", model_id="model"),
            credential_id=uuid.uuid4(),
            auth_type="modulex_key",
            input_tokens=1,
            output_tokens=1,
            mcp_request_identity=_request_identity(),
        )


@pytest.mark.asyncio
async def test_tool_usage_recording_failure_is_strict_for_mcp(monkeypatch) -> None:
    class CreditService:
        def __init__(self, _db):
            pass

        async def record_usage(self, **_kwargs):
            raise RuntimeError("usage write failed")

    db = SimpleNamespace(rollback=AsyncMock())
    executor = tool_executor.ToolExecutor(
        db=db,
        organization_id=str(uuid.uuid4()),
        user_id=str(uuid.uuid4()),
        mcp_request_identity=_request_identity(),
    )
    monkeypatch.setattr(tool_executor, "UsageService", CreditService)

    with pytest.raises(RuntimeError, match="usage write failed"):
        await executor._log_tool_usage(
            credential_id=str(uuid.uuid4()),
            integration_name="http",
            service_name="request",
            success=True,
            auth_type="api_key",
        )

    db.rollback.assert_awaited_once()
