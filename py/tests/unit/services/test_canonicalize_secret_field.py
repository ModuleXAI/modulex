"""Tests for credential_service.canonicalize_secret_field.

The helper maps an auth_schema's SECRET field (the setup_environment_variable
flagged ``sensitive``) onto the canonical credential key — ``api_key`` for an
api_key schema, ``token`` + ``bearer_token`` for a bearer schema — regardless
of how the field is spelled. The FE keys auth_data by the schema field name
verbatim (brief 2026-06-01); api_key fields strip to ``api_key`` by convention,
but bearer secrets (``SENTRY_AUTH_TOKEN`` / ``SLACK_BOT_TOKEN`` / ``*_API_TOKEN``
/ ``*_ACCESS_TOKEN``) strip to ``auth_token``/``bot_token``/… — never ``token``.
This helper is the single rule shared by the create dispatch and the test path
so both agree.
"""
from app.services.credential_service import canonicalize_secret_field

_SENTRY_BEARER = {
    "auth_type": "bearer_token",
    "setup_environment_variables": [
        {"name": "SENTRY_AUTH_TOKEN", "required": True, "sensitive": True},
        {"name": "SENTRY_BASE_URL", "required": True, "sensitive": False},
    ],
}
_SLACK_BEARER = {
    "auth_type": "bearer_token",
    "setup_environment_variables": [
        {"name": "SLACK_BOT_TOKEN", "required": True, "sensitive": True},
    ],
}
_ELEVENLABS_API_KEY = {
    "auth_type": "api_key",
    "setup_environment_variables": [
        {"name": "ELEVENLABS_API_KEY", "required": True, "sensitive": True},
    ],
}
_CLOUDFLARE_API_KEY = {  # api_key schema whose secret does NOT strip to api_key
    "auth_type": "api_key",
    "setup_environment_variables": [
        {"name": "CLOUDFLARE_API_TOKEN", "required": True, "sensitive": True},
    ],
}
_OAUTH2 = {"auth_type": "oauth2", "setup_environment_variables": []}


def test_bearer_secret_becomes_canonical_token():
    """A bearer secret that strips to ``auth_token`` is canonicalised to the
    ``token``/``bearer_token`` keys create + tools + test_endpoint all read."""
    out = canonicalize_secret_field(
        {"SENTRY_AUTH_TOKEN": "sntrys_x", "SENTRY_BASE_URL": "https://sentry.io"},
        "sentry",
        _SENTRY_BEARER,
    )
    assert out["token"] == "sntrys_x"
    assert out["bearer_token"] == "sntrys_x"
    # the verbatim field + the non-secret field are preserved untouched
    assert out["SENTRY_AUTH_TOKEN"] == "sntrys_x"
    assert out["SENTRY_BASE_URL"] == "https://sentry.io"


def test_bearer_picks_sensitive_field_not_the_url():
    """Multi-field bearer schema: only the sensitive field becomes the token."""
    out = canonicalize_secret_field(
        {"SENTRY_AUTH_TOKEN": "secret", "SENTRY_BASE_URL": "https://x"},
        "sentry",
        _SENTRY_BEARER,
    )
    assert out["token"] == "secret"
    assert out.get("token") != "https://x"


def test_bot_token_canonicalised():
    out = canonicalize_secret_field({"SLACK_BOT_TOKEN": "xoxb-1"}, "slack", _SLACK_BEARER)
    assert out["token"] == "xoxb-1"
    assert out["bearer_token"] == "xoxb-1"


def test_api_key_prefixed_field():
    out = canonicalize_secret_field(
        {"ELEVENLABS_API_KEY": "sk-el"}, "elevenlabs", _ELEVENLABS_API_KEY
    )
    assert out["api_key"] == "sk-el"


def test_api_key_secret_not_stripping_to_api_key():
    """api_key schema whose secret is named *_API_TOKEN still canonicalises."""
    out = canonicalize_secret_field(
        {"CLOUDFLARE_API_TOKEN": "cf_x"}, "cloudflare", _CLOUDFLARE_API_KEY
    )
    assert out["api_key"] == "cf_x"


def test_never_overwrites_existing_canonical_value():
    """Idempotent: a present canonical key is never clobbered."""
    out = canonicalize_secret_field(
        {"SLACK_BOT_TOKEN": "new", "token": "existing", "bearer_token": "existing"},
        "slack",
        _SLACK_BEARER,
    )
    assert out["token"] == "existing"
    assert out["bearer_token"] == "existing"


def test_idempotent():
    once = canonicalize_secret_field({"SLACK_BOT_TOKEN": "t"}, "slack", _SLACK_BEARER)
    twice = canonicalize_secret_field(once, "slack", _SLACK_BEARER)
    assert once == twice


def test_oauth2_schema_is_noop_returns_same_object():
    """Non api_key/bearer schemas are left untouched — and the SAME object is
    returned so the create path can use identity to detect a non-match."""
    data = {"access_token": "ya29"}
    out = canonicalize_secret_field(data, "gmail", _OAUTH2)
    assert out is data


def test_missing_secret_returns_same_object():
    """If the schema's secret is absent from the payload, return unchanged
    (same object) so the create path keeps scanning other schemas."""
    data = {"SENTRY_BASE_URL": "https://x"}  # no token field present
    out = canonicalize_secret_field(data, "sentry", _SENTRY_BEARER)
    assert out is data


def test_none_schema_returns_same_object():
    data = {"api_key": "k"}
    assert canonicalize_secret_field(data, "whatever", None) is data
