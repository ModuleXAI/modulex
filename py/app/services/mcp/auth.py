"""Authentication adapter for private, server-scoped MCP credentials."""

from __future__ import annotations

import ipaddress
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from starlette.datastructures import Headers, QueryParams

from app.core.api_key_utils import (
    hash_mcp_server_key,
    is_valid_mcp_server_key_format,
    verify_mcp_server_key,
)
from app.core.database import AsyncSessionLocal
from app.core.redis_client import redis_client
from app.models.mcp_publishing import McpServer, McpServerApiKey
from app.services.mcp.limits import (
    MCP_AUTH_ATTEMPT_RATE_LIMIT_PER_MINUTE,
    MCP_KEY_USAGE_WRITE_INTERVAL_SECONDS,
)
from app.services.rate_limit_service import RateLimitService

logger = logging.getLogger(__name__)


class McpAuthenticationError(ValueError):
    def __init__(self, message: str = "Invalid MCP credential", *, rate_limited: bool = False):
        super().__init__(message)
        self.rate_limited = rate_limited


@dataclass(frozen=True, slots=True)
class McpAuthenticatedPrincipal:
    server_id: uuid.UUID
    organization_id: uuid.UUID
    service_principal_id: uuid.UUID
    authentication_method: str
    credential_id: uuid.UUID
    actor_type: str
    actor_user_id: uuid.UUID | None
    auth_epoch: int
    rate_limit_per_minute: int

    def __post_init__(self) -> None:
        if self.service_principal_id != self.server_id:
            raise ValueError("MCP service principal must equal the logical server")
        if self.authentication_method == "server_key":
            if self.actor_type != "service_principal" or self.actor_user_id is not None:
                raise ValueError("Server keys require a non-human service principal")
        elif self.authentication_method == "oauth":
            if self.actor_type != "delegated_user" or self.actor_user_id is None:
                raise ValueError("OAuth requires a delegated user")
        else:
            raise ValueError("Unsupported MCP authentication method")


_QUERY_CREDENTIAL_NAMES = {
    "api_key",
    "key",
    "token",
    "access_token",
    "refresh_token",
}


def normalize_mcp_client_ip(value: str | None) -> str:
    """Return a bounded canonical address safe for rate-limit keys and audit metadata."""
    if not value:
        return "unknown"
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return "unknown"


def should_record_key_usage(last_used_at: datetime | None, now: datetime) -> bool:
    """Throttle non-security-critical usage metadata writes on the authentication path."""
    if last_used_at is None:
        return True
    prior = last_used_at
    if prior.tzinfo is None:
        prior = prior.replace(tzinfo=UTC)
    return now - prior >= timedelta(seconds=MCP_KEY_USAGE_WRITE_INTERVAL_SECONDS)


def extract_mcp_credential(headers: Headers, query: QueryParams) -> tuple[str, str]:
    """Select one supported credential without accepting tenant context from the client."""
    if any(name.lower() in _QUERY_CREDENTIAL_NAMES for name in query.keys()):
        raise McpAuthenticationError("Credentials in the query string are forbidden")
    if headers.get("x-organization-id") is not None:
        raise McpAuthenticationError("Client organization context is forbidden")

    api_key_values = headers.getlist("x-api-key")
    authorization_values = headers.getlist("authorization")
    if len(api_key_values) > 1 or len(authorization_values) > 1:
        raise McpAuthenticationError("Multiple MCP credentials are forbidden")

    candidates: list[str] = []
    api_key = api_key_values[0] if api_key_values else None
    if api_key:
        candidates.append(api_key.strip())
    authorization = authorization_values[0] if authorization_values else None
    if authorization:
        scheme, separator, value = authorization.partition(" ")
        if scheme.lower() != "bearer" or not separator or not value.strip():
            raise McpAuthenticationError("Invalid Authorization credential")
        candidates.append(value.strip())
    if len(candidates) > 1:
        raise McpAuthenticationError("Multiple MCP credentials are forbidden")
    if not candidates:
        raise McpAuthenticationError("MCP credential is required")

    credential = candidates[0]
    if is_valid_mcp_server_key_format(credential):
        return "server_key", credential
    # Non-key bearer values are untrusted OAuth access-token candidates. The
    # OAuth adapter must validate issuer, signature, audience/resource, time,
    # scopes, grant lifecycle, and membership before producing a principal.
    if authorization:
        return "oauth", credential
    raise McpAuthenticationError("Unsupported MCP credential")


async def authenticate_mcp_request(
    *,
    server_id: uuid.UUID,
    headers: Headers,
    query: QueryParams,
    client_ip_address: str | None = None,
) -> McpAuthenticatedPrincipal:
    """Resolve the URL server first, then validate a credential bound to that exact server."""
    canonical_ip = normalize_mcp_client_ip(client_ip_address)
    limiter = RateLimitService(redis_client)
    allowed, _rate = await limiter.check_and_consume_class(
        "mcp_auth",
        [
            (
                f"ratelimit:mcp_auth:ip:{canonical_ip}",
                MCP_AUTH_ATTEMPT_RATE_LIMIT_PER_MINUTE,
            )
        ],
    )
    if not allowed:
        raise McpAuthenticationError("MCP authentication rate limit exceeded", rate_limited=True)

    authentication_method, credential = extract_mcp_credential(headers, query)
    if authentication_method == "oauth":
        raise McpAuthenticationError("OAuth MCP authentication is not enabled")

    now = datetime.now(UTC)
    async with AsyncSessionLocal() as db:
        server = (
            await db.execute(select(McpServer).where(McpServer.id == server_id))
        ).scalar_one_or_none()
        if server is None or not server.is_active or server.access_mode != "private":
            raise McpAuthenticationError()

        key_hash = hash_mcp_server_key(credential)
        key = (
            await db.execute(
                select(McpServerApiKey).where(
                    McpServerApiKey.key_hash == key_hash,
                    McpServerApiKey.server_id == server.id,
                    McpServerApiKey.organization_id == server.organization_id,
                )
            )
        ).scalar_one_or_none()
        if key is None or not key.is_valid_at(now) or not verify_mcp_server_key(
            credential, key.key_hash
        ):
            raise McpAuthenticationError()

        allowed, rate = await limiter.check_and_consume_class(
            "mcp",
            [
                (f"ratelimit:mcp:key:{key.id}", key.rate_limit_per_minute),
                (f"ratelimit:mcp:server:{server.id}", key.rate_limit_per_minute * 10),
            ],
        )
        if not allowed:
            raise McpAuthenticationError("MCP request rate limit exceeded", rate_limited=True)

        if should_record_key_usage(key.last_used_at, now):
            key.last_used_at = now
            if canonical_ip != "unknown":
                key.last_used_ip = canonical_ip
            await db.commit()
        return McpAuthenticatedPrincipal(
            server_id=server.id,
            organization_id=server.organization_id,
            service_principal_id=server.id,
            authentication_method="server_key",
            credential_id=key.id,
            actor_type="service_principal",
            actor_user_id=None,
            auth_epoch=server.auth_epoch,
            rate_limit_per_minute=key.rate_limit_per_minute,
        )
