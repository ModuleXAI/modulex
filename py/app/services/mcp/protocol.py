"""Bounded JSON-RPC 2.0 helpers for the supported MCP method subset."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from mcp.shared.version import LATEST_PROTOCOL_VERSION, SUPPORTED_PROTOCOL_VERSIONS

JSONRPC_PARSE_ERROR = -32700
JSONRPC_INVALID_REQUEST = -32600
JSONRPC_METHOD_NOT_FOUND = -32601
JSONRPC_INVALID_PARAMS = -32602
JSONRPC_INTERNAL_ERROR = -32603


@dataclass(frozen=True, slots=True)
class JsonRpcRequest:
    request_id: str | int | None
    method: str
    params: dict[str, Any] | None
    is_notification: bool


class JsonRpcProtocolError(ValueError):
    def __init__(self, code: int, message: str, request_id: str | int | None = None):
        super().__init__(message)
        self.code = code
        self.message = message[:256]
        self.request_id = request_id

    @classmethod
    def method_not_found(cls, request_id: str | int | None) -> JsonRpcProtocolError:
        return cls(JSONRPC_METHOD_NOT_FOUND, "Method not found", request_id)

    @classmethod
    def invalid_params(
        cls, request_id: str | int | None, message: str = "Invalid params"
    ) -> JsonRpcProtocolError:
        return cls(JSONRPC_INVALID_PARAMS, message, request_id)


def parse_jsonrpc_request(raw_body: bytes) -> JsonRpcRequest:
    try:
        payload = json.loads(raw_body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise JsonRpcProtocolError(JSONRPC_PARSE_ERROR, "Parse error") from exc

    valid_id: str | int | None = None
    if isinstance(payload, dict):
        candidate = payload.get("id")
        if isinstance(candidate, (str, int)) and not isinstance(candidate, bool):
            valid_id = candidate
    if not isinstance(payload, dict):
        raise JsonRpcProtocolError(JSONRPC_INVALID_REQUEST, "Invalid Request")
    if payload.get("jsonrpc") != "2.0":
        raise JsonRpcProtocolError(JSONRPC_INVALID_REQUEST, "Invalid Request", valid_id)
    if "id" in payload and payload["id"] is not None and valid_id is None:
        raise JsonRpcProtocolError(JSONRPC_INVALID_REQUEST, "Invalid Request")
    method = payload.get("method")
    if not isinstance(method, str) or not method:
        raise JsonRpcProtocolError(JSONRPC_INVALID_REQUEST, "Invalid Request", valid_id)
    params = payload.get("params")
    if params is not None and not isinstance(params, dict):
        raise JsonRpcProtocolError(JSONRPC_INVALID_REQUEST, "Invalid Request", valid_id)
    return JsonRpcRequest(
        request_id=valid_id,
        method=method,
        params=params,
        is_notification="id" not in payload,
    )


def build_error_response(error: JsonRpcProtocolError) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": error.request_id,
        "error": {"code": error.code, "message": error.message},
    }


def build_result_response(request_id: str | int, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def negotiate_protocol_version(requested_version: str) -> str:
    if requested_version in SUPPORTED_PROTOCOL_VERSIONS:
        return requested_version
    return LATEST_PROTOCOL_VERSION
