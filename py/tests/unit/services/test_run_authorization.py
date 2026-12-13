"""Unit tests for the centralized SSE run-ownership guards (CWE-639 IDOR fix).

Covers app/services/run_authorization.py:
  - assert_run_in_org   - workflow runs: DB-authoritative (org-scoped
    workflow_runs) + Redis status fallback + bounded retry for the
    just-started race. Never default-allows.
  - assert_run_in_chat  - composer/assistant agent runs: chat.running_id binds
    the live/interrupted run race-free; Redis status.thread_id binds a
    recently-finished run. Foreign / cross-chat / unknown -> 404.
"""
from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.services import run_authorization as ra

ORG_X = str(uuid.uuid4())
ORG_Y = str(uuid.uuid4())
CHAT_X = str(uuid.uuid4())
RUN = str(uuid.uuid4())


class _FakeSessionCtx:
    """Stand-in for `async with async_session_maker() as db`."""

    async def __aenter__(self):
        return MagicMock(name="db")

    async def __aexit__(self, *exc):
        return False


def _fake_session_maker():
    return _FakeSessionCtx()


def _redis(status=None):
    r = MagicMock()
    r.get_status = AsyncMock(return_value=status)
    return r


# ───────────────────────── assert_run_in_org ─────────────────────────


@pytest.mark.asyncio
async def test_org_allows_when_db_row_owned():
    """DB authoritative: an org-scoped workflow_runs row -> allow, no Redis."""
    redis = _redis(status=None)
    with patch.object(ra, "async_session_maker", _fake_session_maker), patch.object(
        ra, "get_run_by_run_id",
        AsyncMock(return_value={"run_id": RUN, "organization_id": ORG_X}),
    ):
        await ra.assert_run_in_org(RUN, ORG_X, redis)  # no raise
    redis.get_status.assert_not_called()  # DB hit short-circuits the fallback


@pytest.mark.asyncio
async def test_org_allows_via_redis_fallback_when_db_missing():
    """Not-yet-persisted run: DB None but Redis status org matches -> allow."""
    redis = _redis(status={"organization_id": ORG_X, "thread_id": CHAT_X})
    with patch.object(ra, "async_session_maker", _fake_session_maker), patch.object(
        ra, "get_run_by_run_id", AsyncMock(return_value=None)
    ):
        await ra.assert_run_in_org(RUN, ORG_X, redis)  # no raise


@pytest.mark.asyncio
async def test_org_denies_cross_tenant_via_redis_immediately():
    """Foreign owner recorded in Redis status -> 404 immediately (no retry)."""
    redis = _redis(status={"organization_id": ORG_Y})
    sleep = AsyncMock()
    with patch.object(ra, "async_session_maker", _fake_session_maker), patch.object(
        ra, "get_run_by_run_id", AsyncMock(return_value=None)
    ), patch.object(ra.asyncio, "sleep", sleep):
        with pytest.raises(HTTPException) as ei:
            await ra.assert_run_in_org(RUN, ORG_X, redis)
    assert ei.value.status_code == 404
    sleep.assert_not_called()  # known-foreign short-circuits the retry loop


@pytest.mark.asyncio
async def test_org_denies_when_ownership_unknown_after_retries():
    """Neither DB nor Redis knows the run -> deny after the bounded retry."""
    redis = _redis(status=None)
    sleep = AsyncMock()
    with patch.object(ra, "async_session_maker", _fake_session_maker), patch.object(
        ra, "get_run_by_run_id", AsyncMock(return_value=None)
    ), patch.object(ra.asyncio, "sleep", sleep):
        with pytest.raises(HTTPException) as ei:
            await ra.assert_run_in_org(RUN, ORG_X, redis)
    assert ei.value.status_code == 404
    # Retried the full budget (attempts - 1 inter-poll sleeps) before denying.
    assert sleep.await_count == ra.RUN_OWNERSHIP_RETRY_ATTEMPTS - 1


@pytest.mark.asyncio
async def test_org_allows_after_race_resolves_midway():
    """Just-started race: first polls empty, a later poll sees the Redis org."""
    redis = MagicMock()
    redis.get_status = AsyncMock(
        side_effect=[None, None, {"organization_id": ORG_X}]
    )
    with patch.object(ra, "async_session_maker", _fake_session_maker), patch.object(
        ra, "get_run_by_run_id", AsyncMock(return_value=None)
    ), patch.object(ra.asyncio, "sleep", AsyncMock()):
        await ra.assert_run_in_org(RUN, ORG_X, redis)  # no raise
    assert redis.get_status.await_count == 3


@pytest.mark.asyncio
async def test_org_denies_when_no_caller_org():
    """A caller not acting within an org cannot own any run -> 404."""
    redis = _redis(status=None)
    with pytest.raises(HTTPException) as ei:
        await ra.assert_run_in_org(RUN, None, redis)
    assert ei.value.status_code == 404


# ───────────────────────── assert_run_in_chat ─────────────────────────


@pytest.mark.asyncio
async def test_chat_allows_when_running_id_matches():
    """Live/interrupted run: chat.running_id == run_id -> allow, no Redis."""
    redis = _redis(status=None)
    await ra.assert_run_in_chat(
        RUN, chat_id=CHAT_X, running_id=RUN, organization_id=ORG_X,
        redis_service=redis,
    )
    redis.get_status.assert_not_called()


@pytest.mark.asyncio
async def test_chat_allows_via_redis_thread_when_finished():
    """Finished run (running_id cleared): status.thread_id == chat -> allow."""
    redis = _redis(status={"thread_id": CHAT_X, "organization_id": ORG_X})
    await ra.assert_run_in_chat(
        RUN, chat_id=CHAT_X, running_id=None, organization_id=ORG_X,
        redis_service=redis,
    )


@pytest.mark.asyncio
async def test_chat_denies_foreign_run():
    """run_id bound to another chat in a foreign org -> 404."""
    redis = _redis(status={"thread_id": str(uuid.uuid4()), "organization_id": ORG_Y})
    with pytest.raises(HTTPException) as ei:
        await ra.assert_run_in_chat(
            RUN, chat_id=CHAT_X, running_id=str(uuid.uuid4()),
            organization_id=ORG_X, redis_service=redis,
        )
    assert ei.value.status_code == 404


@pytest.mark.asyncio
async def test_chat_denies_when_status_absent_and_not_current():
    """No running_id match and no Redis status -> deny (no fail-open)."""
    redis = _redis(status=None)
    with pytest.raises(HTTPException) as ei:
        await ra.assert_run_in_chat(
            RUN, chat_id=CHAT_X, running_id=None, organization_id=ORG_X,
            redis_service=redis,
        )
    assert ei.value.status_code == 404


@pytest.mark.asyncio
async def test_chat_denies_cross_chat_same_org():
    """A run from a DIFFERENT chat in the SAME org -> still 404 (run must bind
    to THIS chat, not just the caller's org)."""
    other_chat = str(uuid.uuid4())
    redis = _redis(status={"thread_id": other_chat, "organization_id": ORG_X})
    with pytest.raises(HTTPException) as ei:
        await ra.assert_run_in_chat(
            RUN, chat_id=CHAT_X, running_id=None, organization_id=ORG_X,
            redis_service=redis,
        )
    assert ei.value.status_code == 404


# ───────────────────────── assert_thread_in_org ─────────────────────────


@pytest.mark.asyncio
async def test_thread_allows_when_org_owns_a_run_on_thread():
    """An org-scoped workflow_runs row on the thread -> allow."""
    with patch.object(ra, "async_session_maker", _fake_session_maker), patch.object(
        ra, "run_exists_for_thread", AsyncMock(return_value=True)
    ):
        await ra.assert_thread_in_org(str(uuid.uuid4()), ORG_X)  # no raise


@pytest.mark.asyncio
async def test_thread_denies_when_no_owned_run_after_retries():
    """No org-owned run on the thread -> deny after the bounded retry."""
    sleep = AsyncMock()
    with patch.object(ra, "async_session_maker", _fake_session_maker), patch.object(
        ra, "run_exists_for_thread", AsyncMock(return_value=False)
    ), patch.object(ra.asyncio, "sleep", sleep):
        with pytest.raises(HTTPException) as ei:
            await ra.assert_thread_in_org(str(uuid.uuid4()), ORG_X)
    assert ei.value.status_code == 404
    assert sleep.await_count == ra.RUN_OWNERSHIP_RETRY_ATTEMPTS - 1


@pytest.mark.asyncio
async def test_thread_denies_when_no_caller_org():
    with pytest.raises(HTTPException) as ei:
        await ra.assert_thread_in_org(str(uuid.uuid4()), None)
    assert ei.value.status_code == 404
