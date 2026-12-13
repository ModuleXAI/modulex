"""Unit tests for the /composer/chat/{cid}/resume credential preflight.

Phase 1c smoke fix Bug 3: form-based credential flows (api_key,
bearer_token, etc.) only validated the credential FE-side; the
backend's /resume endpoint accepted a CredentialAddedResponse
verbatim. A mistyped API key would land here as "added" and the
agent would build a workflow on a broken credential.

This file exercises the new `_preflight_credential_or_swap` helper
in api/composer.py that symmetric-ifies the form-based path with
the OAuth callback's existing test_credential preflight.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.api.composer import _preflight_credential_or_swap


# ────────────────────── no-op cases ──────────────────────


@pytest.mark.asyncio
async def test_preflight_returns_payload_as_is_when_no_credential_id():
    """Malformed CredentialAddedResponse without credential_id →
    no test attempted; existing payload returned untouched. The
    executor-side validation catches the malformed shape later."""
    db = AsyncMock()
    payload = {
        "kind": "credential_added",
        "integration_name": "openai",
        "auth_type": "api_key",
        # credential_id missing
    }
    result = await _preflight_credential_or_swap(
        resume_value=payload,
        db=db,
        organization_id="org-1",
        composer_chat_id="chat-1",
    )
    assert result is payload  # same reference returned


@pytest.mark.asyncio
async def test_preflight_returns_payload_when_credential_is_valid():
    """test_credential returns is_valid=True → payload returned
    untouched. Covers both real-test path (test_method='http') and
    no-test-endpoint path (test_method='basic', also is_valid=True)."""
    db = AsyncMock()
    payload = {
        "kind": "credential_added",
        "credential_id": "11111111-2222-3333-4444-555555555555",
        "integration_name": "openai",
        "auth_type": "api_key",
    }
    fake_service = MagicMock()
    fake_service.test_credential = AsyncMock(
        return_value={
            "credential_id": payload["credential_id"],
            "is_valid": True,
            "message": "Credential data retrieved successfully (no test endpoint defined for openai api_key)",
            "test_method": "basic",
        }
    )
    with patch(
        "app.services.credential_service.CredentialService",
        MagicMock(return_value=fake_service),
    ):
        result = await _preflight_credential_or_swap(
            resume_value=payload,
            db=db,
            organization_id="org-1",
            composer_chat_id="chat-1",
        )
    assert result == payload
    fake_service.test_credential.assert_awaited_once()


# ────────────────────── swap cases ──────────────────────


@pytest.mark.asyncio
async def test_preflight_swaps_to_failed_when_credential_invalid():
    """test_credential returns is_valid=False → payload swapped to
    CredentialFailedResponse with error_code='invalid_credentials'.
    The agent sees a structured failure instead of committing to a
    broken credential."""
    db = AsyncMock()
    payload = {
        "kind": "credential_added",
        "credential_id": "11111111-2222-3333-4444-555555555555",
        "integration_name": "openai",
        "auth_type": "api_key",
    }
    fake_service = MagicMock()
    fake_service.test_credential = AsyncMock(
        return_value={
            "credential_id": payload["credential_id"],
            "is_valid": False,
            "message": "Invalid API key",
            "test_method": "http",
        }
    )
    with patch(
        "app.services.credential_service.CredentialService",
        MagicMock(return_value=fake_service),
    ):
        result = await _preflight_credential_or_swap(
            resume_value=payload,
            db=db,
            organization_id="org-1",
            composer_chat_id="chat-1",
        )

    assert result["kind"] == "credential_failed"
    assert result["integration_name"] == "openai"
    assert result["auth_type"] == "api_key"
    assert result["error_code"] == "invalid_credentials"
    assert result["error_message"] == "Invalid API key"
    assert result["retryable"] is True
    assert result["provider_details"] is None


@pytest.mark.asyncio
async def test_preflight_swaps_to_failed_when_test_raises():
    """test_credential raises (network blip, integration loader
    error, etc.) → payload swapped to CredentialFailedResponse with
    a descriptive error_message. /resume never 500s on a transient
    test failure."""
    db = AsyncMock()
    payload = {
        "kind": "credential_added",
        "credential_id": "11111111-2222-3333-4444-555555555555",
        "integration_name": "slack",
        "auth_type": "bearer_token",
    }
    fake_service = MagicMock()
    fake_service.test_credential = AsyncMock(
        side_effect=RuntimeError("integration loader is offline")
    )
    with patch(
        "app.services.credential_service.CredentialService",
        MagicMock(return_value=fake_service),
    ):
        result = await _preflight_credential_or_swap(
            resume_value=payload,
            db=db,
            organization_id="org-1",
            composer_chat_id="chat-1",
        )

    assert result["kind"] == "credential_failed"
    assert result["integration_name"] == "slack"
    assert result["auth_type"] == "bearer_token"
    assert result["error_code"] == "invalid_credentials"
    assert "integration loader is offline" in result["error_message"]
    assert result["retryable"] is True


@pytest.mark.asyncio
async def test_preflight_swap_falls_back_to_unknown_when_fields_missing():
    """Defensive: if the original CredentialAddedResponse was missing
    integration_name / auth_type (shouldn't happen due to Pydantic
    validation, but the helper is defensive), the swap fills those
    with 'unknown' rather than raising KeyError."""
    db = AsyncMock()
    payload = {
        "kind": "credential_added",
        "credential_id": "11111111-2222-3333-4444-555555555555",
        # integration_name + auth_type both missing
    }
    fake_service = MagicMock()
    fake_service.test_credential = AsyncMock(
        return_value={"is_valid": False, "message": "nope"}
    )
    with patch(
        "app.services.credential_service.CredentialService",
        MagicMock(return_value=fake_service),
    ):
        result = await _preflight_credential_or_swap(
            resume_value=payload,
            db=db,
            organization_id="org-1",
            composer_chat_id="chat-1",
        )

    assert result["kind"] == "credential_failed"
    assert result["integration_name"] == "unknown"
    assert result["auth_type"] == "unknown"
