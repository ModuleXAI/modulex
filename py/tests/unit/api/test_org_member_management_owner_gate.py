"""Regression tests: member-management mutations are OWNER-ONLY (defense in depth).

The frontend hides invite / remove-member from non-owners; this enforces the same
rule on the backend so a non-owner can't call the API directly. Covers:

  - the gate `organization_member_management_required`: owner passes, admin AND
    member are both denied with 403 + the member-management-specific body;
  - case-insensitive owner comparison;
  - structural: all four member-management routes ride THIS one shared guard
    (no per-route drift), while the role-update / settings routes stay on the
    looser admin-or-owner gate (unchanged).
"""
from __future__ import annotations

import uuid
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from app.api.organization import router as org_router
from app.core import auth as auth_mod
from app.core.auth import AuthResult, organization_member_management_required


def _auth(role: str | None) -> AuthResult:
    return AuthResult(
        user_id=str(uuid.uuid4()),
        email="x@example.com",
        username="x",
        role="INSTANCE_ADMIN",
        is_active=True,
        current_organization_id=str(uuid.uuid4()),
        current_organization_role=role,
    )


# ───────────────────────── the gate: owner-only ─────────────────────────


@pytest.mark.asyncio
async def test_gate_admits_owner_denies_admin_and_member():
    """owner -> pass; admin -> 403; member -> 403. Membership lookup is stubbed to
    a passthrough so we exercise only the role decision the gate adds on top."""
    async def _passthrough(request, current_user):
        return current_user

    with patch.object(auth_mod, "organization_membership_required", _passthrough):
        # owner -> pass
        ok = await organization_member_management_required(MagicMock(), _auth("owner"))
        assert ok.current_organization_role == "owner"

        # admin -> 403 (explicitly denied — this is the whole point of the change)
        with pytest.raises(HTTPException) as ei_admin:
            await organization_member_management_required(MagicMock(), _auth("admin"))
        assert ei_admin.value.status_code == 403
        assert ei_admin.value.detail == "Only the organization owner can manage members."

        # member -> 403
        with pytest.raises(HTTPException) as ei_member:
            await organization_member_management_required(MagicMock(), _auth("member"))
        assert ei_member.value.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize("owner_variant", ["owner", "Owner", "OWNER", "OwNeR"])
async def test_gate_owner_comparison_is_case_insensitive(owner_variant):
    async def _passthrough(request, current_user):
        return current_user

    with patch.object(auth_mod, "organization_membership_required", _passthrough):
        ok = await organization_member_management_required(MagicMock(), _auth(owner_variant))
        assert ok.current_organization_role == owner_variant


@pytest.mark.asyncio
async def test_gate_denies_when_role_unresolved():
    """role=None (e.g. role couldn't be resolved) is treated as non-owner -> 403.
    In the real flow a non-member is already 403'd inside the membership gate; this
    asserts the owner check itself is fail-closed and never admits a null role."""
    async def _passthrough(request, current_user):
        return current_user

    with patch.object(auth_mod, "organization_membership_required", _passthrough):
        with pytest.raises(HTTPException) as ei:
            await organization_member_management_required(MagicMock(), _auth(None))
        assert ei.value.status_code == 403


@pytest.mark.asyncio
async def test_gate_propagates_non_member_403_from_membership():
    """A genuine non-member is rejected by the membership gate before the owner
    check runs — the gate propagates that 403 (no leak past the membership wall)."""
    async def _deny_non_member(request, current_user):
        raise HTTPException(status_code=403, detail="User is not a member of organization")

    with patch.object(auth_mod, "organization_membership_required", _deny_non_member):
        with pytest.raises(HTTPException) as ei:
            await organization_member_management_required(MagicMock(), _auth("owner"))
        assert ei.value.status_code == 403


# ─────────────────── structural: one shared guard, no drift ───────────────────


def _route_dependency_calls(route) -> set:
    """Collect every dependency callable attached to a route (the Depends(...)
    defaults FastAPI resolved into route.dependant)."""
    calls = set()

    def _walk(dependant):
        if dependant.call is not None:
            calls.add(dependant.call)
        for sub in dependant.dependencies:
            _walk(sub)

    _walk(route.dependant)
    return calls


def _find_route(path_suffix: str, method: str):
    # Routes are stored with the router's prefix already applied (/organizations/...).
    full_path = f"{org_router.prefix}{path_suffix}"
    for r in org_router.routes:
        if getattr(r, "path", None) == full_path and method in getattr(r, "methods", set()):
            return r
    raise AssertionError(f"route not found: {method} {full_path}")


# (path as declared on the router, sans the /organizations prefix) -> HTTP method
MEMBER_MGMT_ROUTES = [
    ("/invite", "POST"),
    ("/{organization_id}/users/{user_id}", "DELETE"),
    ("/invitations/{invitation_id}/cancel", "POST"),
    ("/invitations/{invitation_id}/reinvite", "POST"),
]


@pytest.mark.parametrize("path_suffix,method", MEMBER_MGMT_ROUTES)
def test_all_member_management_routes_ride_the_owner_gate(path_suffix, method):
    route = _find_route(path_suffix, method)
    assert organization_member_management_required in _route_dependency_calls(route), (
        f"{method} {path_suffix} must depend on organization_member_management_required"
    )


@pytest.mark.parametrize(
    "path_suffix,method",
    [
        ("/{organization_id}/users/{user_id}/role", "PUT"),  # role update stays admin-capable
        ("/settings", "GET"),
        ("/llms", "GET"),
    ],
)
def test_unrelated_admin_routes_keep_the_admin_gate(path_suffix, method):
    """Unrelated admin-capable endpoints are NOT tightened to owner-only."""
    route = _find_route(path_suffix, method)
    calls = _route_dependency_calls(route)
    assert auth_mod.organization_admin_required in calls
    assert organization_member_management_required not in calls


@pytest.mark.asyncio
@pytest.mark.parametrize("role,method", [("USER", "jwt"), ("INSTANCE_ADMIN", "api_key")])
async def test_workspace_ownership_or_automation_cannot_manage_installation(role, method):
    user = _auth("owner")
    user.role, user.auth_method = role, method
    with pytest.raises(HTTPException) as denied:
        await auth_mod.instance_admin_required(user)
    assert denied.value.status_code == 403


def test_creation_requires_an_admin_session():
    assert auth_mod.instance_admin_required in _route_dependency_calls(_find_route("", "POST"))
