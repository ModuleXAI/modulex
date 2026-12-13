"""Tests for the OAuth2 ``env_var_values`` injection path (brief #021).

The merchant_id half: a per-user setup_environment_variable
(``only_for_custom=False``, ``inject_into_auth_data=True``) is captured at
``/oauth2/initiate``, filtered + stripped to its tool-read key form, stashed
in ``flow_data``, and folded into the persisted ``auth_data`` at the OAuth2
callback. The server-secret half (``only_for_custom=True``) must NOT travel
this flow — it is resolved at tool execution instead.

These exercise the pure helpers (``collect_injected_auth_data``) plus the
exact callback merge expression
(``auth_data.update(flow_data.get("injected_auth_data") or {})``), including
the JSON round-trip ``flow_data`` survives through Redis.
"""
import json

from app.api.credentials import (
    InitiateOAuth2Request,
    collect_injected_auth_data,
)

# Dict-shaped auth schema, as the runtime sees it (DB JSON / model_dump),
# mirroring google_merchant_center's MERCHANT_ID on the oauth2 schema.
_OAUTH_SCHEMA = {
    "auth_type": "oauth2",
    "setup_environment_variables": [
        {
            "name": "GOOGLE_MERCHANT_CENTER_MERCHANT_ID",
            "inject_into_auth_data": True,
            "only_for_custom": False,
        },
    ],
}


# ───────────────────────── request model field ─────────────────────────


def test_initiate_request_defaults_env_var_values_to_empty_dict():
    req = InitiateOAuth2Request(
        integration_name="google_merchant_center",
        use_modulex_oauth=True,
        redirect_uri="https://api.modulex.example/credentials/oauth2/callback",
    )
    assert req.env_var_values == {}


def test_initiate_request_accepts_env_var_values():
    req = InitiateOAuth2Request(
        integration_name="google_merchant_center",
        use_modulex_oauth=True,
        redirect_uri="https://api.modulex.example/credentials/oauth2/callback",
        env_var_values={"GOOGLE_MERCHANT_CENTER_MERCHANT_ID": "12345"},
    )
    assert req.env_var_values["GOOGLE_MERCHANT_CENTER_MERCHANT_ID"] == "12345"


# ─────────────────── initiate-side filter (collect) ────────────────────


def test_collect_strips_user_input_to_tool_key():
    """User input is filtered to inject+not-custom EnvVars and rewritten
    under the stripped key the tool reads (merchant_id, no raw fallback)."""
    injected = collect_injected_auth_data(
        _OAUTH_SCHEMA,
        {"GOOGLE_MERCHANT_CENTER_MERCHANT_ID": "12345"},
        "google_merchant_center",
    )
    assert injected == {"merchant_id": "12345"}


def test_collect_ignores_server_secret_envvar():
    """only_for_custom=True (developer_token — server-side, injected at
    tool execution) is never carried through the OAuth2 flow, even if the
    FE were to send it."""
    schema = {
        "auth_type": "oauth2",
        "setup_environment_variables": [
            {
                "name": "GOOGLE_ADS_DEVELOPER_TOKEN",
                "inject_into_auth_data": True,
                "only_for_custom": True,
            },
        ],
    }
    injected = collect_injected_auth_data(
        schema, {"GOOGLE_ADS_DEVELOPER_TOKEN": "SHOULD-NOT-PERSIST"}, "google_ads"
    )
    assert injected == {}


def test_collect_ignores_unflagged_envvar():
    """inject_into_auth_data=False EnvVars (the ~80 other integrations'
    setup vars) are never injected."""
    schema = {
        "auth_type": "oauth2",
        "setup_environment_variables": [
            {
                "name": "SLACK_TEAM_ID",
                "inject_into_auth_data": False,
                "only_for_custom": False,
            },
        ],
    }
    injected = collect_injected_auth_data(schema, {"SLACK_TEAM_ID": "T123"}, "slack")
    assert injected == {}


def test_collect_skips_missing_and_empty_values():
    # User supplied nothing for the flagged EnvVar.
    assert (
        collect_injected_auth_data(_OAUTH_SCHEMA, {}, "google_merchant_center") == {}
    )
    # User supplied an empty string — don't persist a blank merchant_id.
    assert (
        collect_injected_auth_data(
            _OAUTH_SCHEMA,
            {"GOOGLE_MERCHANT_CENTER_MERCHANT_ID": ""},
            "google_merchant_center",
        )
        == {}
    )


def test_collect_none_schema_is_empty():
    assert collect_injected_auth_data(None, {"X": "y"}, "anything") == {}


# ───────────────────── callback persistence (merge) ─────────────────────


def test_callback_merge_persists_stripped_key_and_preserves_tokens():
    """Mirrors the callback's
    ``auth_data.update(flow_data.get("injected_auth_data") or {})``: the
    stripped key lands in the persisted auth_data without clobbering the
    OAuth token fields. flow_data round-trips through Redis as JSON, so we
    serialize/deserialize it to prove the mapping stays str->str."""
    injected = collect_injected_auth_data(
        _OAUTH_SCHEMA,
        {"GOOGLE_MERCHANT_CENTER_MERCHANT_ID": "12345"},
        "google_merchant_center",
    )
    flow_data = json.loads(json.dumps({"injected_auth_data": injected}))

    # auth_data as the callback builds it from the token response.
    auth_data = {"access_token": "ya29.token", "token_type": "bearer"}
    auth_data.update(flow_data.get("injected_auth_data") or {})

    assert auth_data["merchant_id"] == "12345"
    assert auth_data["access_token"] == "ya29.token"
    assert auth_data["token_type"] == "bearer"


def test_callback_merge_noop_when_no_injected_auth_data():
    """Legacy / non-Google flows: flow_data has no injected_auth_data key
    → merge is a clean no-op (the ``or {}`` guards a None too)."""
    auth_data = {"access_token": "ya29.token"}
    flow_data: dict = {}
    auth_data.update(flow_data.get("injected_auth_data") or {})
    assert auth_data == {"access_token": "ya29.token"}
