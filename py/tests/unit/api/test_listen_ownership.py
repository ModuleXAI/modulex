"""Endpoint-level regression tests for the SSE listen IDOR fix (CWE-639).

A member of org X must get 404 when subscribing to a run owned by org Y, on
ALL THREE listen endpoints — and the cross-tenant cancel must 404 too. Because
the ownership guard runs BEFORE subscribe_to_events, a denied request never
reaches the buffered-history replay (`workflow:run:{run_id}:history`) or the
live pub/sub subscription — both are gated.
"""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.core.auth import AuthResult
from app.api import workflows as workflows_api
from app.api import composer as composer_api
from app.api import assistant as assistant_api
from app.services import run_authorization as ra


def _member_of(org_id: str) -> AuthResult:
    return AuthResult(
        user_id=str(uuid.uuid4()),
        email="x@example.com",
        username="x",
        role="user",
        is_active=True,
        current_organization_id=org_id,
        current_organization_role="member",
    )


class _FakeSessionCtx:
    async def __aenter__(self):
        return MagicMock(name="db")

    async def __aexit__(self, *exc):
        return False


def _fake_session_maker():
    return _FakeSessionCtx()


def _chat(chat_id: str, org_id: str, running_id=None):
    return SimpleNamespace(id=chat_id, organization_id=org_id, running_id=running_id)


# ───────────────────────── /workflows/listen/{run_id} ─────────────────────────


@pytest.mark.asyncio
async def test_workflows_listen_cross_tenant_404():
    org_x, org_y = str(uuid.uuid4()), str(uuid.uuid4())
    victim_run = str(uuid.uuid4())

    redis = MagicMock()
    redis.get_status = AsyncMock(return_value={"organization_id": org_y})  # owned by Y
    redis.subscribe_to_events = MagicMock()  # must NOT be reached

    with patch.object(workflows_api, "get_redis_service", AsyncMock(return_value=redis)), \
         patch.object(ra, "async_session_maker", _fake_session_maker), \
         patch.object(ra, "get_run_by_run_id", AsyncMock(return_value=None)), \
         patch.object(ra.asyncio, "sleep", AsyncMock()):
        with pytest.raises(HTTPException) as ei:
            await workflows_api.listen_to_workflow(victim_run, user=_member_of(org_x))

    assert ei.value.status_code == 404
    redis.subscribe_to_events.assert_not_called()  # history replay + live both gated


@pytest.mark.asyncio
async def test_workflows_listen_same_org_streams():
    """Legit usage is unaffected: an owned run still returns the SSE stream."""
    org_x = str(uuid.uuid4())
    own_run = str(uuid.uuid4())
    redis = MagicMock()
    redis.get_status = AsyncMock(return_value=None)
    with patch.object(workflows_api, "get_redis_service", AsyncMock(return_value=redis)), \
         patch.object(ra, "async_session_maker", _fake_session_maker), \
         patch.object(ra, "get_run_by_run_id",
                      AsyncMock(return_value={"run_id": own_run, "organization_id": org_x})):
        resp = await workflows_api.listen_to_workflow(own_run, user=_member_of(org_x))
    assert resp.media_type == "text/event-stream"


# ───────────────────────── /workflows/cancel/{run_id} ─────────────────────────


@pytest.mark.asyncio
async def test_workflows_cancel_cross_tenant_404_no_flag():
    """Cross-tenant cancel returns a consistent 404 (not the old 403) and
    never sets the cancel flag (no cross-tenant DoS)."""
    org_x, org_y = str(uuid.uuid4()), str(uuid.uuid4())
    victim_run = str(uuid.uuid4())
    redis = MagicMock()
    redis.get_status = AsyncMock(return_value={"organization_id": org_y, "status": "running"})
    redis.set_cancel_flag = AsyncMock()
    with patch.object(workflows_api, "get_redis_service", AsyncMock(return_value=redis)), \
         patch.object(ra, "async_session_maker", _fake_session_maker), \
         patch.object(ra, "get_run_by_run_id", AsyncMock(return_value=None)), \
         patch.object(ra.asyncio, "sleep", AsyncMock()):
        with pytest.raises(HTTPException) as ei:
            await workflows_api.cancel_workflow(victim_run, cancel_request=None, user=_member_of(org_x))
    assert ei.value.status_code == 404
    redis.set_cancel_flag.assert_not_called()


# ───────────────────── composer / assistant listen ─────────────────────


@pytest.mark.asyncio
async def test_composer_listen_cross_tenant_404():
    """Caller owns a valid composer chat in org X but passes a run_id whose
    Redis status binds it to a foreign chat/org -> 404."""
    org_x, org_y = str(uuid.uuid4()), str(uuid.uuid4())
    my_chat = str(uuid.uuid4())
    victim_run = str(uuid.uuid4())

    redis = MagicMock()
    redis.get_status = AsyncMock(
        return_value={"thread_id": str(uuid.uuid4()), "organization_id": org_y}
    )
    redis.subscribe_to_events = MagicMock()

    with patch.object(composer_api, "async_session_maker", _fake_session_maker), \
         patch.object(composer_api.ComposerService, "get_composer_chat",
                      AsyncMock(return_value=_chat(my_chat, org_x, running_id=str(uuid.uuid4())))), \
         patch.object(composer_api, "get_redis_service", AsyncMock(return_value=redis)):
        with pytest.raises(HTTPException) as ei:
            await composer_api.listen_composer_events(my_chat, victim_run, user=_member_of(org_x))
    assert ei.value.status_code == 404
    redis.subscribe_to_events.assert_not_called()


@pytest.mark.asyncio
async def test_assistant_listen_cross_tenant_404():
    org_x, org_y = str(uuid.uuid4()), str(uuid.uuid4())
    my_chat = str(uuid.uuid4())
    victim_run = str(uuid.uuid4())

    redis = MagicMock()
    redis.get_status = AsyncMock(
        return_value={"thread_id": str(uuid.uuid4()), "organization_id": org_y}
    )
    redis.subscribe_to_events = MagicMock()

    with patch.object(assistant_api, "async_session_maker", _fake_session_maker), \
         patch.object(assistant_api.ComposerService, "get_composer_chat",
                      AsyncMock(return_value=_chat(my_chat, org_x, running_id=str(uuid.uuid4())))), \
         patch.object(assistant_api, "get_redis_service", AsyncMock(return_value=redis)):
        with pytest.raises(HTTPException) as ei:
            await assistant_api.listen_assistant_events(my_chat, victim_run, user=_member_of(org_x))
    assert ei.value.status_code == 404
    redis.subscribe_to_events.assert_not_called()


@pytest.mark.asyncio
async def test_composer_listen_same_chat_streams():
    """Legit: run_id is the chat's current run (running_id) -> streams (no 404)."""
    org_x = str(uuid.uuid4())
    my_chat = str(uuid.uuid4())
    run = str(uuid.uuid4())
    redis = MagicMock()
    redis.get_status = AsyncMock(return_value=None)
    redis.subscribe_to_events = MagicMock()
    with patch.object(composer_api, "async_session_maker", _fake_session_maker), \
         patch.object(composer_api.ComposerService, "get_composer_chat",
                      AsyncMock(return_value=_chat(my_chat, org_x, running_id=run))), \
         patch.object(composer_api, "get_redis_service", AsyncMock(return_value=redis)):
        resp = await composer_api.listen_composer_events(my_chat, run, user=_member_of(org_x))
    assert resp.media_type == "text/event-stream"


# ───────────────── /workflows/state/{thread_id} (Task B clear-cut) ─────────────────


@pytest.mark.asyncio
async def test_workflows_state_cross_tenant_404_no_checkpoint_read():
    """A foreign thread_id is rejected BEFORE the checkpoint (full state) is read."""
    org_x = str(uuid.uuid4())
    victim_thread = str(uuid.uuid4())
    get_ckpt = AsyncMock()
    with patch.object(ra, "async_session_maker", _fake_session_maker), \
         patch.object(ra, "run_exists_for_thread", AsyncMock(return_value=False)), \
         patch.object(ra.asyncio, "sleep", AsyncMock()), \
         patch("app.services.checkpointer_service.get_checkpointer", get_ckpt):
        with pytest.raises(HTTPException) as ei:
            await workflows_api.get_workflow_state(victim_thread, user=_member_of(org_x), db=MagicMock())
    assert ei.value.status_code == 404
    get_ckpt.assert_not_called()  # never read another tenant's checkpoint state


@pytest.mark.asyncio
async def test_workflows_state_same_org_reaches_checkpoint():
    """An owned thread passes the guard and proceeds to the checkpoint read."""
    org_x = str(uuid.uuid4())
    own_thread = str(uuid.uuid4())
    checkpointer = MagicMock()
    checkpointer.aget_tuple = AsyncMock(return_value=None)  # absent -> 'No checkpoint found' 404
    get_ckpt = AsyncMock(return_value=checkpointer)
    with patch.object(ra, "async_session_maker", _fake_session_maker), \
         patch.object(ra, "run_exists_for_thread", AsyncMock(return_value=True)), \
         patch("app.services.checkpointer_service.get_checkpointer", get_ckpt):
        with pytest.raises(HTTPException) as ei:
            await workflows_api.get_workflow_state(own_thread, user=_member_of(org_x), db=MagicMock())
    get_ckpt.assert_awaited_once()  # guard allowed -> checkpoint read reached
    assert ei.value.status_code == 404
    assert "checkpoint" in str(ei.value.detail).lower()


# ───────────────── /workflows/resume/{thread_id} (Task B clear-cut) ─────────────────


@pytest.mark.asyncio
async def test_workflows_resume_cross_tenant_404_no_background_task():
    """A foreign thread_id is rejected FIRST — no workflow load, no resume task."""
    org_x = str(uuid.uuid4())
    victim_thread = str(uuid.uuid4())
    bg = MagicMock()
    bg.add_task = MagicMock()
    with patch.object(
        workflows_api, "assert_thread_in_org",
        AsyncMock(side_effect=HTTPException(status_code=404, detail="Workflow state not found")),
    ):
        with pytest.raises(HTTPException) as ei:
            await workflows_api.resume_workflow(victim_thread, {}, bg, user=_member_of(org_x), db=MagicMock())
    assert ei.value.status_code == 404
    bg.add_task.assert_not_called()
