"""Unit tests for _classify_provider_error (B2) — the generic-handler exception
-> (error_code, user_message) mapper that lets the FE distinguish transient,
retryable provider errors from real failures.

The isinstance ladder is LOAD-BEARING: openai.APITimeoutError is a SUBCLASS of
openai.APIConnectionError, so it must be checked first or a timeout would be
miscoded as upstream_unavailable. This test pins that ordering plus every branch.
"""
from __future__ import annotations

import httpx
import openai

from app.services.composer.composer_executor_service import _classify_provider_error


def _req() -> httpx.Request:
    return httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")


def test_subclass_ordering_invariant_holds():
    # If this ever flips, the classifier's branch order must be revisited.
    assert issubclass(openai.APITimeoutError, openai.APIConnectionError)


def test_rate_limit_maps_to_rate_limited():
    exc = openai.RateLimitError("busy", response=httpx.Response(429, request=_req()), body=None)
    code, msg = _classify_provider_error(exc)
    assert code == "rate_limited"
    assert "busy" in msg.lower() or "try again" in msg.lower()


def test_timeout_maps_to_upstream_timeout_not_unavailable():
    # The load-bearing case: APITimeoutError must NOT fall through to its
    # APIConnectionError superclass branch.
    exc = openai.APITimeoutError(request=_req())
    code, _ = _classify_provider_error(exc)
    assert code == "upstream_timeout"


def test_internal_server_error_maps_to_upstream_unavailable():
    exc = openai.InternalServerError("oops", response=httpx.Response(500, request=_req()), body=None)
    code, _ = _classify_provider_error(exc)
    assert code == "upstream_unavailable"


def test_connection_error_maps_to_upstream_unavailable():
    exc = openai.APIConnectionError(message="conn reset", request=_req())
    code, _ = _classify_provider_error(exc)
    assert code == "upstream_unavailable"


def test_openrouter_provider_error_body_maps_to_upstream_unavailable():
    for text in [
        "Provider returned error",
        "No instances available",
        "model is Overloaded",
        "temporarily rate-limited upstream",
    ]:
        code, _ = _classify_provider_error(ValueError(text))
        assert code == "upstream_unavailable", text


def test_unknown_error_falls_back_to_internal():
    code, msg = _classify_provider_error(ValueError("boom"))
    assert code == "internal"
    # internal routes through _user_safe_error -> the generic safe message
    assert "something went wrong" in msg.lower()


def test_internal_fallback_preserves_user_safe_tailoring():
    # The fallback delegates to _user_safe_error, which has a tailored message for
    # concurrent HITL interrupts — that tailoring must survive classification.
    code, msg = _classify_provider_error(RuntimeError("multiple pending interrupts"))
    assert code == "internal"
    assert "one action at a time" in msg.lower()
