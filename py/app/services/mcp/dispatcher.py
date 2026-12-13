"""MCP request dispatch for the explicitly supported method subset."""

from __future__ import annotations

import uuid

from mcp.types import (
    CallToolRequest,
    Implementation,
    InitializeRequest,
    InitializeResult,
    ListToolsRequest,
    ListToolsResult,
    ServerCapabilities,
    ToolsCapability,
)
from pydantic import ValidationError

from .auth import McpAuthenticatedPrincipal
from .protocol import (
    JsonRpcProtocolError,
    JsonRpcRequest,
    build_result_response,
    negotiate_protocol_version,
)


async def dispatch_mcp_request(
    request: JsonRpcRequest,
    *,
    principal: McpAuthenticatedPrincipal,
    catalog,
    gateway,
    idempotency_key: str | None,
    correlation_id: uuid.UUID,
) -> dict | None:
    if request.is_notification:
        # JSON-RPC notifications never receive a response, including for methods
        # this tools-only server does not implement.
        return None
    if request.request_id is None:
        raise JsonRpcProtocolError(-32600, "Invalid Request")

    if request.method == "initialize":
        try:
            parsed = InitializeRequest.model_validate(
                {"method": request.method, "params": request.params or {}}
            )
        except ValidationError as exc:
            raise JsonRpcProtocolError.invalid_params(request.request_id) from exc
        result = InitializeResult(
            protocolVersion=negotiate_protocol_version(parsed.params.protocolVersion),
            capabilities=ServerCapabilities(tools=ToolsCapability(listChanged=False)),
            serverInfo=Implementation(name="ModuleX", version="1.0"),
        )
        return build_result_response(
            request.request_id, result.model_dump(by_alias=True, exclude_none=True)
        )

    if request.method == "ping":
        if request.params not in (None, {}):
            raise JsonRpcProtocolError.invalid_params(request.request_id)
        return build_result_response(request.request_id, {})

    if request.method == "tools/list":
        try:
            parsed = ListToolsRequest.model_validate(
                {"method": request.method, "params": request.params}
            )
        except ValidationError as exc:
            raise JsonRpcProtocolError.invalid_params(request.request_id) from exc
        cursor = parsed.params.cursor if parsed.params else None
        try:
            tools, next_cursor = await catalog.list_tools(principal, cursor=cursor)
        except ValueError as exc:
            raise JsonRpcProtocolError.invalid_params(request.request_id, str(exc)) from exc
        result = ListToolsResult(tools=tools, nextCursor=next_cursor)
        return build_result_response(
            request.request_id, result.model_dump(by_alias=True, exclude_none=True)
        )

    if request.method == "tools/call":
        try:
            parsed = CallToolRequest.model_validate(
                {"method": request.method, "params": request.params or {}}
            )
        except ValidationError as exc:
            raise JsonRpcProtocolError.invalid_params(request.request_id) from exc
        arguments = parsed.params.arguments
        if arguments is None:
            arguments = {}
        elif not isinstance(arguments, dict):
            raise JsonRpcProtocolError.invalid_params(request.request_id)
        result = await gateway.call_tool(
            principal=principal,
            name=parsed.params.name,
            arguments=arguments,
            idempotency_key=idempotency_key,
            correlation_id=correlation_id,
        )
        return build_result_response(request.request_id, result)

    raise JsonRpcProtocolError.method_not_found(request.request_id)
