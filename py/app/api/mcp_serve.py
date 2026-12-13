"""Stateless Streamable HTTP transport for logical inbound MCP servers."""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from collections.abc import Awaitable
from contextlib import suppress
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from mcp.shared.version import SUPPORTED_PROTOCOL_VERSIONS

from app.core.auth import client_ip
from app.core.config import settings
from app.services.mcp.auth import McpAuthenticationError, authenticate_mcp_request
from app.services.mcp.dispatcher import dispatch_mcp_request
from app.services.mcp.gateway import McpExecutionGateway
from app.services.mcp.limits import MAX_REQUEST_BYTES
from app.services.mcp.oauth import (
    build_protected_resource_metadata,
    oauth_challenge,
    oauth_enabled_server_exists,
)
from app.services.mcp.protocol import (
    JsonRpcProtocolError,
    build_error_response,
    parse_jsonrpc_request,
)
from app.services.mcp.readiness import require_mcp_schema_ready
from app.services.mcp.tool_catalog import McpToolCatalog

logger = logging.getLogger(__name__)
router = APIRouter(
    prefix="/mcp/serve",
    tags=["MCP protocol"],
    dependencies=[Depends(require_mcp_schema_ready)],
)
metadata_router = APIRouter(
    tags=["MCP authorization"],
    dependencies=[Depends(require_mcp_schema_ready)],
)
_IDEMPOTENCY_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


def _headers(correlation_id: uuid.UUID) -> dict[str, str]:
    return {
        "Cache-Control": "no-store",
        "X-Correlation-ID": str(correlation_id),
    }


def _correlation_id(request: Request) -> uuid.UUID:
    supplied = request.headers.get("x-correlation-id")
    if supplied:
        try:
            return uuid.UUID(supplied)
        except ValueError:
            pass
    return uuid.uuid4()


def _accepts_json(request: Request) -> bool:
    accepted = request.headers.get("accept", "")
    return any(
        media_type.split(";", 1)[0].strip().lower() == "application/json"
        for media_type in accepted.split(",")
    )


def _origin_is_allowed(request: Request) -> bool:
    origins = request.headers.getlist("origin")
    if not origins:
        return True
    if len(origins) != 1:
        return False
    return origins[0].rstrip("/") in {
        origin.rstrip("/") for origin in settings.MCP_ALLOWED_ORIGINS
    }


async def _await_operation_or_disconnect(
    request: Request,
    operation: Awaitable[Any],
    *,
    poll_seconds: float = 0.25,
) -> Any:
    """Cancel the in-flight operation when the HTTP peer disconnects."""
    task = asyncio.create_task(operation)
    try:
        while True:
            done, _pending = await asyncio.wait({task}, timeout=max(poll_seconds, 0))
            if task in done:
                return await task
            if await request.is_disconnected():
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
                raise asyncio.CancelledError
    finally:
        if not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


def _validate_body_headers(request: Request) -> None:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise ValueError("unsupported_media_type")
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            parsed_length = int(content_length)
            if parsed_length < 0:
                raise ValueError("invalid_content_length")
            if parsed_length > MAX_REQUEST_BYTES:
                raise OverflowError
        except ValueError as exc:
            raise ValueError("invalid_content_length") from exc


async def _read_bounded_json(request: Request) -> bytes:
    _validate_body_headers(request)
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_REQUEST_BYTES:
            raise OverflowError
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/{server_id}")
async def serve_mcp(server_id: uuid.UUID, request: Request):
    correlation_id = _correlation_id(request)
    source_ip = client_ip(request)
    try:
        _validate_body_headers(request)
    except OverflowError:
        return JSONResponse(
            {"error": "request_too_large"},
            status_code=413,
            headers=_headers(correlation_id),
        )
    except ValueError as exc:
        status_code = 415 if str(exc) == "unsupported_media_type" else 400
        return JSONResponse(
            {"error": str(exc)}, status_code=status_code, headers=_headers(correlation_id)
        )

    if not _origin_is_allowed(request):
        return JSONResponse(
            {"error": "origin_forbidden"},
            status_code=403,
            headers=_headers(correlation_id),
        )

    try:
        principal = await authenticate_mcp_request(
            server_id=server_id,
            headers=request.headers,
            query=request.query_params,
            client_ip_address=source_ip,
        )
    except McpAuthenticationError as exc:
        status_code = 429 if exc.rate_limited else 401
        logger.warning(
            "Inbound MCP authentication rejected",
            extra={
                "mcp_server_id": str(server_id),
                "correlation_id": str(correlation_id),
                "client_ip": source_ip,
                "rejection_type": "rate_limited" if exc.rate_limited else "unauthorized",
            },
        )
        response_headers = _headers(correlation_id)
        if status_code == 401:
            response_headers["WWW-Authenticate"] = (
                oauth_challenge(server_id)
                if await oauth_enabled_server_exists(server_id)
                else "Bearer"
            )
        if status_code == 429:
            response_headers["Retry-After"] = "60"
        return JSONResponse(
            {"error": "rate_limited" if exc.rate_limited else "unauthorized"},
            status_code=status_code,
            headers=response_headers,
        )

    if not _accepts_json(request):
        return JSONResponse(
            {"error": "not_acceptable"},
            status_code=406,
            headers=_headers(correlation_id),
        )

    try:
        raw_body = await _read_bounded_json(request)
    except OverflowError:
        return JSONResponse(
            {"error": "request_too_large"},
            status_code=413,
            headers=_headers(correlation_id),
        )

    try:
        parsed = parse_jsonrpc_request(raw_body)
    except JsonRpcProtocolError as exc:
        return JSONResponse(build_error_response(exc), headers=_headers(correlation_id))

    requested_protocol_version = request.headers.get("mcp-protocol-version")
    if (
        parsed.method != "initialize"
        and requested_protocol_version is not None
        and requested_protocol_version not in SUPPORTED_PROTOCOL_VERSIONS
    ):
        error = JsonRpcProtocolError(
            -32600,
            "Unsupported MCP protocol version",
            parsed.request_id,
        )
        return JSONResponse(
            build_error_response(error),
            status_code=400,
            headers=_headers(correlation_id),
        )

    idempotency_values = request.headers.getlist("idempotency-key")
    if len(idempotency_values) > 1:
        return JSONResponse(
            {"error": "invalid_idempotency_key"},
            status_code=400,
            headers=_headers(correlation_id),
        )
    idempotency_key = idempotency_values[0] if idempotency_values else None
    if idempotency_key and not _IDEMPOTENCY_PATTERN.fullmatch(idempotency_key):
        return JSONResponse(
            {"error": "invalid_idempotency_key"},
            status_code=400,
            headers=_headers(correlation_id),
        )
    try:
        result = await _await_operation_or_disconnect(
            request,
            dispatch_mcp_request(
                parsed,
                principal=principal,
                catalog=McpToolCatalog(),
                gateway=McpExecutionGateway(),
                idempotency_key=idempotency_key,
                correlation_id=correlation_id,
            ),
        )
    except JsonRpcProtocolError as exc:
        return JSONResponse(build_error_response(exc), headers=_headers(correlation_id))
    except Exception:
        logger.exception(
            "Inbound MCP protocol dispatch failed",
            extra={
                "mcp_server_id": str(server_id),
                "mcp_method": parsed.method,
                "correlation_id": str(correlation_id),
            },
        )
        error = JsonRpcProtocolError(-32603, "Internal error", parsed.request_id)
        return JSONResponse(build_error_response(error), headers=_headers(correlation_id))
    if result is None:
        return Response(status_code=202, headers=_headers(correlation_id))
    return JSONResponse(result, headers=_headers(correlation_id))


@router.get("/{server_id}")
@router.delete("/{server_id}")
async def unsupported_stream_or_session_operation(server_id: uuid.UUID, request: Request):
    correlation_id = _correlation_id(request)
    headers = _headers(correlation_id)
    headers["Allow"] = "POST"
    return JSONResponse(
        {"error": "method_not_allowed"}, status_code=405, headers=headers
    )


@metadata_router.get(
    "/.well-known/oauth-protected-resource/mcp/serve/{server_id}"
)
async def get_mcp_protected_resource_metadata(server_id: uuid.UUID):
    if not await oauth_enabled_server_exists(server_id):
        return JSONResponse({"error": "not_found"}, status_code=404)
    return JSONResponse(
        build_protected_resource_metadata(server_id),
        headers={"Cache-Control": "no-store"},
    )
