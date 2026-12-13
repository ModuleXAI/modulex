"""Lazy provisioning of the per-organization gateway execution context.

The universal gateway deliberately reuses the ENTIRE per-server MCP machinery
(catalog, execution, usage, idempotency, invocation audit) instead of
duplicating it. That machinery is keyed on a real ``mcp_servers`` row and, for
OAuth callers, a real ``mcp_oauth_grants`` row (composite FKs on
``mcp_invocations`` require both). So the gateway provisions, lazily and
idempotently:

- ONE hidden gateway server per organization (``is_gateway_managed=True``,
  ``workflow_scope='all_deployed'``). The existing deployment-sync and
  reconciliation machinery keeps its tool rows fresh exactly like any other
  all_deployed server — the gateway gets publication healing for free.
- ONE execution grant per (gateway server, user, client) — the delegated-user
  credential recorded on every invocation.

Neither row is ever exposed through the org-admin control plane (list filter
on ``is_gateway_managed``), and no API key is ever minted for a gateway
server: the ONLY way in is a validated OAuth token + live membership.

Transaction contract: methods flush; the caller commits.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.models.mcp_publishing import McpOAuthGrant, McpServer
from app.services.mcp.auth import McpAuthenticatedPrincipal
from app.services.mcp.limits import MCP_GATEWAY_USER_RATE_LIMIT_PER_MINUTE
from app.services.mcp.oauth import MCP_OAUTH_SCOPE, canonical_gateway_resource

logger = logging.getLogger(__name__)

GATEWAY_SERVER_NAME = "ModuleX Connect"
_UNKNOWN_CLIENT_ID = "mcp-client"


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _utcnow() -> datetime:
    return datetime.now(UTC)


class McpGatewayProvisioningError(RuntimeError):
    pass


async def ensure_gateway_server(db, *, organization_id: uuid.UUID, user_id: uuid.UUID) -> McpServer:
    """Get-or-create the organization's hidden gateway server, race-safely."""
    server = await _get_gateway_server(db, organization_id)
    if server is not None:
        return server

    statement = (
        pg_insert(McpServer)
        .values(
            id=uuid.uuid4(),
            organization_id=organization_id,
            created_by_user_id=user_id,
            owner_user_id=None,
            name=GATEWAY_SERVER_NAME,
            description="Auto-provisioned universal MCP gateway endpoint.",
            access_mode="private",
            workflow_scope="all_deployed",
            oauth_enabled=True,
            is_gateway_managed=True,
        )
        .on_conflict_do_nothing(
            index_elements=[McpServer.organization_id],
            index_where=(McpServer.is_gateway_managed & McpServer.deleted_at.is_(None)),
        )
    )
    await db.execute(statement)
    await db.flush()

    server = await _get_gateway_server(db, organization_id)
    if server is None:  # pragma: no cover - only under pathological races
        raise McpGatewayProvisioningError("Gateway server provisioning failed")

    # Seed the all_deployed tool rows through the SAME reconcile path the
    # control plane and the periodic repair worker use — one publication
    # implementation, not two.
    from app.services.mcp.control_plane import McpControlPlaneService

    try:
        await McpControlPlaneService(db).reconcile_server_workflow_scope(
            organization_id=organization_id,
            server_id=server.id,
            actor_user_id=user_id,
            expected_version=server.version,
        )
    except Exception:
        # Non-fatal: the periodic reconciliation worker heals publication
        # drift; an empty catalog on the very first request beats a 500.
        logger.exception(
            "Initial gateway publication seeding failed; periodic reconcile will heal",
            extra={"organization_id": str(organization_id), "server_id": str(server.id)},
        )
    return server


async def ensure_gateway_grant(
    db,
    *,
    server: McpServer,
    user_id: uuid.UUID,
    oauth_client_id: str | None,
) -> McpOAuthGrant:
    """Get-or-create the delegated-user execution grant for this server."""
    client_id = (oauth_client_id or _UNKNOWN_CLIENT_ID)[:2048]
    client_id_sha = _sha256(client_id)

    grant = await _get_grant(db, server, user_id, client_id_sha)
    if grant is not None:
        return grant

    statement = (
        pg_insert(McpOAuthGrant)
        .values(
            id=uuid.uuid4(),
            server_id=server.id,
            organization_id=server.organization_id,
            authorized_by_user_id=user_id,
            client_id=client_id,
            client_id_sha256=client_id_sha,
            client_display_name=None,
            redirect_uris_sha256=_sha256(""),
            scope=MCP_OAUTH_SCOPE,
            resource_uri_sha256=_sha256(canonical_gateway_resource()),
            issued_auth_epoch=server.auth_epoch,
            authorized_server_version=server.version,
            grant_version=1,
        )
        .on_conflict_do_nothing(
            index_elements=[
                McpOAuthGrant.server_id,
                McpOAuthGrant.authorized_by_user_id,
                McpOAuthGrant.client_id_sha256,
            ],
            index_where=McpOAuthGrant.revoked_at.is_(None),
        )
    )
    await db.execute(statement)
    await db.flush()

    grant = await _get_grant(db, server, user_id, client_id_sha)
    if grant is None:  # pragma: no cover - only under pathological races
        raise McpGatewayProvisioningError("Gateway grant provisioning failed")
    return grant


def build_gateway_principal(
    *, server: McpServer, grant: McpOAuthGrant, user_id: uuid.UUID
) -> McpAuthenticatedPrincipal:
    return McpAuthenticatedPrincipal(
        server_id=server.id,
        organization_id=server.organization_id,
        service_principal_id=server.id,
        authentication_method="oauth",
        credential_id=grant.id,
        actor_type="delegated_user",
        actor_user_id=user_id,
        auth_epoch=server.auth_epoch,
        rate_limit_per_minute=MCP_GATEWAY_USER_RATE_LIMIT_PER_MINUTE,
    )


async def _get_gateway_server(db, organization_id: uuid.UUID) -> McpServer | None:
    return (
        await db.execute(
            select(McpServer).where(
                McpServer.organization_id == organization_id,
                McpServer.is_gateway_managed.is_(True),
                McpServer.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()


async def _get_grant(
    db, server: McpServer, user_id: uuid.UUID, client_id_sha: str
) -> McpOAuthGrant | None:
    return (
        await db.execute(
            select(McpOAuthGrant).where(
                McpOAuthGrant.server_id == server.id,
                McpOAuthGrant.organization_id == server.organization_id,
                McpOAuthGrant.authorized_by_user_id == user_id,
                McpOAuthGrant.client_id_sha256 == client_id_sha,
                McpOAuthGrant.revoked_at.is_(None),
            )
        )
    ).scalar_one_or_none()
