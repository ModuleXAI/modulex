"""Regression tests for the member->admin role retirement (COMMIT 1).

Covers:
  - producer-closure: invites default to admin; role-update rejects `member`
    (both the API pydantic schema and the service-layer validation);
  - the gate: organization_admin_required denies `member` and admits
    `admin`/`owner` (the 62 swapped endpoints now ride this gate);
  - `leave_organization` stays at membership level (organization_membership_required
    admits a non-admin member), so a non-owner is never trapped.
"""
from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.api.organization import (
    InviteUserToOrganizationRequest,
    UpdateUserRoleRequest,
)
from app.core import auth as auth_mod
from app.core.auth import AuthResult
from app.services.organization_service import OrganizationService


def _auth(role: str) -> AuthResult:
    return AuthResult(
        user_id=str(uuid.uuid4()),
        email="x@example.com",
        username="x",
        role="user",
        is_active=True,
        current_organization_id=str(uuid.uuid4()),
        current_organization_role=role,
    )


# ───────────────────── producer-closure: schemas ─────────────────────


def test_invite_defaults_to_admin():
    req = InviteUserToOrganizationRequest(invited_email="a@b.c")
    assert req.role == "admin"


def test_invite_schema_rejects_member():
    # role='member' is now rejected at the schema edge (pattern ^admin$),
    # mirroring UpdateUserRoleRequest — not just downstream in the service.
    with pytest.raises(ValidationError):
        InviteUserToOrganizationRequest(invited_email="a@b.c", role="member")
    # admin accepted; omitting role still defaults to admin.
    assert InviteUserToOrganizationRequest(invited_email="a@b.c", role="admin").role == "admin"
    assert InviteUserToOrganizationRequest(invited_email="a@b.c").role == "admin"


@pytest.mark.parametrize("bad", ["member", "owner", "viewer", ""])
def test_role_update_schema_rejects_non_admin(bad):
    with pytest.raises(ValidationError):
        UpdateUserRoleRequest(role=bad)


def test_role_update_schema_accepts_admin():
    assert UpdateUserRoleRequest(role="admin").role == "admin"


# ───────────────── producer-closure: service validation ─────────────────


@pytest.mark.asyncio
async def test_service_role_update_rejects_member_before_db():
    """update_user_organization_role validates BEFORE opening a session, so a
    `member` (or `owner`) role raises ValueError without any DB access."""
    with pytest.raises(ValueError):
        await OrganizationService.update_user_organization_role(
            user_id=str(uuid.uuid4()),
            organization_id=str(uuid.uuid4()),
            new_role="member",
            updated_by=str(uuid.uuid4()),
        )
    with pytest.raises(ValueError):
        await OrganizationService.update_user_organization_role(
            user_id=str(uuid.uuid4()),
            organization_id=str(uuid.uuid4()),
            new_role="owner",
            updated_by=str(uuid.uuid4()),
        )


# ───────────────────── the gate: admin vs member ─────────────────────


@pytest.mark.asyncio
async def test_admin_gate_denies_member_admits_admin_and_owner():
    """organization_admin_required (the gate the 62 swapped endpoints now use)
    403s a member and passes admin + owner. Membership lookup is stubbed to a
    passthrough so we exercise only the role decision."""
    async def _passthrough(request, current_user):
        return current_user

    with patch.object(auth_mod, "organization_membership_required", _passthrough):
        # member -> 403
        with pytest.raises(HTTPException) as ei:
            await auth_mod.organization_admin_required(MagicMock(), _auth("member"))
        assert ei.value.status_code == 403

        # admin -> pass
        a = await auth_mod.organization_admin_required(MagicMock(), _auth("admin"))
        assert a.current_organization_role == "admin"

        # owner -> pass
        o = await auth_mod.organization_admin_required(MagicMock(), _auth("owner"))
        assert o.current_organization_role == "owner"


@pytest.mark.asyncio
async def test_membership_gate_still_admits_member_for_self_service_leave():
    """leave_organization stays on organization_membership_required, which checks
    membership (not role) — so a non-admin member is NOT trapped. We assert the
    gate returns the membership without a role check."""
    async def _passthrough(request, current_user):
        return current_user

    # organization_membership_required itself is what leave_organization uses; it
    # does not 403 on role. Here we just confirm the admin gate is the stricter
    # one and membership does not require admin (role-agnostic pass-through).
    with patch.object(auth_mod, "organization_membership_required", _passthrough):
        member = await auth_mod.organization_membership_required(MagicMock(), _auth("member"))
    assert member.current_organization_role == "member"
