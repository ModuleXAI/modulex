from __future__ import annotations

import uuid
from unittest.mock import AsyncMock

import pytest
from mcp.types import Tool

from app.services.mcp.auth import McpAuthenticatedPrincipal
from app.services.mcp.dispatcher import dispatch_mcp_request
from app.services.mcp.protocol import JsonRpcProtocolError, parse_jsonrpc_request


def _principal() -> McpAuthenticatedPrincipal:
    server_id = uuid.uuid4()
    return McpAuthenticatedPrincipal(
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


@pytest.mark.asyncio
async def test_initialize_advertises_only_tools_and_negotiates_version() -> None:
    request = parse_jsonrpc_request(
        b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":'
        b'{"protocolVersion":"2025-06-18","capabilities":{},'
        b'"clientInfo":{"name":"test","version":"1"}}}'
    )
    response = await dispatch_mcp_request(
        request,
        principal=_principal(),
        catalog=AsyncMock(),
        gateway=AsyncMock(),
        idempotency_key=None,
        correlation_id=uuid.uuid4(),
    )
    result = response["result"]
    assert result["protocolVersion"] == "2025-06-18"
    assert result["capabilities"] == {"tools": {"listChanged": False}}
    assert "resources" not in result["capabilities"]
    assert "prompts" not in result["capabilities"]


@pytest.mark.asyncio
async def test_tools_list_returns_catalog_page() -> None:
    catalog = AsyncMock()
    catalog.list_tools.return_value = (
        [Tool(name="files_list", description="List files", inputSchema={"type": "object"})],
        "next-page",
    )
    request = parse_jsonrpc_request(
        b'{"jsonrpc":"2.0","id":"a","method":"tools/list","params":{"cursor":"old"}}'
    )
    response = await dispatch_mcp_request(
        request,
        principal=_principal(),
        catalog=catalog,
        gateway=AsyncMock(),
        idempotency_key=None,
        correlation_id=uuid.uuid4(),
    )
    assert response["result"]["tools"][0]["name"] == "files_list"
    assert response["result"]["nextCursor"] == "next-page"
    catalog.list_tools.assert_awaited_once()


@pytest.mark.asyncio
async def test_initialized_notification_is_acknowledged_without_jsonrpc_body() -> None:
    request = parse_jsonrpc_request(
        b'{"jsonrpc":"2.0","method":"notifications/initialized"}'
    )
    response = await dispatch_mcp_request(
        request,
        principal=_principal(),
        catalog=AsyncMock(),
        gateway=AsyncMock(),
        idempotency_key=None,
        correlation_id=uuid.uuid4(),
    )
    assert response is None


@pytest.mark.asyncio
async def test_unknown_notification_is_ignored_without_a_jsonrpc_response() -> None:
    request = parse_jsonrpc_request(
        b'{"jsonrpc":"2.0","method":"notifications/unsupported","params":{}}'
    )
    response = await dispatch_mcp_request(
        request,
        principal=_principal(),
        catalog=AsyncMock(),
        gateway=AsyncMock(),
        idempotency_key=None,
        correlation_id=uuid.uuid4(),
    )
    assert response is None


@pytest.mark.asyncio
async def test_unadvertised_methods_are_rejected() -> None:
    request = parse_jsonrpc_request(
        b'{"jsonrpc":"2.0","id":9,"method":"resources/list","params":{}}'
    )
    with pytest.raises(JsonRpcProtocolError) as caught:
        await dispatch_mcp_request(
            request,
            principal=_principal(),
            catalog=AsyncMock(),
            gateway=AsyncMock(),
            idempotency_key=None,
            correlation_id=uuid.uuid4(),
        )
    assert caught.value.code == -32601
    assert caught.value.request_id == 9


@pytest.mark.asyncio
async def test_tools_call_requires_name_and_object_arguments() -> None:
    request = parse_jsonrpc_request(
        b'{"jsonrpc":"2.0","id":9,"method":"tools/call",'
        b'"params":{"name":"files_list","arguments":[]}}'
    )
    with pytest.raises(JsonRpcProtocolError) as caught:
        await dispatch_mcp_request(
            request,
            principal=_principal(),
            catalog=AsyncMock(),
            gateway=AsyncMock(),
            idempotency_key=None,
            correlation_id=uuid.uuid4(),
        )
    assert caught.value.code == -32602


@pytest.mark.asyncio
async def test_tools_call_defaults_omitted_arguments_to_an_empty_object() -> None:
    gateway = AsyncMock()
    gateway.call_tool.return_value = {"content": [], "isError": False}
    request = parse_jsonrpc_request(
        b'{"jsonrpc":"2.0","id":10,"method":"tools/call",'
        b'"params":{"name":"files_list"}}'
    )
    response = await dispatch_mcp_request(
        request,
        principal=_principal(),
        catalog=AsyncMock(),
        gateway=gateway,
        idempotency_key=None,
        correlation_id=uuid.uuid4(),
    )
    assert response["result"]["isError"] is False
    assert gateway.call_tool.await_args.kwargs["arguments"] == {}
