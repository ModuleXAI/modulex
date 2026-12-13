from __future__ import annotations

import asyncio
import uuid
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from starlette.datastructures import Headers, QueryParams

from app.api.mcp_serve import _await_operation_or_disconnect
from app.main import app
from app.services.mcp.auth import McpAuthenticatedPrincipal, McpAuthenticationError


def _principal(server_id: uuid.UUID) -> McpAuthenticatedPrincipal:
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


def test_post_returns_jsonrpc_with_originating_id_and_security_headers() -> None:
    server_id = uuid.uuid4()
    dispatch = AsyncMock(
        return_value={"jsonrpc": "2.0", "id": "client-1", "result": {}}
    )
    with (
        patch(
            "app.api.mcp_serve.authenticate_mcp_request",
            AsyncMock(return_value=_principal(server_id)),
        ),
        patch("app.api.mcp_serve.dispatch_mcp_request", dispatch),
    ):
        client = TestClient(app)
        response = client.post(
            f"/mcp/serve/{server_id}",
            headers={
                "X-API-Key": "mx_mcp_" + "A" * 43,
                "Accept": "application/json, text/event-stream",
            },
            json={"jsonrpc": "2.0", "id": "client-1", "method": "ping"},
        )
    assert response.status_code == 200
    assert response.json()["id"] == "client-1"
    assert response.headers["content-type"].startswith("application/json")
    assert response.headers["cache-control"] == "no-store"
    assert uuid.UUID(response.headers["x-correlation-id"])


def test_oversized_or_non_json_body_is_rejected_before_dispatch() -> None:
    server_id = uuid.uuid4()
    client = TestClient(app)
    too_large = client.post(
        f"/mcp/serve/{server_id}",
        headers={
            "X-API-Key": "mx_mcp_" + "A" * 43,
            "Content-Length": "1048577",
            "Content-Type": "application/json",
        },
        content=b"{}",
    )
    wrong_type = client.post(
        f"/mcp/serve/{server_id}",
        headers={"X-API-Key": "mx_mcp_" + "A" * 43},
        content=b"{}",
    )
    assert too_large.status_code == 413
    assert wrong_type.status_code == 415


def test_unapproved_browser_origin_is_rejected_before_authentication() -> None:
    server_id = uuid.uuid4()
    authentication = AsyncMock()
    with patch("app.api.mcp_serve.authenticate_mcp_request", authentication):
        response = TestClient(app).post(
            f"/mcp/serve/{server_id}",
            headers={
                "Content-Type": "application/json",
                "Origin": "https://attacker.example",
                "Accept": "application/json",
                "X-API-Key": "mx_mcp_" + "A" * 43,
            },
            content=b'{}',
        )
    assert response.status_code == 403
    authentication.assert_not_awaited()


def test_get_and_delete_are_method_not_allowed_and_never_mutate_configuration() -> None:
    server_id = uuid.uuid4()
    client = TestClient(app)
    get_response = client.get(f"/mcp/serve/{server_id}")
    delete_response = client.delete(f"/mcp/serve/{server_id}")
    assert get_response.status_code == 405
    assert delete_response.status_code == 405
    assert get_response.headers["allow"] == "POST"
    assert delete_response.headers["allow"] == "POST"
    assert get_response.headers["cache-control"] == "no-store"
    assert delete_response.headers["cache-control"] == "no-store"
    assert uuid.UUID(get_response.headers["x-correlation-id"])
    assert uuid.UUID(delete_response.headers["x-correlation-id"])


def test_invalid_credentials_are_rejected_before_json_parsing() -> None:
    server_id = uuid.uuid4()
    with patch(
        "app.api.mcp_serve.authenticate_mcp_request",
        AsyncMock(side_effect=McpAuthenticationError()),
    ):
        response = TestClient(app).post(
            f"/mcp/serve/{server_id}",
            headers={"Content-Type": "application/json", "X-API-Key": "invalid"},
            content=b'{"jsonrpc":',
        )
    assert response.status_code == 401
    assert response.json() == {"error": "unauthorized"}


@pytest.mark.asyncio
async def test_invalid_credentials_are_rejected_before_body_stream_is_consumed() -> None:
    from app.api.mcp_serve import serve_mcp

    events: list[str] = []
    server_id = uuid.uuid4()
    request = AsyncMock()
    request.headers = Headers(
        {"content-type": "application/json", "x-api-key": "invalid"}
    )
    request.query_params = QueryParams()
    request.client = None

    async def authenticate(**_kwargs):
        events.append("authenticate")
        raise McpAuthenticationError()

    async def read_body(_request):
        events.append("read_body")
        return b"{}"

    with (
        patch("app.api.mcp_serve.authenticate_mcp_request", authenticate),
        patch("app.api.mcp_serve._read_bounded_json", read_body),
    ):
        response = await serve_mcp(server_id, request)

    assert response.status_code == 401
    assert events == ["authenticate"]


def test_oauth_protected_resource_metadata_route_is_registered() -> None:
    assert any(
        route.path
        == "/.well-known/oauth-protected-resource/mcp/serve/{server_id}"
        and "GET" in route.methods
        for route in iter_route_contexts(app.routes)
    )


def test_post_requires_json_accept_and_rejects_an_unknown_protocol_version() -> None:
    server_id = uuid.uuid4()
    authentication = AsyncMock(return_value=_principal(server_id))
    with patch("app.api.mcp_serve.authenticate_mcp_request", authentication):
        client = TestClient(app)
        not_acceptable = client.post(
            f"/mcp/serve/{server_id}",
            headers={
                "X-API-Key": "mx_mcp_" + "A" * 43,
                "Accept": "text/plain",
            },
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
        )
        unsupported_version = client.post(
            f"/mcp/serve/{server_id}",
            headers={
                "X-API-Key": "mx_mcp_" + "A" * 43,
                "Accept": "application/json",
                "MCP-Protocol-Version": "2099-01-01",
            },
            json={"jsonrpc": "2.0", "id": "bad-version", "method": "ping"},
        )

    assert not_acceptable.status_code == 406
    assert not_acceptable.json() == {"error": "not_acceptable"}
    assert unsupported_version.status_code == 400
    assert unsupported_version.json() == {
        "jsonrpc": "2.0",
        "id": "bad-version",
        "error": {"code": -32600, "message": "Unsupported MCP protocol version"},
    }


def test_initialize_negotiates_from_params_without_requiring_version_header() -> None:
    server_id = uuid.uuid4()
    dispatch = AsyncMock(
        return_value={"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2025-06-18"}}
    )
    with (
        patch(
            "app.api.mcp_serve.authenticate_mcp_request",
            AsyncMock(return_value=_principal(server_id)),
        ),
        patch("app.api.mcp_serve.dispatch_mcp_request", dispatch),
    ):
        response = TestClient(app).post(
            f"/mcp/serve/{server_id}",
            headers={
                "X-API-Key": "mx_mcp_" + "A" * 43,
                "Accept": "application/json",
            },
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "1"},
                },
            },
        )

    assert response.status_code == 200
    dispatch.assert_awaited_once()


def test_duplicate_idempotency_headers_are_rejected() -> None:
    server_id = uuid.uuid4()
    dispatch = AsyncMock()
    with (
        patch(
            "app.api.mcp_serve.authenticate_mcp_request",
            AsyncMock(return_value=_principal(server_id)),
        ),
        patch("app.api.mcp_serve.dispatch_mcp_request", dispatch),
    ):
        response = TestClient(app).post(
            f"/mcp/serve/{server_id}",
            headers=[
                ("X-API-Key", "mx_mcp_" + "A" * 43),
                ("Accept", "application/json"),
                ("Content-Type", "application/json"),
                ("Idempotency-Key", "first"),
                ("Idempotency-Key", "second"),
            ],
            content=b'{"jsonrpc":"2.0","id":1,"method":"ping"}',
        )
    assert response.status_code == 400
    assert response.json() == {"error": "invalid_idempotency_key"}
    dispatch.assert_not_awaited()


def test_unexpected_dispatch_failure_is_logged_without_request_arguments() -> None:
    server_id = uuid.uuid4()
    with (
        patch(
            "app.api.mcp_serve.authenticate_mcp_request",
            AsyncMock(return_value=_principal(server_id)),
        ),
        patch(
            "app.api.mcp_serve.dispatch_mcp_request",
            AsyncMock(side_effect=RuntimeError("provider failed")),
        ),
        patch("app.api.mcp_serve.logger.exception") as log_exception,
    ):
        response = TestClient(app).post(
            f"/mcp/serve/{server_id}",
            headers={"X-API-Key": "mx_mcp_" + "A" * 43, "Accept": "application/json"},
            json={
                "jsonrpc": "2.0",
                "id": "failed",
                "method": "tools/call",
                "params": {
                    "name": "published_workflow",
                    "arguments": {"private_value": "must-not-be-logged"},
                },
            },
        )

    assert response.status_code == 200
    assert response.json()["error"]["code"] == -32603
    logged = str(log_exception.call_args)
    assert "must-not-be-logged" not in logged
    assert "provider failed" not in logged


@pytest.mark.asyncio
async def test_client_disconnect_cancels_in_flight_tool_dispatch() -> None:
    cancelled = asyncio.Event()

    async def operation():
        try:
            await asyncio.Future()
        finally:
            cancelled.set()

    request = AsyncMock()
    request.is_disconnected.return_value = True

    with pytest.raises(asyncio.CancelledError):
        await _await_operation_or_disconnect(request, operation(), poll_seconds=0)

    assert cancelled.is_set()
