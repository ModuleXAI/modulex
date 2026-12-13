"""Unit tests for the OAuth-callback → composer auto-resume helpers
introduced in Phase 1b (`py/app/api/credentials.py`).

These tests verify the helper plumbing (no-op cases, three-layer
guard hand-off, response-shape construction). The full
OAuth-callback → composer-resume lifecycle smoke is covered by the
integration scaffolds (with the same `_INFRA_GAP_REASON` skip as
Phase 0/1a) once test infra lands.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.api import credentials as credentials_module
from app.api.credentials import (
    InitiateOAuth2Request,
    _composer_resume_failed,
    _try_composer_auto_resume,
)


# ────────────────────── InitiateOAuth2Request composer fields ──────────────────────


def test_initiate_request_accepts_composer_linkage():
    req = InitiateOAuth2Request(
        integration_name="slack",
        use_modulex_oauth=True,
        redirect_uri="https://api.modulex.example/credentials/oauth2/callback",
        composer_chat_id="chat-abc",
        composer_request_id="cred-deadbeef1234",
        composer_llm_config={
            "integration_name": "anthropic",
            "provider_id": "anthropic",
            "model_id": "claude-sonnet-4.6",
        },
    )
    assert req.composer_chat_id == "chat-abc"
    assert req.composer_request_id == "cred-deadbeef1234"
    assert req.composer_llm_config["provider_id"] == "anthropic"


def test_initiate_request_defaults_composer_fields_to_none():
    req = InitiateOAuth2Request(
        integration_name="slack",
        use_modulex_oauth=True,
        redirect_uri="https://api.modulex.example/credentials/oauth2/callback",
    )
    assert req.composer_chat_id is None
    assert req.composer_request_id is None
    assert req.composer_llm_config is None


# ────────────────────── _try_composer_auto_resume no-op cases ──────────────────────


@pytest.mark.asyncio
async def test_auto_resume_noop_when_flow_data_none():
    bg = MagicMock()
    bg.add_task = MagicMock()
    await _try_composer_auto_resume(
        bg, None, response={"kind": "credential_added"}
    )
    bg.add_task.assert_not_called()


@pytest.mark.asyncio
async def test_auto_resume_noop_when_no_composer_linkage():
    """Non-composer OAuth flow (no composer_* fields) is a no-op."""
    bg = MagicMock()
    bg.add_task = MagicMock()
    flow_data = {
        "organization_id": "org-1",
        "integration_name": "slack",
    }
    await _try_composer_auto_resume(
        bg, flow_data, response={"kind": "credential_added"}
    )
    bg.add_task.assert_not_called()


@pytest.mark.asyncio
async def test_auto_resume_noop_when_partial_composer_linkage():
    """Defensive: if composer_chat_id is set but llm_config is missing
    (shouldn't happen due to initiate-side validation, but the helper
    is defensive), we log + skip rather than blow up."""
    bg = MagicMock()
    bg.add_task = MagicMock()
    flow_data = {
        "organization_id": "org-1",
        "integration_name": "slack",
        "composer_chat_id": "chat-abc",
        "composer_request_id": "cred-xyz",
        # composer_user_id + composer_llm_config missing
    }
    await _try_composer_auto_resume(
        bg, flow_data, response={"kind": "credential_added"}
    )
    bg.add_task.assert_not_called()


# ────────────────────── _try_composer_auto_resume guard + race paths ──────────────────────


def _full_composer_flow_data() -> dict:
    return {
        "organization_id": "org-1",
        "integration_name": "slack",
        "composer_chat_id": "chat-abc",
        "composer_request_id": "cred-xyz",
        "composer_user_id": "user-1",
        "composer_llm_config": {
            "integration_name": "anthropic",
            "provider_id": "anthropic",
            "model_id": "claude-sonnet-4.6",
        },
    }


@pytest.mark.asyncio
async def test_auto_resume_skips_when_guard_not_authorized():
    """If check_resume_authorization returns anything other than
    AUTHORIZED (e.g., REQUEST_NOT_FOUND when the chat was already
    resumed elsewhere), helper logs + skips."""
    from app.services.composer.composer_resume_service import (
        ResumeGuardResult,
    )

    bg = MagicMock()
    bg.add_task = MagicMock()

    redis_mock = AsyncMock()
    redis_mock.clear_composer_pending_request = AsyncMock(return_value=True)
    with patch(
        "app.services.redis_event_service.get_redis_service",
        AsyncMock(return_value=redis_mock),
    ), patch(
        "app.services.composer.composer_resume_service."
        "check_resume_authorization",
        AsyncMock(return_value=ResumeGuardResult.REQUEST_NOT_FOUND),
    ):
        await _try_composer_auto_resume(
            bg, _full_composer_flow_data(),
            response={"kind": "credential_added"},
        )

    bg.add_task.assert_not_called()
    redis_mock.clear_composer_pending_request.assert_not_called()


@pytest.mark.asyncio
async def test_auto_resume_skips_when_cas_race_lost():
    """If FE-fired resume won the CAS-delete race, our callback's
    CAS attempt returns False and we skip."""
    from app.services.composer.composer_resume_service import (
        ResumeGuardResult,
    )

    bg = MagicMock()
    bg.add_task = MagicMock()

    redis_mock = AsyncMock()
    redis_mock.clear_composer_pending_request = AsyncMock(return_value=False)
    with patch(
        "app.services.redis_event_service.get_redis_service",
        AsyncMock(return_value=redis_mock),
    ), patch(
        "app.services.composer.composer_resume_service."
        "check_resume_authorization",
        AsyncMock(return_value=ResumeGuardResult.AUTHORIZED),
    ):
        await _try_composer_auto_resume(
            bg, _full_composer_flow_data(),
            response={"kind": "credential_added"},
        )

    bg.add_task.assert_not_called()


@pytest.mark.asyncio
async def test_auto_resume_happy_path_schedules_task_and_signals_runid_swap():
    """All guards pass → background task scheduled with the right
    args (composer_chat_id, request_id, resume_value, llm_config),
    AND a `run_resumed` SSE event is published to the OLD run's
    channel BEFORE the new background task starts. The FE listens
    for this event on its existing EventSource and switches over
    to the new run_id."""
    from app.services.composer.composer_resume_service import (
        ResumeGuardResult,
        resume_composer_in_background,
    )

    bg = MagicMock()
    bg.add_task = MagicMock()

    redis_mock = AsyncMock()
    redis_mock.clear_composer_pending_request = AsyncMock(return_value=True)
    redis_mock.publish_event = AsyncMock(return_value=True)

    # Mock the chat-lookup result to return a stable old_run_id so we
    # can assert the publish_event call targets the right channel.
    chat_result = MagicMock()
    chat_result.scalar_one_or_none = MagicMock(
        return_value="old-run-uuid-aaaa"
    )
    db_session = AsyncMock()
    db_session.execute = AsyncMock(return_value=chat_result)
    db_session.__aenter__ = AsyncMock(return_value=db_session)
    db_session.__aexit__ = AsyncMock(return_value=None)

    response = {
        "kind": "credential_added",
        "credential_id": "cred-row-uuid",
        "integration_name": "slack",
        "auth_type": "oauth2",
    }

    # Use a real UUID-shaped chat_id so the helper's `uuid.UUID(...)`
    # cast in the DB lookup doesn't choke. uuid4 → 36-char canonical.
    import uuid as _uuid_mod
    flow_data = _full_composer_flow_data()
    flow_data["composer_chat_id"] = str(_uuid_mod.uuid4())

    with patch(
        "app.services.redis_event_service.get_redis_service",
        AsyncMock(return_value=redis_mock),
    ), patch(
        "app.services.composer.composer_resume_service."
        "check_resume_authorization",
        AsyncMock(return_value=ResumeGuardResult.AUTHORIZED),
    ), patch(
        "app.core.database.async_session_maker",
        MagicMock(return_value=db_session),
    ):
        returned_run_id = await _try_composer_auto_resume(
            bg, flow_data, response=response,
        )

    # Background resume scheduled correctly
    bg.add_task.assert_called_once()
    args, kwargs = bg.add_task.call_args
    assert args[0] is resume_composer_in_background
    assert kwargs["composer_chat_id"] == flow_data["composer_chat_id"]
    assert kwargs["request_id"] == "cred-xyz"
    assert kwargs["resume_value"] == response
    assert kwargs["organization_id"] == "org-1"
    assert kwargs["user_id"] == "user-1"
    assert kwargs["llm_config"]["provider_id"] == "anthropic"
    # CAS-delete attempted
    redis_mock.clear_composer_pending_request.assert_awaited_once_with(
        flow_data["composer_chat_id"], expected_request_id="cred-xyz",
    )
    # run_resumed event published to the OLD run's channel with the
    # new_run_id — the FE side of the resume swap.
    redis_mock.publish_event.assert_awaited_once_with(
        "old-run-uuid-aaaa",
        {"type": "run_resumed", "new_run_id": kwargs["new_run_id"]},
    )
    # Helper returns the scheduled new_run_id (still used by callers
    # that want to log or correlate — no longer threaded into the
    # redirect URL).
    assert returned_run_id == kwargs["new_run_id"]
    assert len(returned_run_id) == 36  # canonical uuid4 string length


@pytest.mark.asyncio
async def test_auto_resume_publish_failure_does_not_block_resume():
    """If the run_resumed publish raises (Redis transient down, etc.),
    the auto-resume itself MUST still proceed — the composer side
    resumes correctly; only the FE SSE swap is degraded."""
    from app.services.composer.composer_resume_service import (
        ResumeGuardResult,
    )

    bg = MagicMock()
    bg.add_task = MagicMock()

    redis_mock = AsyncMock()
    redis_mock.clear_composer_pending_request = AsyncMock(return_value=True)
    redis_mock.publish_event = AsyncMock(
        side_effect=RuntimeError("redis temporarily unavailable")
    )

    chat_result = MagicMock()
    chat_result.scalar_one_or_none = MagicMock(
        return_value="old-run-uuid-aaaa"
    )
    db_session = AsyncMock()
    db_session.execute = AsyncMock(return_value=chat_result)
    db_session.__aenter__ = AsyncMock(return_value=db_session)
    db_session.__aexit__ = AsyncMock(return_value=None)

    import uuid as _uuid_mod
    flow_data = _full_composer_flow_data()
    flow_data["composer_chat_id"] = str(_uuid_mod.uuid4())

    with patch(
        "app.services.redis_event_service.get_redis_service",
        AsyncMock(return_value=redis_mock),
    ), patch(
        "app.services.composer.composer_resume_service."
        "check_resume_authorization",
        AsyncMock(return_value=ResumeGuardResult.AUTHORIZED),
    ), patch(
        "app.core.database.async_session_maker",
        MagicMock(return_value=db_session),
    ):
        result = await _try_composer_auto_resume(
            bg, flow_data, response={"kind": "credential_added"},
        )

    bg.add_task.assert_called_once()
    assert result is not None  # resume still scheduled


@pytest.mark.asyncio
async def test_auto_resume_missing_old_run_id_continues_silently():
    """If the chat row has no `running_id` (deleted, never-started),
    we can't publish the run_resumed signal, but the auto-resume
    itself still proceeds — only the FE-side SSE swap is lost."""
    from app.services.composer.composer_resume_service import (
        ResumeGuardResult,
    )

    bg = MagicMock()
    bg.add_task = MagicMock()

    redis_mock = AsyncMock()
    redis_mock.clear_composer_pending_request = AsyncMock(return_value=True)
    redis_mock.publish_event = AsyncMock(return_value=True)

    chat_result = MagicMock()
    chat_result.scalar_one_or_none = MagicMock(return_value=None)
    db_session = AsyncMock()
    db_session.execute = AsyncMock(return_value=chat_result)
    db_session.__aenter__ = AsyncMock(return_value=db_session)
    db_session.__aexit__ = AsyncMock(return_value=None)

    import uuid as _uuid_mod
    flow_data = _full_composer_flow_data()
    flow_data["composer_chat_id"] = str(_uuid_mod.uuid4())

    with patch(
        "app.services.redis_event_service.get_redis_service",
        AsyncMock(return_value=redis_mock),
    ), patch(
        "app.services.composer.composer_resume_service."
        "check_resume_authorization",
        AsyncMock(return_value=ResumeGuardResult.AUTHORIZED),
    ), patch(
        "app.core.database.async_session_maker",
        MagicMock(return_value=db_session),
    ):
        result = await _try_composer_auto_resume(
            bg, flow_data, response={"kind": "credential_added"},
        )

    bg.add_task.assert_called_once()
    redis_mock.publish_event.assert_not_called()  # no signal sent
    assert result is not None  # resume still scheduled


@pytest.mark.asyncio
async def test_auto_resume_returns_none_on_skip_paths():
    """All three skip paths (no linkage / guard fail / CAS lost)
    must return None so the callback skips adding composer_run_id
    to the redirect URL."""
    from app.services.composer.composer_resume_service import (
        ResumeGuardResult,
    )

    bg = MagicMock()
    bg.add_task = MagicMock()

    # 1) No flow_data → None
    assert (
        await _try_composer_auto_resume(bg, None, response={"k": 1})
        is None
    )

    # 2) flow_data without composer linkage → None
    assert (
        await _try_composer_auto_resume(
            bg,
            {"organization_id": "org-1", "integration_name": "slack"},
            response={"k": 1},
        )
        is None
    )

    # 3) Guard returns non-AUTHORIZED → None
    redis_mock = AsyncMock()
    with patch(
        "app.services.redis_event_service.get_redis_service",
        AsyncMock(return_value=redis_mock),
    ), patch(
        "app.services.composer.composer_resume_service."
        "check_resume_authorization",
        AsyncMock(return_value=ResumeGuardResult.FORBIDDEN),
    ):
        assert (
            await _try_composer_auto_resume(
                bg, _full_composer_flow_data(), response={"k": 1},
            )
            is None
        )

    # 4) CAS lost → None
    redis_mock.clear_composer_pending_request = AsyncMock(return_value=False)
    with patch(
        "app.services.redis_event_service.get_redis_service",
        AsyncMock(return_value=redis_mock),
    ), patch(
        "app.services.composer.composer_resume_service."
        "check_resume_authorization",
        AsyncMock(return_value=ResumeGuardResult.AUTHORIZED),
    ):
        assert (
            await _try_composer_auto_resume(
                bg, _full_composer_flow_data(), response={"k": 1},
            )
            is None
        )


# ────────────────────── _composer_resume_failed shape ──────────────────────


@pytest.mark.asyncio
async def test_composer_resume_failed_builds_correct_response():
    """The convenience wrapper builds a CredentialFailedResponse
    dict with the expected shape, then delegates to
    _try_composer_auto_resume."""
    captured: dict = {}

    async def _capture(bg, flow_data, *, response):
        captured["response"] = response
        captured["flow_data"] = flow_data

    bg = MagicMock()
    with patch.object(
        credentials_module, "_try_composer_auto_resume", _capture,
    ):
        await _composer_resume_failed(
            bg, _full_composer_flow_data(),
            error_code="oauth_denied",
            error_message="User denied consent",
        )

    r = captured["response"]
    assert r["kind"] == "credential_failed"
    assert r["integration_name"] == "slack"
    assert r["auth_type"] == "oauth2"
    assert r["error_code"] == "oauth_denied"
    assert r["error_message"] == "User denied consent"
    assert r["retryable"] is True
    assert r["provider_details"] is None


@pytest.mark.asyncio
async def test_composer_resume_failed_noop_when_no_composer_linkage():
    """No composer_chat_id in flow_data → no auto-resume attempted."""
    called = MagicMock()

    async def _track(bg, flow_data, *, response):
        called(flow_data, response)

    bg = MagicMock()
    with patch.object(
        credentials_module, "_try_composer_auto_resume", _track,
    ):
        await _composer_resume_failed(
            bg,
            {"organization_id": "org-1", "integration_name": "slack"},
            error_code="oauth_denied",
            error_message="x",
        )

    called.assert_not_called()
