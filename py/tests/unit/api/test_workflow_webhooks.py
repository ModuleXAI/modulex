"""Public ingress: an inbound call starts a run.

The only unauthenticated surface that can spend an organization's credits, so these tests are about
a hostile caller rather than a happy path. The two that matter most:

  * **the endpoint must not be an oracle.** Every rejection that could distinguish "this token does
    not exist" from "it exists but you got something else wrong" returns the same status and body.
    Otherwise you try tokens, watch for the reply that differs, and you have found a live one
    without ever guessing a signature.
  * **the body is measured before it is buffered.** `await request.body()` lets the caller decide
    how much memory we allocate, and a declared Content-Length is a claim, not a fact.

Signature verification is deliberately AFTER the rate limit: HMAC over a megabyte is real work, and
an attacker who can make us do it for free has cheap amplification.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.routing import iter_route_contexts

from app.api import workflow_webhooks as hooks
from app.models.workflow_webhook import WorkflowWebhookTrigger, new_secret, new_token

TOKEN = "tok_" + "a" * 40
SECRET = "s" * 64


# --------------------------------------------------------------------------- token quality

def test_a_token_is_long_enough_not_to_be_enumerated():
    """It is the only thing between the public internet and a run, and this system has absorbed
    ~26K hostile requests in twenty hours before."""
    token = new_token()
    assert len(token) >= 40
    assert len(set(new_token() for _ in range(50))) == 50


def test_the_signing_secret_is_separate_from_the_token():
    """A token leaks from a browser history or a proxy log far more easily than a secret does. If
    they were the same value, that leak would also let the finder forge signed calls."""
    assert new_secret() != new_token()
    assert len(new_secret()) >= 64


# --------------------------------------------------------------------------- signature

def _sign(body: bytes, secret: str = SECRET) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_a_correct_signature_verifies():
    body = b'{"a":1}'
    assert hooks._verify_signature(SECRET, body, _sign(body)) is True


def test_a_signature_over_different_bytes_fails():
    assert hooks._verify_signature(SECRET, b'{"a":1}', _sign(b'{"a":2}')) is False


def test_a_missing_signature_fails_rather_than_being_skipped():
    assert hooks._verify_signature(SECRET, b"x", None) is False
    assert hooks._verify_signature(SECRET, b"x", "") is False


def test_a_scheme_prefixed_signature_is_accepted():
    """Several senders prefix the scheme. Rejecting it would be a compatibility bug dressed up as
    strictness."""
    body = b'{"a":1}'
    assert hooks._verify_signature(SECRET, body, f"sha256={_sign(body)}") is True


def test_the_signature_is_computed_over_the_raw_bytes():
    """Re-serialising JSON changes whitespace and key order, so a signature checked against a
    re-encoded body verifies nothing about what the sender actually sent."""
    original = b'{"b": 2,   "a": 1}'
    reserialised = json.dumps(json.loads(original)).encode()

    assert original != reserialised
    assert hooks._verify_signature(SECRET, original, _sign(original)) is True
    assert hooks._verify_signature(SECRET, reserialised, _sign(original)) is False


def test_comparison_is_constant_time():
    """A byte-by-byte comparison leaks the correct prefix through timing, which turns forging a
    signature into a linear search instead of an impossible one."""
    import inspect

    assert "compare_digest" in inspect.getsource(hooks._verify_signature)


# --------------------------------------------------------------------------- body cap

class _Request:
    def __init__(self, chunks, headers=None, method="POST"):
        self._chunks = chunks
        self.headers = headers or {}
        self.method = method
        self.query_params = {}

    async def stream(self):
        for chunk in self._chunks:
            yield chunk


@pytest.mark.asyncio
async def test_a_body_within_the_cap_is_read():
    body = await hooks._read_capped_body(_Request([b"hello"]), 1024)
    assert body == b"hello"


@pytest.mark.asyncio
async def test_an_oversized_body_is_refused_rather_than_truncated():
    """Truncating would hand the workflow a payload the sender never sent, and a signature over the
    full body would then never verify — a confusing failure instead of a clear one."""
    assert await hooks._read_capped_body(_Request([b"x" * 100]), 10) is None


@pytest.mark.asyncio
async def test_a_lying_content_length_does_not_get_past_the_cap():
    """The header is a claim. Counting only it would let a caller declare 1 byte and send a
    gigabyte."""
    request = _Request([b"x" * 5000], headers={"content-length": "5"})
    assert await hooks._read_capped_body(request, 1000) is None


@pytest.mark.asyncio
async def test_an_honest_oversized_content_length_is_refused_without_reading_anything():
    """The cheap rejection: refusing on the header costs nothing, and reading first is how a
    declared 500MB upload becomes 500MB of our memory."""
    consumed = []

    class _Counting(_Request):
        async def stream(self):
            consumed.append(True)
            yield b"x"

    request = _Counting([], headers={"content-length": "999999999"})
    assert await hooks._read_capped_body(request, 1000) is None
    assert consumed == []


# --------------------------------------------------------------------------- the oracle

def _registration(**overrides):
    row = WorkflowWebhookTrigger(
        organization_id=uuid.uuid4(),
        workflow_id=uuid.uuid4(),
        trigger_node_id="t1",
        token=TOKEN,
        secret_encrypted="enc",
        is_active=True,
    )
    row.call_count = 0
    row.rejected_count = 0
    for key, value in overrides.items():
        setattr(row, key, value)
    return row


def _session(rows):
    """A session whose successive scalar lookups return the given rows."""
    session = MagicMock()
    results = []
    for row in rows:
        result = MagicMock()
        result.scalar_one_or_none.return_value = row
        results.append(result)
    session.execute = AsyncMock(side_effect=results)
    session.commit = AsyncMock()
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=False)
    return session


async def _call(rows, *, body=b"{}", headers=None, method="POST"):
    session = _session(rows)
    with patch.object(hooks, "async_session_maker", lambda: session):
        return await hooks.receive_webhook(
            token=TOKEN,
            request=_Request([body], headers=headers or {}, method=method),
            background_tasks=SimpleNamespace(add_task=lambda *a, **k: None),
            signature=None,
        )


@pytest.mark.asyncio
async def test_an_unknown_token_is_not_found():
    response = await _call([None])
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_a_workflow_with_no_live_deployment_answers_identically():
    """Any difference here is an oracle: probe tokens, watch for the reply that changes, and you
    have found a live one."""
    unknown = await _call([None])
    undeployed = await _call([
        _registration(),
        SimpleNamespace(id=uuid.uuid4(), live_deployment_id=None),
    ])

    assert undeployed.status_code == unknown.status_code
    assert undeployed.body == unknown.body


@pytest.mark.asyncio
async def test_a_missing_workflow_answers_identically():
    unknown = await _call([None])
    missing = await _call([_registration(), None])

    assert missing.status_code == unknown.status_code
    assert missing.body == unknown.body


@pytest.mark.asyncio
async def test_a_revoked_registration_is_never_resolved():
    """Deactivation is the revocation mechanism, so it has to be part of the lookup rather than a
    check afterwards that somebody could forget."""
    import inspect

    source = inspect.getsource(hooks.receive_webhook)
    assert "is_active.is_(True)" in source


# --------------------------------------------------------------------------- method

@pytest.mark.asyncio
async def test_get_is_not_routed_at_all():
    """A run is not idempotent, and a URL that fires one on GET will eventually be fired by a link
    checker, a preview fetcher or a browser prefetch."""
    from app.main import app

    methods = set()
    for route in iter_route_contexts(app.routes):
        if getattr(route, "path", "") == "/webhooks/{token}":
            methods |= set(route.methods or ())

    assert "GET" not in methods
    assert "POST" in methods


# --------------------------------------------------------------------------- ordering

def test_the_rate_limit_runs_before_signature_verification():
    """HMAC over a megabyte is real work. Verifying first would let an attacker with no valid
    signature make us do it as fast as they can send."""
    import inspect

    source = inspect.getsource(hooks.receive_webhook)
    assert source.index("_within_rate_limit") < source.index("_verify_signature")


def test_the_body_is_capped_before_the_rate_limit_and_before_hmac():
    import inspect

    source = inspect.getsource(hooks.receive_webhook)
    assert source.index("_read_capped_body") < source.index("_within_rate_limit")


# --------------------------------------------------------------------------- the event

def test_the_event_carries_the_body_headers_and_query():
    event = hooks._parse_event(
        _Request([], headers={"x-a": "1"}), b'{"hello":"world"}'
    )
    assert event["body"] == {"hello": "world"}
    assert event["headers"] == {"x-a": "1"}
    assert event["method"] == "POST"


def test_a_non_json_body_is_carried_as_text_rather_than_rejected():
    """Plenty of senders post form data or plain text, and refusing them would be a policy this
    endpoint has no reason to hold."""
    event = hooks._parse_event(_Request([]), b"name=value&x=1")
    assert event["body"] == "name=value&x=1"


def test_an_empty_body_is_allowed():
    assert hooks._parse_event(_Request([]), b"")["body"] is None


# --------------------------------------------------------------------------- management

def test_the_public_and_authenticated_halves_are_separate_routers():
    """Sharing a prefix with an unauthenticated endpoint is how an auth dependency gets dropped by
    accident. The management routes live under /workflows, where everything is already gated."""
    assert hooks.router.prefix == "/webhooks"
    assert hooks.management_router.prefix == "/workflows"


def test_reading_a_webhook_url_requires_an_organization_admin():
    """The secret is returned in full — it has to be, or the sender cannot compute an HMAC. That
    exposes no authority an org admin lacks, and it is exactly why this is admin-gated rather than
    merely authenticated."""
    import inspect

    from app.core.auth import organization_admin_required

    signature = inspect.signature(hooks.list_webhook_triggers)
    dependency = signature.parameters["user"].default
    assert dependency.dependency is organization_admin_required


def test_rotation_requires_an_organization_admin():
    import inspect

    from app.core.auth import organization_admin_required

    signature = inspect.signature(hooks.rotate_webhook_trigger)
    assert signature.parameters["user"].default.dependency is organization_admin_required


def test_the_url_is_built_from_the_request_origin():
    """Rather than from a configured base, so the console and the webhook cannot drift apart across
    environments the way a per-environment setting eventually does."""
    request = SimpleNamespace(base_url="https://api.example.com/", headers={})
    assert hooks.webhook_url(request, "tok123") == "https://api.example.com/webhooks/tok123"


def test_an_explicit_public_base_overrides_the_request_origin(monkeypatch):
    monkeypatch.setenv("WEBHOOK_PUBLIC_BASE", "https://hooks.example.com")
    request = SimpleNamespace(base_url="https://internal.local/", headers={})
    assert hooks.webhook_url(request, "t") == "https://hooks.example.com/webhooks/t"


def test_rotation_changes_the_token_and_the_secret_together():
    """Rotating only the token would leave a leaked secret able to sign for the new URL the moment
    anyone learned it."""
    import inspect

    source = inspect.getsource(hooks.rotate_webhook_trigger)
    assert "row.token = new_token()" in source
    assert "row.secret_encrypted = encrypt_oauth_provider_value(secret)" in source


def test_rotation_is_logged_as_a_breaking_action():
    """It rejects every existing sender. That is the intent, and it must be visible afterwards when
    somebody asks why an integration stopped."""
    import inspect

    source = inspect.getsource(hooks.rotate_webhook_trigger)
    assert "logger.warning" in source


def test_revoked_registrations_are_still_listed():
    """A revoked webhook that vanishes looks identical to one that never existed, and the first
    question after "why did my integration stop" is "was it ever there"."""
    import inspect

    source = inspect.getsource(hooks.list_webhook_triggers)
    # No is_active filter on the listing query.
    assert "is_active.is_(True)" not in source
    assert '"is_active": row.is_active' in source
