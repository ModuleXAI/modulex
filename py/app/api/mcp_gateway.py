"""Universal MCP gateway: one stable OAuth-only endpoint for every organization.

POST /mcp on the connect.<domain> host. Identity comes from a Clerk-issued
access token (audience-bound to this gateway); the active organization comes
from ModuleX Postgres (grant + LIVE membership on every request). The actual
tool surface is served by the SAME per-server catalog/execution machinery as
Mode B — through a hidden, lazily-provisioned per-organization gateway server.

States per request:
- active               → org workflow tools + the selection tools
- selection_required   → ONLY the selection tools (multi-org, nothing chosen)
- no_organizations     → ONLY list_my_organizations (empty)

Transport contract mirrors /mcp/serve: stateless Streamable HTTP, POST-only,
one JSON-RPC message per request.
"""

from __future__ import annotations

import json
import logging
import uuid

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from mcp.shared.version import SUPPORTED_PROTOCOL_VERSIONS
from mcp.types import Tool, ToolAnnotations

from app.api.mcp_serve import (
    _IDEMPOTENCY_PATTERN,
    _accepts_json,
    _await_operation_or_disconnect,
    _correlation_id,
    _headers,
    _origin_is_allowed,
    _read_bounded_json,
    _validate_body_headers,
)
from app.core.auth import client_ip
from app.core.database import AsyncSessionLocal
from app.core.redis_client import redis_client
from app.services.mcp.auth import normalize_mcp_client_ip
from app.services.mcp.dispatcher import dispatch_mcp_request
from app.services.mcp.gateway import McpExecutionGateway, bounded_call_result, _error_result
from app.services.mcp.gateway_identity import (
    GatewayResolution,
    McpGatewayIdentityError,
    McpGatewayIdentityService,
)
from app.services.mcp.gateway_provisioning import (
    build_gateway_principal,
    ensure_gateway_grant,
    ensure_gateway_server,
)
from app.services.mcp.limits import (
    MCP_AUTH_ATTEMPT_RATE_LIMIT_PER_MINUTE,
    MCP_GATEWAY_USER_RATE_LIMIT_PER_MINUTE,
)
from app.services.mcp.oauth import (
    build_gateway_protected_resource_metadata,
    canonical_gateway_resource,
    gateway_configured,
    gateway_oauth_challenge,
)
from app.services.mcp.oauth_token import (
    McpOAuthClaims,
    McpOAuthTokenError,
    validate_mcp_oauth_token,
)
from app.services.mcp.protocol import (
    JsonRpcProtocolError,
    build_error_response,
    parse_jsonrpc_request,
)
from app.services.mcp.readiness import require_mcp_schema_ready
from app.services.mcp.tool_catalog import McpToolCatalog
from app.services.rate_limit_service import RateLimitService

logger = logging.getLogger(__name__)

router = APIRouter(
    tags=["MCP gateway"],
    dependencies=[Depends(require_mcp_schema_ready)],
)
metadata_router = APIRouter(tags=["MCP authorization"])

REQUIRED_TOKEN_SCOPES = frozenset({"openid"})

_SELECTION_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)

LIST_ORGANIZATIONS_TOOL = Tool(
    name="list_my_organizations",
    description=(
        "List the organizations this connection's user belongs to, and which "
        "one is currently active on this MCP connection."
    ),
    inputSchema={"type": "object", "properties": {}, "additionalProperties": False},
    annotations=ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
    ),
)

CHOOSE_ORGANIZATION_TOOL = Tool(
    name="choose_organization",
    description=(
        "Select which organization this MCP connection operates as. Only "
        "organizations the user is currently a member of can be chosen; the "
        "available workflow tools change to the chosen organization's set. "
        "Call again anytime to switch."
    ),
    inputSchema={
        "type": "object",
        "properties": {"organization_id": {"type": "string", "format": "uuid"}},
        "required": ["organization_id"],
        "additionalProperties": False,
    },
    annotations=_SELECTION_ANNOTATIONS,
)

_SELECTION_TOOL_NAMES = {LIST_ORGANIZATIONS_TOOL.name, CHOOSE_ORGANIZATION_TOOL.name}


def _selection_tools(resolution: GatewayResolution) -> list[Tool]:
    if resolution.state == "no_organizations":
        return [LIST_ORGANIZATIONS_TOOL.model_copy(deep=True)]
    return [
        LIST_ORGANIZATIONS_TOOL.model_copy(deep=True),
        CHOOSE_ORGANIZATION_TOOL.model_copy(deep=True),
    ]


def _resolution_payload(resolution: GatewayResolution) -> dict:
    active = (
        str(resolution.identity.organization_id)
        if resolution.identity is not None
        else None
    )
    return {
        "state": resolution.state,
        "active_organization_id": active,
        "organizations": [
            {
                "organization_id": str(option.organization_id),
                "name": option.name,
                "role": option.role,
                "active": str(option.organization_id) == active,
            }
            for option in resolution.options
        ],
    }


class _GatewayCatalog:
    """Selection tools first; the org's published tools when active."""

    def __init__(self, resolution: GatewayResolution, principal):
        self._resolution = resolution
        self._principal = principal
        self._delegate = McpToolCatalog()

    async def list_tools(self, _principal, *, cursor: str | None, page_size: int = 50):
        if self._principal is None:
            if cursor is not None:
                raise ValueError("Invalid tool cursor")
            return _selection_tools(self._resolution), None
        tools, next_cursor = await self._delegate.list_tools(
            self._principal, cursor=cursor, page_size=page_size
        )
        if cursor is None:
            tools = _selection_tools(self._resolution) + tools
        return tools, next_cursor


class _GatewayExecution:
    """Intercept selection tools; delegate everything else to the real gateway."""

    def __init__(self, resolution: GatewayResolution, principal, claims: McpOAuthClaims):
        self._resolution = resolution
        self._principal = principal
        self._claims = claims
        self._delegate = McpExecutionGateway()

    async def call_tool(
        self,
        *,
        principal,
        name: str,
        arguments: dict,
        idempotency_key: str | None,
        correlation_id: uuid.UUID,
    ) -> dict:
        if name == LIST_ORGANIZATIONS_TOOL.name:
            return bounded_call_result(_resolution_payload(self._resolution))
        if name == CHOOSE_ORGANIZATION_TOOL.name:
            return await self._choose_organization(arguments)
        if self._principal is None:
            return _error_result("organization_not_selected", retryable=False)
        return await self._delegate.call_tool(
            principal=self._principal,
            name=name,
            arguments=arguments,
            idempotency_key=idempotency_key,
            correlation_id=correlation_id,
        )

    async def _choose_organization(self, arguments: dict) -> dict:
        raw = arguments.get("organization_id")
        try:
            organization_id = uuid.UUID(str(raw))
        except (ValueError, TypeError):
            return _error_result("invalid_arguments", retryable=False)
        async with AsyncSessionLocal() as db:
            try:
                resolution = await McpGatewayIdentityService(db).choose_organization(
                    self._claims, organization_id
                )
                await db.commit()
            except McpGatewayIdentityError as exc:
                await db.rollback()
                return _error_result(exc.reason, retryable=False)
        payload = _resolution_payload(resolution)
        payload["note"] = (
            "Active organization updated. The available workflow tools have "
            "changed — refresh the tool list."
        )
        return bounded_call_result(payload)


def _unauthorized(correlation_id: uuid.UUID, *, error: str | None = None) -> JSONResponse:
    headers = _headers(correlation_id)
    headers["WWW-Authenticate"] = gateway_oauth_challenge(error=error)
    return JSONResponse({"error": "unauthorized"}, status_code=401, headers=headers)


@metadata_router.get("/.well-known/oauth-protected-resource/mcp")
async def get_gateway_protected_resource_metadata():
    if not gateway_configured():
        return JSONResponse({"error": "not_found"}, status_code=404)
    return JSONResponse(
        build_gateway_protected_resource_metadata(),
        headers={"Cache-Control": "public, max-age=300"},
    )


@router.post("/mcp")
async def serve_gateway(request: Request):
    correlation_id = _correlation_id(request)
    if not gateway_configured():
        return JSONResponse(
            {"error": "not_found"}, status_code=404, headers=_headers(correlation_id)
        )

    try:
        _validate_body_headers(request)
    except OverflowError:
        return JSONResponse(
            {"error": "request_too_large"}, status_code=413, headers=_headers(correlation_id)
        )
    except ValueError as exc:
        status_code = 415 if str(exc) == "unsupported_media_type" else 400
        return JSONResponse(
            {"error": str(exc)}, status_code=status_code, headers=_headers(correlation_id)
        )

    if not _origin_is_allowed(request):
        return JSONResponse(
            {"error": "origin_forbidden"}, status_code=403, headers=_headers(correlation_id)
        )

    canonical_ip = normalize_mcp_client_ip(client_ip(request))
    limiter = RateLimitService(redis_client)
    allowed, _rate = await limiter.check_and_consume_class(
        "mcp_auth",
        [
            (
                f"ratelimit:mcp_gateway_auth:ip:{canonical_ip}",
                MCP_AUTH_ATTEMPT_RATE_LIMIT_PER_MINUTE,
            )
        ],
    )
    if not allowed:
        headers = _headers(correlation_id)
        headers["Retry-After"] = "60"
        return JSONResponse({"error": "rate_limited"}, status_code=429, headers=headers)

    # The gateway accepts EXACTLY one credential shape: an OAuth bearer token.
    # Server keys (mx_mcp_) belong to per-server Mode B and are rejected here.
    if request.headers.get("x-api-key") is not None:
        return _unauthorized(correlation_id)
    authorization_values = request.headers.getlist("authorization")
    if len(authorization_values) != 1:
        return _unauthorized(correlation_id)
    scheme, separator, token = authorization_values[0].partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not separator or not token or token.startswith("mx_"):
        return _unauthorized(correlation_id)

    try:
        claims = await validate_mcp_oauth_token(
            token,
            expected_audience=canonical_gateway_resource(),
            required_scopes=REQUIRED_TOKEN_SCOPES,
        )
    except McpOAuthTokenError as exc:
        logger.info(
            "Gateway token rejected",
            extra={"reason": exc.reason, "correlation_id": str(correlation_id)},
        )
        return _unauthorized(correlation_id, error="invalid_token")

    allowed, _rate = await limiter.check_and_consume_class(
        "mcp",
        [
            (
                f"ratelimit:mcp_gateway:user:{claims.subject}",
                MCP_GATEWAY_USER_RATE_LIMIT_PER_MINUTE,
            )
        ],
    )
    if not allowed:
        headers = _headers(correlation_id)
        headers["Retry-After"] = "60"
        return JSONResponse({"error": "rate_limited"}, status_code=429, headers=headers)

    principal = None
    async with AsyncSessionLocal() as db:
        try:
            resolution = await McpGatewayIdentityService(db).resolve(claims)
            if resolution.state == "active":
                server = await ensure_gateway_server(
                    db,
                    organization_id=resolution.identity.organization_id,
                    user_id=resolution.identity.user_id,
                )
                grant = await ensure_gateway_grant(
                    db,
                    server=server,
                    user_id=resolution.identity.user_id,
                    oauth_client_id=claims.client_id,
                )
                principal = build_gateway_principal(
                    server=server, grant=grant, user_id=resolution.identity.user_id
                )
            await db.commit()
        except McpGatewayIdentityError as exc:
            await db.rollback()
            logger.info(
                "Gateway identity rejected",
                extra={"reason": exc.reason, "correlation_id": str(correlation_id)},
            )
            return JSONResponse(
                {"error": exc.reason}, status_code=403, headers=_headers(correlation_id)
            )
        except Exception:
            await db.rollback()
            logger.exception(
                "Gateway identity resolution failed",
                extra={"correlation_id": str(correlation_id)},
            )
            return JSONResponse(
                {"error": "internal_error"}, status_code=500, headers=_headers(correlation_id)
            )

    if not _accepts_json(request):
        return JSONResponse(
            {"error": "not_acceptable"}, status_code=406, headers=_headers(correlation_id)
        )

    try:
        raw_body = await _read_bounded_json(request)
    except OverflowError:
        return JSONResponse(
            {"error": "request_too_large"}, status_code=413, headers=_headers(correlation_id)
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
            -32600, "Unsupported MCP protocol version", parsed.request_id
        )
        return JSONResponse(
            build_error_response(error), status_code=400, headers=_headers(correlation_id)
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

    catalog = _GatewayCatalog(resolution, principal)
    execution = _GatewayExecution(resolution, principal, claims)
    try:
        result = await _await_operation_or_disconnect(
            request,
            dispatch_mcp_request(
                parsed,
                principal=principal,
                catalog=catalog,
                gateway=execution,
                idempotency_key=idempotency_key,
                correlation_id=correlation_id,
            ),
        )
    except JsonRpcProtocolError as exc:
        return JSONResponse(build_error_response(exc), headers=_headers(correlation_id))
    except Exception:
        logger.exception(
            "Gateway protocol dispatch failed",
            extra={
                "mcp_method": parsed.method,
                "correlation_id": str(correlation_id),
            },
        )
        error = JsonRpcProtocolError(-32603, "Internal error", parsed.request_id)
        return JSONResponse(build_error_response(error), headers=_headers(correlation_id))
    if result is None:
        return Response(status_code=202, headers=_headers(correlation_id))
    return JSONResponse(result, headers=_headers(correlation_id))


@router.get("/mcp")
@router.delete("/mcp")
async def unsupported_gateway_operation(request: Request):
    correlation_id = _correlation_id(request)
    return JSONResponse(
        {"error": "method_not_allowed"},
        status_code=405,
        headers={**_headers(correlation_id), "Allow": "POST"},
    )
