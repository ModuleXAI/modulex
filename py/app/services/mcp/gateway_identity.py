"""Identity and active-organization resolution for the universal MCP gateway.

Organizations live in ModuleX Postgres, NOT in the OAuth token: a validated
token proves only "which Clerk user". This module answers "which organization
does this connection operate as" with three possible states:

- ``active``               — a live grant exists (or was auto-created for a
                             single-org user); requests run as that org.
- ``selection_required``   — multi-org user with no valid grant; the gateway
                             exposes only the organization-selection tools.
- ``no_organizations``     — the user has no active memberships; nothing to do.

Grant rows are never trusted on their own — live membership is re-checked on
EVERY request, and a stale grant (membership revoked) is deleted on sight.
That per-request check IS the instant-revocation guarantee: a user removed
from an organization loses gateway access on their next call even while their
OAuth token is still cryptographically valid.

Transaction contract (same as McpControlPlaneService): methods flush, the
caller commits.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Sequence

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.models.mcp_publishing import McpGatewayGrant
from app.models.organization import Organization, OrganizationMember
from app.models.user import User
from app.services.mcp.oauth_token import McpOAuthClaims

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(UTC)


GatewayState = Literal["active", "selection_required", "no_organizations"]
GrantAction = Literal["none", "create", "delete"]


class McpGatewayIdentityError(ValueError):
    """Raised when a validated token cannot be resolved to a gateway identity.

    ``reason`` is a stable machine-readable code; messages carry no secrets.
    """

    def __init__(self, reason: str):
        super().__init__(f"MCP gateway identity resolution failed ({reason})")
        self.reason = reason


@dataclass(frozen=True, slots=True)
class OrganizationOption:
    organization_id: uuid.UUID
    name: str
    role: str


@dataclass(frozen=True, slots=True)
class GatewayIdentity:
    """A fully-resolved 'this user, operating as this organization'."""

    user_id: uuid.UUID
    organization_id: uuid.UUID
    clerk_subject: str
    oauth_client_id: str | None


@dataclass(frozen=True, slots=True)
class GatewayResolution:
    state: GatewayState
    identity: GatewayIdentity | None
    # Always the user's CURRENT active memberships — the selection tools stay
    # available after a grant exists (switching org = choosing again).
    options: tuple[OrganizationOption, ...]


@dataclass(frozen=True, slots=True)
class GatewayDecision:
    """Pure outcome of the grant-vs-memberships comparison."""

    state: GatewayState
    active_organization_id: uuid.UUID | None
    grant_action: GrantAction


def decide_gateway_resolution(
    grant_organization_id: uuid.UUID | None,
    membership_organization_ids: Sequence[uuid.UUID],
) -> GatewayDecision:
    """Compare the stored grant against LIVE memberships and decide the state.

    Rules, in order:
    - no memberships        → no_organizations (stale grant deleted)
    - grant org still live  → active, keep grant
    - grant stale / absent  → exactly one membership: auto-grant it;
                              otherwise: selection_required (stale grant deleted)
    """
    memberships = list(membership_organization_ids)

    if not memberships:
        return GatewayDecision(
            state="no_organizations",
            active_organization_id=None,
            grant_action="delete" if grant_organization_id else "none",
        )

    if grant_organization_id is not None and grant_organization_id in memberships:
        return GatewayDecision(
            state="active",
            active_organization_id=grant_organization_id,
            grant_action="none",
        )

    if len(memberships) == 1:
        return GatewayDecision(
            state="active",
            active_organization_id=memberships[0],
            grant_action="create",
        )

    return GatewayDecision(
        state="selection_required",
        active_organization_id=None,
        grant_action="delete" if grant_organization_id else "none",
    )


class McpGatewayIdentityService:
    """DB-backed resolution around the pure decision core."""

    def __init__(self, db):
        self._db = db

    async def resolve(self, claims: McpOAuthClaims) -> GatewayResolution:
        """Resolve a validated token to a gateway state, self-healing the grant."""
        user = await self._get_active_user(claims.subject)
        options = await self._get_active_memberships(user.id)
        grant = await self._get_grant(user.id)

        decision = decide_gateway_resolution(
            grant.organization_id if grant is not None else None,
            [option.organization_id for option in options],
        )

        if decision.grant_action == "delete" and grant is not None:
            await self._delete_grant(grant)
            logger.info(
                "MCP gateway grant dropped (membership no longer active)",
                extra={"user_id": str(user.id)},
            )
        elif decision.grant_action == "create":
            await self._upsert_grant(user.id, decision.active_organization_id)

        identity = None
        if decision.state == "active":
            identity = GatewayIdentity(
                user_id=user.id,
                organization_id=decision.active_organization_id,
                clerk_subject=claims.subject,
                oauth_client_id=claims.client_id,
            )
        return GatewayResolution(
            state=decision.state, identity=identity, options=tuple(options)
        )

    async def choose_organization(
        self, claims: McpOAuthClaims, organization_id: uuid.UUID
    ) -> GatewayResolution:
        """Set the active organization; only a LIVE membership can be chosen."""
        user = await self._get_active_user(claims.subject)
        options = await self._get_active_memberships(user.id)

        if organization_id not in {option.organization_id for option in options}:
            raise McpGatewayIdentityError("not_a_member")

        await self._upsert_grant(user.id, organization_id)
        return GatewayResolution(
            state="active",
            identity=GatewayIdentity(
                user_id=user.id,
                organization_id=organization_id,
                clerk_subject=claims.subject,
                oauth_client_id=claims.client_id,
            ),
            options=tuple(options),
        )

    # -- DB access (kept small so tests can stub each independently) ----------

    async def _get_active_user(self, clerk_subject: str) -> User:
        # No JIT provisioning here (unlike main-app auth): a Clerk identity
        # that has never signed into ModuleX has no org context to operate in.
        user = (
            await self._db.execute(select(User).where(User.oauth_subject == clerk_subject))
        ).scalar_one_or_none()
        if user is None:
            raise McpGatewayIdentityError("user_not_provisioned")
        if not user.is_active:
            raise McpGatewayIdentityError("user_inactive")
        return user

    async def _get_active_memberships(
        self, user_id: uuid.UUID
    ) -> list[OrganizationOption]:
        rows = (
            await self._db.execute(
                select(
                    OrganizationMember.organization_id,
                    Organization.name,
                    OrganizationMember.role,
                )
                .join(
                    Organization,
                    Organization.id == OrganizationMember.organization_id,
                )
                .where(
                    OrganizationMember.user_id == user_id,
                    OrganizationMember.is_active.is_(True),
                    Organization.is_active.is_(True),
                )
                .order_by(Organization.name, OrganizationMember.organization_id)
            )
        ).all()
        return [
            OrganizationOption(organization_id=row[0], name=row[1], role=row[2])
            for row in rows
        ]

    async def _get_grant(self, user_id: uuid.UUID) -> McpGatewayGrant | None:
        return (
            await self._db.execute(
                select(McpGatewayGrant).where(McpGatewayGrant.user_id == user_id)
            )
        ).scalar_one_or_none()

    async def _delete_grant(self, grant: McpGatewayGrant) -> None:
        await self._db.delete(grant)
        await self._db.flush()

    async def _upsert_grant(
        self, user_id: uuid.UUID, organization_id: uuid.UUID
    ) -> None:
        # Atomic on UNIQUE(user_id): concurrent selections race safely,
        # last write wins.
        statement = (
            pg_insert(McpGatewayGrant)
            .values(
                id=uuid.uuid4(),
                user_id=user_id,
                organization_id=organization_id,
                created_at=_utcnow(),
                updated_at=_utcnow(),
            )
            .on_conflict_do_update(
                index_elements=[McpGatewayGrant.user_id],
                set_={"organization_id": organization_id, "updated_at": _utcnow()},
            )
        )
        await self._db.execute(statement)
        await self._db.flush()
