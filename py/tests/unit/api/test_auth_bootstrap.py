"""Tests for GET /auth/bootstrap (2026-07-18 cold-load FE brief).

Four layers:
  1. Pure HTTP helpers — ETag computation + If-None-Match semantics.
  2. Handler contract — response shape, genuine concurrency (event-handshake
     fakes deadlock unless the two service calls are actually in flight
     together), 304 revalidation, Server-Timing.
  3. Zero-org fallback — fires only on an empty list, fail-open on error.
  4. Shared creation helper — ensure_default_org_for_user membership-probe
     idempotency (the race-safety re-check that runs under the users row lock).
"""
from __future__ import annotations

import asyncio
import uuid
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import auth as auth_api
from app.core.auth import AuthResult, user_auth_required
from app.models.user import User
from app.services.onboarding_service import OnboardingService
from app.services.organization_service import OrganizationService

# ─────────────────────────── helpers / fakes ───────────────────────────

_ORG = {
    "id": "7e0a4a4e-0000-4000-8000-000000000001",
    "slug": "acme",
    "name": "Acme",
    "domain": None,
    "role": "owner",
    "joined_at": "2026-07-01T00:00:00+00:00",
    "is_default": False,
}

_ONBOARDING = {
    "should_show": True,
    "status": "not_started",
    "version": "2026-07-first-run",
    "step": None,
    "segment": None,
    "starter_slug": None,
    "starter_text": None,
    "overture_seen": False,
}


def _auth() -> AuthResult:
    return AuthResult(
        user_id="7e0a4a4e-0000-4000-8000-0000000000aa",
        email="x@example.com",
        username="x",
        role="user",
        is_active=True,
    )


def _build_app(auth: AuthResult | None = None) -> TestClient:
    app = FastAPI()
    app.include_router(auth_api.router)
    fixed = auth or _auth()
    app.dependency_overrides[user_auth_required] = lambda: fixed
    return TestClient(app)


def _patch_services(orgs, onboarding=_ONBOARDING):
    """Patch the two service reads the handler gathers."""
    return (
        patch.object(
            OrganizationService,
            "get_user_organizations",
            new=AsyncMock(return_value=orgs),
        ),
        patch.object(
            OnboardingService,
            "get_bootstrap",
            new=AsyncMock(return_value=onboarding),
        ),
    )


# ─────────────────────── 1. pure HTTP helper contract ───────────────────────


def test_etag_is_stable_and_quoted():
    body = {"user": {"id": "u"}, "organizations": [_ORG], "onboarding": _ONBOARDING}
    a = auth_api._bootstrap_etag(body)
    b = auth_api._bootstrap_etag(dict(body))  # same content, new dict
    assert a == b
    assert a.startswith('"') and a.endswith('"')


def test_etag_changes_when_content_changes():
    body = {"organizations": [_ORG]}
    changed = {"organizations": [{**_ORG, "name": "Renamed"}]}
    assert auth_api._bootstrap_etag(body) != auth_api._bootstrap_etag(changed)


def test_if_none_match_semantics():
    etag = '"abc123"'
    assert auth_api._if_none_match_matches(etag, etag) is True
    assert auth_api._if_none_match_matches(f"W/{etag}", etag) is True
    assert auth_api._if_none_match_matches(f'"zzz", {etag}', etag) is True
    assert auth_api._if_none_match_matches("*", etag) is True
    assert auth_api._if_none_match_matches('"zzz"', etag) is False
    assert auth_api._if_none_match_matches(None, etag) is False
    assert auth_api._if_none_match_matches("", etag) is False


# ─────────────────────────── 2. handler contract ───────────────────────────


def test_bootstrap_shape_and_user_fields():
    p1, p2 = _patch_services([_ORG])
    with p1, p2:
        client = _build_app()
        res = client.get("/auth/bootstrap")
    assert res.status_code == 200
    data = res.json()
    assert set(data.keys()) == {"user", "organizations", "onboarding"}
    assert data["user"] == {
        "id": "7e0a4a4e-0000-4000-8000-0000000000aa",
        "email": "x@example.com",
        "username": "x",
        "role": "user",
    }
    assert data["organizations"] == [_ORG]
    assert data["onboarding"] == _ONBOARDING
    assert res.headers["etag"].startswith('"')
    assert res.headers["cache-control"] == "private, no-cache"
    assert res.headers["server-timing"].startswith("bootstrap;dur=")


def test_bootstrap_fetches_concurrently():
    """Event-handshake fakes: each service call waits for the OTHER to have
    started. Sequential awaits would deadlock (→ timeout → 500); only a real
    gather lets both start and complete."""
    orgs_started = asyncio.Event()
    onb_started = asyncio.Event()

    async def fake_orgs(user_id, role_filter=None, db=None):
        orgs_started.set()
        await asyncio.wait_for(onb_started.wait(), timeout=2)
        return [_ORG]

    async def fake_onb(user_id):
        onb_started.set()
        await asyncio.wait_for(orgs_started.wait(), timeout=2)
        return _ONBOARDING

    with (
        patch.object(OrganizationService, "get_user_organizations", new=fake_orgs),
        patch.object(OnboardingService, "get_bootstrap", new=fake_onb),
    ):
        client = _build_app()
        res = client.get("/auth/bootstrap")
    assert res.status_code == 200
    assert res.json()["organizations"] == [_ORG]


def test_bootstrap_304_on_matching_if_none_match():
    p1, p2 = _patch_services([_ORG])
    with p1, p2:
        client = _build_app()
        first = client.get("/auth/bootstrap")
        etag = first.headers["etag"]
        revalidated = client.get(
            "/auth/bootstrap", headers={"If-None-Match": etag}
        )
    assert revalidated.status_code == 304
    assert revalidated.content == b""
    assert revalidated.headers["etag"] == etag


def test_bootstrap_200_with_new_etag_when_data_changed():
    p1, p2 = _patch_services([_ORG])
    with p1, p2:
        client = _build_app()
        first = client.get("/auth/bootstrap")
    old_etag = first.headers["etag"]

    renamed = {**_ORG, "name": "Renamed"}
    p1, p2 = _patch_services([renamed])
    with p1, p2:
        client = _build_app()
        res = client.get("/auth/bootstrap", headers={"If-None-Match": old_etag})
    assert res.status_code == 200
    assert res.headers["etag"] != old_etag
    assert res.json()["organizations"] == [renamed]


# ─────────────────────────── 3. zero-org fallback ───────────────────────────


def test_removed_user_never_gets_a_new_workspace():
    fallback = AsyncMock(return_value=[_ORG])
    p1, p2 = _patch_services([])
    with p1, p2, patch.object(auth_api, "_ensure_default_org_fallback", fallback):
        response = _build_app().get("/auth/bootstrap")
    assert response.json()["organizations"] == []
    fallback.assert_not_awaited()


def test_fallback_fires_only_for_admin_when_org_list_empty():
    fallback = AsyncMock(return_value=[_ORG])
    p1, p2 = _patch_services([])
    with p1, p2, patch.object(auth_api, "_ensure_default_org_fallback", fallback):
        admin = _auth()
        admin.role = "INSTANCE_ADMIN"
        client = _build_app(admin)
        res = client.get("/auth/bootstrap")
    assert res.status_code == 200
    assert res.json()["organizations"] == [_ORG]
    fallback.assert_awaited_once()


def test_fallback_not_called_when_orgs_exist():
    fallback = AsyncMock(return_value=[])
    p1, p2 = _patch_services([_ORG])
    with p1, p2, patch.object(auth_api, "_ensure_default_org_fallback", fallback):
        client = _build_app()
        res = client.get("/auth/bootstrap")
    assert res.status_code == 200
    fallback.assert_not_awaited()


def test_fallback_is_fail_open():
    """A broken creation path (session factory raising) must yield 200 + [] —
    bootstrap may degrade but never break login."""
    p1, p2 = _patch_services([])
    boom = patch.object(
        auth_api, "AsyncSessionLocal", side_effect=RuntimeError("db down")
    )
    with p1, p2, boom:
        admin = _auth()
        admin.role = "INSTANCE_ADMIN"
        client = _build_app(admin)
        res = client.get("/auth/bootstrap")
    assert res.status_code == 200
    assert res.json()["organizations"] == []


# ──────────────────── 4. shared creation helper (race re-check) ────────────────────


class _ProbeResult:
    def __init__(self, row):
        self._row = row

    def scalar_one_or_none(self):
        return self._row


class _ProbeSession:
    """Fake AsyncSession whose execute() answers the membership probe."""

    def __init__(self, membership_row):
        self._membership_row = membership_row

    async def execute(self, *args, **kwargs):
        return _ProbeResult(self._membership_row)


def _user() -> User:
    return User(
        id=uuid.uuid4(),
        email="x@example.com",
        username="x",
        role="USER",
        is_active=True,
    )


async def test_ensure_default_org_skips_when_membership_exists():
    """The loser of the row-lock race re-probes and must create NOTHING."""
    create = AsyncMock()
    with patch.object(OrganizationService, "create_organization", create):
        result = await OrganizationService.ensure_default_org_for_user(
            _ProbeSession(membership_row=uuid.uuid4()), user=_user()
        )
    assert result is None
    create.assert_not_awaited()


async def test_ensure_default_org_creates_when_no_membership():
    org = type(
        "Org", (), {"id": uuid.uuid4(), "name": "x’s Workspace", "slug": "xs-workspace"}
    )()
    create = AsyncMock(return_value=org)
    add_member = AsyncMock(return_value=True)
    seed = AsyncMock()
    with (
        patch.object(OrganizationService, "create_organization", create),
        patch.object(OrganizationService, "add_user_to_organization", add_member),
        patch.object(
            OrganizationService, "_ensure_unique_slug", new=AsyncMock(return_value="xs-workspace")
        ),
        patch(
            "app.services.organization_seeding_service.seed_new_organization_defaults",
            seed,
        ),
    ):
        result = await OrganizationService.ensure_default_org_for_user(
            _ProbeSession(membership_row=None), user=_user()
        )
    assert result is org
    create.assert_awaited_once()
    add_member.assert_awaited_once()
    seed.assert_awaited_once()
    # Owner membership, limit check skipped (owner of their own workspace).
    assert add_member.await_args.kwargs["role"] == "owner"
    assert add_member.await_args.kwargs["skip_limit_check"] is True
