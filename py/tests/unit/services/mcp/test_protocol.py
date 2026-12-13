from __future__ import annotations

import json

import pytest

from app.services.mcp.protocol import (
    JSONRPC_INVALID_REQUEST,
    JSONRPC_METHOD_NOT_FOUND,
    JSONRPC_PARSE_ERROR,
    JsonRpcProtocolError,
    build_error_response,
    negotiate_protocol_version,
    parse_jsonrpc_request,
)


def test_parse_error_has_null_id_and_bounded_message() -> None:
    with pytest.raises(JsonRpcProtocolError) as caught:
        parse_jsonrpc_request(b'{"jsonrpc":')
    assert caught.value.code == JSONRPC_PARSE_ERROR
    assert caught.value.request_id is None
    response = build_error_response(caught.value)
    assert response == {
        "jsonrpc": "2.0",
        "id": None,
        "error": {"code": -32700, "message": "Parse error"},
    }


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"jsonrpc": "1.0", "id": 7, "method": "ping"},
        {"jsonrpc": "2.0", "id": {}, "method": "ping"},
        {"jsonrpc": "2.0", "id": 7, "method": 123},
        [{"jsonrpc": "2.0", "id": 7, "method": "ping"}],
    ],
)
def test_invalid_envelopes_return_invalid_request_with_valid_originating_id(payload) -> None:
    with pytest.raises(JsonRpcProtocolError) as caught:
        parse_jsonrpc_request(json.dumps(payload).encode())
    assert caught.value.code == JSONRPC_INVALID_REQUEST
    assert caught.value.request_id == (7 if isinstance(payload, dict) and payload.get("id") == 7 else None)


def test_unknown_method_preserves_request_id() -> None:
    request = parse_jsonrpc_request(
        b'{"jsonrpc":"2.0","id":"client-7","method":"resources/list","params":{}}'
    )
    error = JsonRpcProtocolError.method_not_found(request.request_id)
    assert error.code == JSONRPC_METHOD_NOT_FOUND
    assert build_error_response(error)["id"] == "client-7"


def test_version_negotiation_uses_supported_request_or_latest_fallback() -> None:
    assert negotiate_protocol_version("2025-06-18") == "2025-06-18"
    assert negotiate_protocol_version("1900-01-01") == "2025-11-25"
