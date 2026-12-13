"""Tests for persistent first-run onboarding state (2026-07-04 FE brief).

Three layers:
  1. Pure eligibility contract — should_show / bootstrap shape (AC #3, #4).
  2. Service state machine — finish idempotency + terminal-safety and
     progress terminal-preservation, driven against a fake AsyncSession so the
     money-/UX-critical rules are exercised without a real DB (AC #5, #6).
  3. API surface — request validation, serialization, and the `onboarding`
     object embedded in GET /auth/me (AC #1, #10).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import auth as auth_api
from app.api import onboarding as onboarding_api
from app.core.auth import AuthResult, user_auth_required
from app.models.user_onboarding import UserOnboardingState
from app.services import onboarding_service
from app.services.onboarding_service import (
    OnboardingService,
    STATUS_COMPLETED,
    STATUS_IN_PROGRESS,
    STATUS_NOT_STARTED,
    STATUS_SKIPPED,
    _should_show,
)


# ─────────────────────────── helpers / fakes ───────────────────────────


def _auth() -> AuthResult:
    return AuthResult(
        user_id=str(uuid.uuid4()),
        email="x@example.com",
        username="x",
        role="user",
        is_active=True,
    )


class _FakeResult:
    def __init__(self, row):
        self._row = row

    def scalar_one_or_none(self):
        return self._row


class _FakeSession:
    """Minimal AsyncSession stand-in for the OnboardingService write methods.

    Holds a single ``row`` (what ``_get_row`` returns); ``add`` replaces it.
    Enough surface for finish/progress: execute/add/commit/refresh/rollback +
    async-context-manager. No real SQL is run.
    """

    def __init__(self, row=None):
        self.row = row
        self.committed = False
        self.rolled_back = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, *args, **kwargs):
        return _FakeResult(self.row)

    def add(self, obj):
        self.row = obj

    async def commit(self):
        self.committed = True

    async def refresh(self, obj):
        pass

    async def rollback(self):
        self.rolled_back = True


def _patch_session(monkeypatch, fake: _FakeSession):
    monkeypatch.setattr(onboarding_service, "AsyncSessionLocal", lambda: fake)


def _build_onboarding_app() -> FastAPI:
    app = FastAPI()
    app.include_router(onboarding_api.router)
    app.dependency_overrides[user_auth_required] = _auth
    return app


# ─────────────────────── 1. pure eligibility contract ───────────────────────


def test_should_show_true_for_active_states():
    assert _should_show(STATUS_NOT_STARTED) is True
    assert _should_show(STATUS_IN_PROGRESS) is True


def test_should_show_false_for_terminal_and_unknown():
    assert _should_show(STATUS_COMPLETED) is False
    assert _should_show(STATUS_SKIPPED) is False
    assert _should_show(None) is False


def test_to_bootstrap_reflects_row():
    row = UserOnboardingState(
        user_id=uuid.uuid4(),
        status=STATUS_IN_PROGRESS,
        version="2026-07-first-run",
        step="starter",
        segment="dev",
        starter_slug="github_issue",
        starter_text="Create a GitHub issue",
        overture_seen=True,
    )
    out = OnboardingService._to_bootstrap(row)
    assert out == {
        "should_show": True,
        "status": "in_progress",
        "version": "2026-07-first-run",
        "step": "starter",
        "segment": "dev",
        "starter_slug": "github_issue",
        "starter_text": "Create a GitHub issue",
        "overture_seen": True,
    }


def test_empty_bootstrap_is_safe_default():
    # No record ⇒ treated as already-onboarded (AC #4 / #7 safety net).
    out = OnboardingService._to_bootstrap(None)
    assert out["should_show"] is False
    assert out["status"] == STATUS_COMPLETED


# ─────────────────────── 2. service state machine ───────────────────────


async def test_finish_completed_sets_terminal(monkeypatch):
    row = UserOnboardingState(user_id=uuid.uuid4(), status=STATUS_NOT_STARTED)
    _patch_session(monkeypatch, _FakeSession(row))

    out = await OnboardingService.finish(str(row.user_id), outcome="completed")

    assert out["status"] == STATUS_COMPLETED
    assert out["should_show"] is False
    assert row.completed_at is not None


async def test_finish_skip_does_not_downgrade_completed(monkeypatch):
    # AC #6: a later stale skip must NOT un-complete a finished record.
    completed_at = datetime(2026, 7, 4, tzinfo=timezone.utc)
    row = UserOnboardingState(
        user_id=uuid.uuid4(), status=STATUS_COMPLETED, completed_at=completed_at
    )
    _patch_session(monkeypatch, _FakeSession(row))

    out = await OnboardingService.finish(str(row.user_id), outcome="skipped")

    assert out["status"] == STATUS_COMPLETED
    assert row.status == STATUS_COMPLETED
    assert row.skipped_at is None
    assert row.completed_at == completed_at


async def test_finish_completed_is_idempotent(monkeypatch):
    row = UserOnboardingState(user_id=uuid.uuid4(), status=STATUS_NOT_STARTED)
    fake = _FakeSession(row)
    _patch_session(monkeypatch, fake)

    first = await OnboardingService.finish(str(row.user_id), outcome="completed")
    stamped = row.completed_at
    second = await OnboardingService.finish(str(row.user_id), outcome="completed")

    assert first["status"] == second["status"] == STATUS_COMPLETED
    # Re-finishing preserves the original terminal timestamp.
    assert row.completed_at == stamped


async def test_finish_skip_on_active(monkeypatch):
    row = UserOnboardingState(user_id=uuid.uuid4(), status=STATUS_IN_PROGRESS)
    _patch_session(monkeypatch, _FakeSession(row))

    out = await OnboardingService.finish(str(row.user_id), outcome="skipped")

    assert out["status"] == STATUS_SKIPPED
    assert row.skipped_at is not None


async def test_finish_creates_row_when_missing(monkeypatch):
    fake = _FakeSession(None)
    _patch_session(monkeypatch, fake)

    out = await OnboardingService.finish(str(uuid.uuid4()), outcome="completed")

    assert out["status"] == STATUS_COMPLETED
    assert fake.row is not None and fake.row.completed_at is not None


async def test_progress_updates_active_and_stamps_started_at(monkeypatch):
    row = UserOnboardingState(user_id=uuid.uuid4(), status=STATUS_NOT_STARTED)
    _patch_session(monkeypatch, _FakeSession(row))

    out = await OnboardingService.progress(
        str(row.user_id),
        status="in_progress",
        step="starter",
        segment="dev",
        starter_slug="github_issue",
        overture_seen=True,
    )

    assert out["status"] == STATUS_IN_PROGRESS
    assert out["step"] == "starter"
    assert out["segment"] == "dev"
    assert out["overture_seen"] is True
    assert row.started_at is not None


async def test_progress_preserves_terminal(monkeypatch):
    # Progress on a completed record is a no-op (never re-opens onboarding).
    row = UserOnboardingState(
        user_id=uuid.uuid4(), status=STATUS_COMPLETED, step=None
    )
    _patch_session(monkeypatch, _FakeSession(row))

    out = await OnboardingService.progress(
        str(row.user_id), status="in_progress", step="welcome"
    )

    assert out["status"] == STATUS_COMPLETED
    assert row.status == STATUS_COMPLETED
    assert row.step is None


async def test_progress_creates_row_when_missing(monkeypatch):
    fake = _FakeSession(None)
    _patch_session(monkeypatch, fake)

    out = await OnboardingService.progress(str(uuid.uuid4()), step="welcome")

    assert out["status"] == STATUS_IN_PROGRESS
    assert out["step"] == "welcome"
    assert fake.row is not None and fake.row.started_at is not None


# ─────────────────────────── 3. API surface ───────────────────────────


_SAMPLE_STATE = {
    "should_show": True,
    "status": "not_started",
    "version": "2026-07-first-run",
    "step": "welcome",
    "segment": None,
    "starter_slug": None,
    "starter_text": None,
    "overture_seen": False,
}


def test_get_state_returns_bootstrap():
    app = _build_onboarding_app()
    client = TestClient(app)
    with patch.object(
        onboarding_api.OnboardingService,
        "get_bootstrap",
        new=AsyncMock(return_value=_SAMPLE_STATE),
    ):
        r = client.get("/onboarding/state")
    assert r.status_code == 200
    assert r.json() == _SAMPLE_STATE


def test_finish_rejects_bad_outcome():
    app = _build_onboarding_app()
    client = TestClient(app)
    with patch.object(
        onboarding_api.OnboardingService, "finish", new=AsyncMock()
    ) as m:
        r = client.post("/onboarding/finish", json={"outcome": "bogus"})
    assert r.status_code == 422
    m.assert_not_awaited()


def test_finish_completed_passthrough():
    app = _build_onboarding_app()
    client = TestClient(app)
    done = {**_SAMPLE_STATE, "should_show": False, "status": "completed"}
    with patch.object(
        onboarding_api.OnboardingService,
        "finish",
        new=AsyncMock(return_value=done),
    ) as m:
        r = client.post(
            "/onboarding/finish",
            json={"outcome": "completed", "version": "2026-07-first-run"},
        )
    assert r.status_code == 200
    assert r.json()["status"] == "completed"
    assert r.json()["should_show"] is False
    m.assert_awaited_once()
    assert m.await_args.kwargs["outcome"] == "completed"


def test_progress_rejects_terminal_status():
    # Terminal transitions must go through /finish, not /progress.
    app = _build_onboarding_app()
    client = TestClient(app)
    with patch.object(
        onboarding_api.OnboardingService, "progress", new=AsyncMock()
    ) as m:
        r = client.patch("/onboarding/progress", json={"status": "completed"})
    assert r.status_code == 422
    m.assert_not_awaited()


def test_progress_passthrough():
    app = _build_onboarding_app()
    client = TestClient(app)
    updated = {**_SAMPLE_STATE, "status": "in_progress", "step": "starter"}
    with patch.object(
        onboarding_api.OnboardingService,
        "progress",
        new=AsyncMock(return_value=updated),
    ) as m:
        r = client.patch(
            "/onboarding/progress",
            json={"status": "in_progress", "step": "starter", "segment": "dev"},
        )
    assert r.status_code == 200
    assert r.json()["status"] == "in_progress"
    m.assert_awaited_once()
    assert m.await_args.kwargs["step"] == "starter"


def test_auth_me_embeds_onboarding():
    # AC #1: the onboarding object rides in the initial authenticated bootstrap.
    app = FastAPI()
    app.include_router(auth_api.router)
    app.dependency_overrides[user_auth_required] = _auth
    client = TestClient(app)
    with patch.object(
        onboarding_service.OnboardingService,
        "get_bootstrap",
        new=AsyncMock(return_value=_SAMPLE_STATE),
    ):
        r = client.get("/auth/me")
    assert r.status_code == 200
    body = r.json()
    assert "onboarding" in body
    assert body["onboarding"]["should_show"] is True
    assert body["onboarding"]["status"] == "not_started"


def test_auth_me_organizations_embeds_onboarding():
    # The endpoint the FE server-side bootstrap (getOrEnsureOrganization) reads;
    # onboarding must ride here too so eligibility is known before first paint.
    from app.services import organization_service as org_service

    app = FastAPI()
    app.include_router(auth_api.router)
    app.dependency_overrides[user_auth_required] = _auth
    client = TestClient(app)
    with patch.object(
        org_service.OrganizationService,
        "get_user_organizations",
        new=AsyncMock(return_value=[]),
    ), patch.object(
        onboarding_service.OnboardingService,
        "get_bootstrap",
        new=AsyncMock(return_value=_SAMPLE_STATE),
    ):
        r = client.get("/auth/me/organizations")
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    assert "organizations" in body
    assert body["onboarding"]["should_show"] is True
    assert body["onboarding"]["status"] == "not_started"
