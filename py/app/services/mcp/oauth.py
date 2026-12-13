"""OAuth protected-resource discovery for the MCP authorization adapter."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.models.mcp_publishing import McpServer

MCP_OAUTH_SCOPE = "modulex:mcp:access"
_OAUTH_TOKEN_ADAPTER_AVAILABLE = False


def oauth_adapter_configured() -> bool:
    # Discovery and control-plane enablement must remain dark until a reviewed
    # issuer-specific validator can resolve signed tokens to durable grants.
    return bool(
        _OAUTH_TOKEN_ADAPTER_AVAILABLE
        and settings.MCP_OAUTH_ENABLED
        and settings.MCP_OAUTH_ISSUER.startswith("https://")
    )


def canonical_mcp_resource(server_id: uuid.UUID) -> str:
    return f"{settings.BASE_URL.rstrip('/')}/mcp/serve/{server_id}"


def protected_resource_metadata_url(server_id: uuid.UUID) -> str:
    return (
        f"{settings.BASE_URL.rstrip('/')}/.well-known/"
        f"oauth-protected-resource/mcp/serve/{server_id}"
    )


def build_protected_resource_metadata(server_id: uuid.UUID) -> dict:
    return {
        "resource": canonical_mcp_resource(server_id),
        "authorization_servers": [settings.MCP_OAUTH_ISSUER.rstrip("/")],
        "scopes_supported": [MCP_OAUTH_SCOPE],
        "bearer_methods_supported": ["header"],
    }


async def oauth_enabled_server_exists(server_id: uuid.UUID) -> bool:
    if not oauth_adapter_configured():
        return False
    async with AsyncSessionLocal() as db:
        value = (
            await db.execute(
                select(McpServer.id).where(
                    McpServer.id == server_id,
                    McpServer.access_mode == "private",
                    McpServer.oauth_enabled.is_(True),
                    McpServer.revoked_at.is_(None),
                    McpServer.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
    return value is not None


def oauth_challenge(server_id: uuid.UUID, *, error: str | None = None) -> str:
    values = [
        f'resource_metadata="{protected_resource_metadata_url(server_id)}"',
        f'scope="{MCP_OAUTH_SCOPE}"',
    ]
    if error:
        values.append(f'error="{error}"')
    return "Bearer " + ", ".join(values)


# --- Universal gateway (connect.<domain>) discovery ---------------------------
#
# The gateway is a separate OAuth resource from the per-server surface above:
# tokens are audience-bound to ONE stable canonical URL, and the advertised
# scopes are the ones the authorization server actually grants (Clerk's
# scopes_supported has no custom scopes — authorization strength comes from
# issuer + audience + the per-request organization-membership check, not from
# a scope label).

MCP_GATEWAY_OAUTH_SCOPES = ("openid", "profile", "email")


def gateway_configured() -> bool:
    return bool(
        settings.MCP_OAUTH_ENABLED
        and settings.MCP_OAUTH_ISSUER.startswith("https://")
        and settings.MCP_GATEWAY_BASE_URL.startswith("https://")
    )


def canonical_gateway_resource() -> str:
    return f"{settings.MCP_GATEWAY_BASE_URL.rstrip('/')}/mcp"


def gateway_protected_resource_metadata_url() -> str:
    return (
        f"{settings.MCP_GATEWAY_BASE_URL.rstrip('/')}/.well-known/"
        "oauth-protected-resource/mcp"
    )


def build_gateway_protected_resource_metadata() -> dict:
    return {
        "resource": canonical_gateway_resource(),
        "authorization_servers": [settings.MCP_OAUTH_ISSUER.rstrip("/")],
        "scopes_supported": list(MCP_GATEWAY_OAUTH_SCOPES),
        "bearer_methods_supported": ["header"],
    }


def gateway_oauth_challenge(*, error: str | None = None) -> str:
    values = [f'resource_metadata="{gateway_protected_resource_metadata_url()}"']
    if error:
        values.append(f'error="{error}"')
    return "Bearer " + ", ".join(values)
