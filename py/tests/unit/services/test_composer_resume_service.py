"""Tests for composer_resume_service helpers (Phase 0)."""
from unittest.mock import AsyncMock

import pytest

from app.services.composer.composer_resume_service import (
    ResumeGuardResult,
    check_resume_authorization,
)


@pytest.mark.asyncio
async def test_check_resume_authorization_ok():
    """Correct request_id + correct user -> AUTHORIZED."""
    redis_mock = AsyncMock()
    redis_mock.get_composer_pending_request.return_value = {
        "request_id": "req-1",
        "triggered_by_user_id": "user-A",
        "kind": "single_choice",
    }

    result = await check_resume_authorization(
        redis_service=redis_mock,
        chat_id="chat-1",
        request_id="req-1",
        user_id="user-A",
    )
    assert result == ResumeGuardResult.AUTHORIZED


@pytest.mark.asyncio
async def test_check_resume_authorization_no_pending():
    """No pending state -> REQUEST_NOT_FOUND."""
    redis_mock = AsyncMock()
    redis_mock.get_composer_pending_request.return_value = None

    result = await check_resume_authorization(
        redis_service=redis_mock,
        chat_id="chat-1",
        request_id="req-1",
        user_id="user-A",
    )
    assert result == ResumeGuardResult.REQUEST_NOT_FOUND


@pytest.mark.asyncio
async def test_check_resume_authorization_request_id_mismatch():
    """Wrong request_id -> REQUEST_NOT_FOUND (already answered or stale)."""
    redis_mock = AsyncMock()
    redis_mock.get_composer_pending_request.return_value = {
        "request_id": "req-real",
        "triggered_by_user_id": "user-A",
        "kind": "yes_no",
    }
    result = await check_resume_authorization(
        redis_service=redis_mock,
        chat_id="chat-1",
        request_id="req-wrong",
        user_id="user-A",
    )
    assert result == ResumeGuardResult.REQUEST_NOT_FOUND


@pytest.mark.asyncio
async def test_check_resume_authorization_wrong_user():
    """Correct request_id but different user -> FORBIDDEN."""
    redis_mock = AsyncMock()
    redis_mock.get_composer_pending_request.return_value = {
        "request_id": "req-1",
        "triggered_by_user_id": "user-A",
        "kind": "yes_no",
    }
    result = await check_resume_authorization(
        redis_service=redis_mock,
        chat_id="chat-1",
        request_id="req-1",
        user_id="user-B",
    )
    assert result == ResumeGuardResult.FORBIDDEN
