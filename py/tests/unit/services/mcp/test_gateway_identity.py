"""Contract tests for universal-gateway identity/org resolution.

The decision core is pure and exhaustively tested; service flows are tested
through stubbed DB accessors so every grant mutation is observable.
"""

from __future__ import annotations

import uuid

import pytest

from app.services.mcp.gateway_identity import (
    GatewayDecision,
    McpGatewayIdentityError,
    McpGatewayIdentityService,
    OrganizationOption,
    decide_gateway_resolution,
)
from app.services.mcp.oauth_token import McpOAuthClaims

ORG_A = uuid.uuid4()
ORG_B = uuid.uuid4()
ORG_STALE = uuid.uuid4()

CLAIMS = McpOAuthClaims(
    subject="user_2abc",
    client_id="client_123",
    scopes=frozenset({"openid"}),
    audiences=("https://connect.example.test/mcp",),
)


# -- pure decision core -------------------------------------------------------


@pytest.mark.parametrize(
    ("grant", "memberships", "expected"),
    [
        # no memberships: always no_organizations; stale grant is deleted
        (None, [], GatewayDecision("no_organizations", None, "none")),
        (ORG_STALE, [], GatewayDecision("no_organizations", None, "delete")),
        # grant still live: active, untouched — even with other orgs present
        (ORG_A, [ORG_A], GatewayDecision("active", ORG_A, "none")),
        (ORG_A, [ORG_A, ORG_B], GatewayDecision("active", ORG_A, "none")),
        # no grant: single org auto-grants, multi org requires selection
        (None, [ORG_A], GatewayDecision("active", ORG_A, "create")),
        (None, [ORG_A, ORG_B], GatewayDecision("selection_required", None, "none")),
        # stale grant: single remaining auto-switches, multi requires re-selection
        (ORG_STALE, [ORG_A], GatewayDecision("active", ORG_A, "create")),
        (
            ORG_STALE,
            [ORG_A, ORG_B],
            GatewayDecision("selection_required", None, "delete"),
        ),
    ],
)
def test_decision_matrix(grant, memberships, expected) -> None:
    assert decide_gateway_resolution(grant, memberships) == expected


# -- service flows with observable grant mutations ---------------------------


class _FakeUser:
    def __init__(self) -> None:
        self.id = uuid.uuid4()
        self.is_active = True


class _FakeGrant:
    def __init__(self, organization_id: uuid.UUID) -> None:
        self.organization_id = organization_id


class _StubService(McpGatewayIdentityService):
    """Overrides the tiny DB accessors; records every grant mutation."""

    def __init__(self, *, memberships, grant_org=None, user=None):
        super().__init__(db=None)
        self.user = user or _FakeUser()
        self.memberships = memberships
        self.grant = _FakeGrant(grant_org) if grant_org else None
        self.mutations: list[tuple[str, uuid.UUID | None]] = []

    async def _get_active_user(self, clerk_subject):
        if self.user is None:
            raise McpGatewayIdentityError("user_not_provisioned")
        if not self.user.is_active:
            raise McpGatewayIdentityError("user_inactive")
        return self.user

    async def _get_active_memberships(self, user_id):
        return self.memberships

    async def _get_grant(self, user_id):
        return self.grant

    async def _delete_grant(self, grant):
        self.mutations.append(("delete", grant.organization_id))
        self.grant = None

    async def _upsert_grant(self, user_id, organization_id):
        self.mutations.append(("upsert", organization_id))
        self.grant = _FakeGrant(organization_id)


def _option(org_id: uuid.UUID, name: str = "Org") -> OrganizationOption:
    return OrganizationOption(organization_id=org_id, name=name, role="admin")


async def test_single_org_user_is_auto_granted_invisibly() -> None:
    service = _StubService(memberships=[_option(ORG_A, "Acme")])
    resolution = await service.resolve(CLAIMS)
    assert resolution.state == "active"
    assert resolution.identity.organization_id == ORG_A
    assert resolution.identity.clerk_subject == "user_2abc"
    assert service.mutations == [("upsert", ORG_A)]


async def test_multi_org_user_without_grant_must_select() -> None:
    service = _StubService(memberships=[_option(ORG_A), _option(ORG_B)])
    resolution = await service.resolve(CLAIMS)
    assert resolution.state == "selection_required"
    assert resolution.identity is None
    assert {o.organization_id for o in resolution.options} == {ORG_A, ORG_B}
    assert service.mutations == []


async def test_live_grant_resolves_active_without_mutations() -> None:
    service = _StubService(
        memberships=[_option(ORG_A), _option(ORG_B)], grant_org=ORG_B
    )
    resolution = await service.resolve(CLAIMS)
    assert resolution.state == "active"
    assert resolution.identity.organization_id == ORG_B
    assert service.mutations == []


async def test_revoked_membership_drops_grant_and_reenters_selection() -> None:
    # The instant-revocation guarantee: kicked from the granted org, the very
    # next request self-heals the grant away and denies that org.
    service = _StubService(
        memberships=[_option(ORG_A), _option(ORG_B)], grant_org=ORG_STALE
    )
    resolution = await service.resolve(CLAIMS)
    assert resolution.state == "selection_required"
    assert service.mutations == [("delete", ORG_STALE)]


async def test_kicked_user_with_single_remaining_org_auto_switches() -> None:
    service = _StubService(memberships=[_option(ORG_A)], grant_org=ORG_STALE)
    resolution = await service.resolve(CLAIMS)
    assert resolution.state == "active"
    assert resolution.identity.organization_id == ORG_A
    assert service.mutations == [("upsert", ORG_A)]


async def test_user_with_no_orgs_gets_no_organizations_state() -> None:
    service = _StubService(memberships=[], grant_org=ORG_STALE)
    resolution = await service.resolve(CLAIMS)
    assert resolution.state == "no_organizations"
    assert resolution.options == ()
    assert service.mutations == [("delete", ORG_STALE)]


async def test_choose_organization_requires_live_membership() -> None:
    service = _StubService(memberships=[_option(ORG_A)])
    with pytest.raises(McpGatewayIdentityError) as exc_info:
        await service.choose_organization(CLAIMS, ORG_B)
    assert exc_info.value.reason == "not_a_member"
    assert service.mutations == []


async def test_choose_organization_switches_active_org() -> None:
    service = _StubService(
        memberships=[_option(ORG_A), _option(ORG_B)], grant_org=ORG_A
    )
    resolution = await service.choose_organization(CLAIMS, ORG_B)
    assert resolution.state == "active"
    assert resolution.identity.organization_id == ORG_B
    assert service.mutations == [("upsert", ORG_B)]


async def test_inactive_user_is_rejected() -> None:
    user = _FakeUser()
    user.is_active = False
    service = _StubService(memberships=[_option(ORG_A)], user=user)
    with pytest.raises(McpGatewayIdentityError) as exc_info:
        await service.resolve(CLAIMS)
    assert exc_info.value.reason == "user_inactive"


async def test_unprovisioned_user_is_rejected() -> None:
    service = _StubService(memberships=[])
    service.user = None
    with pytest.raises(McpGatewayIdentityError) as exc_info:
        await service.resolve(CLAIMS)
    assert exc_info.value.reason == "user_not_provisioned"
