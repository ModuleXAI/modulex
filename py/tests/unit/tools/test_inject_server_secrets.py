"""Tests for tool_executor.inject_server_secrets (brief #021).

Resolves server-level secrets flagged ``inject_into_auth_data`` +
``only_for_custom`` (e.g. google_ads ``GOOGLE_ADS_DEVELOPER_TOKEN`` — one
managed token shared by all users) from the server env into the per-call
``auth_data``, under their stripped key form, BEFORE
``normalize_auth_data`` bridges the raw form. Strict no-op for EnvVars
that do not set both flags (the ~80 other integrations) and for the
user-input EnvVars carried through the OAuth2 flow instead.

Runtime auth schemas are plain dicts (``package_loader`` emits
``model_dump``; ``integration_loader`` returns DB JSON), so the fixtures
below are dict-shaped, matching what ``execute_tool`` actually passes.
"""
from unittest.mock import patch

from app.tools.tool_executor import inject_server_secrets

_GOOGLE_ADS_SCHEMA = {
    "auth_type": "oauth2",
    "setup_environment_variables": [
        {
            "name": "GOOGLE_ADS_DEVELOPER_TOKEN",
            "inject_into_auth_data": True,
            "only_for_custom": True,
        },
    ],
}


def test_injects_server_secret_when_absent():
    """The google_ads case: developer_token absent from the oauth2
    credential → resolved from the server env under the stripped key."""
    auth_data = {"access_token": "ya29.xxx"}
    with patch(
        "app.tools.tool_executor._get_secret", return_value="DEV-TOKEN-123"
    ) as gs:
        inject_server_secrets(auth_data, _GOOGLE_ADS_SCHEMA, "google_ads")
    gs.assert_called_once_with("GOOGLE_ADS_DEVELOPER_TOKEN")
    assert auth_data["developer_token"] == "DEV-TOKEN-123"


def test_does_not_override_present_stripped_value():
    """If a developer_token somehow already reached auth_data (stripped
    form), the server secret never clobbers it (defensive guard)."""
    auth_data = {"developer_token": "USER-OWN-TOKEN"}
    with patch(
        "app.tools.tool_executor._get_secret", return_value="DEV-TOKEN-123"
    ) as gs:
        inject_server_secrets(auth_data, _GOOGLE_ADS_SCHEMA, "google_ads")
    gs.assert_not_called()
    assert auth_data["developer_token"] == "USER-OWN-TOKEN"


def test_does_not_override_present_raw_value():
    """Same guard via the raw key form — normalize would bridge it, so we
    must not inject over it either."""
    auth_data = {"GOOGLE_ADS_DEVELOPER_TOKEN": "USER-OWN-TOKEN"}
    with patch(
        "app.tools.tool_executor._get_secret", return_value="DEV-TOKEN-123"
    ) as gs:
        inject_server_secrets(auth_data, _GOOGLE_ADS_SCHEMA, "google_ads")
    gs.assert_not_called()
    assert "developer_token" not in auth_data


def test_no_inject_when_flag_false():
    """inject_into_auth_data=False (the ~80 other integrations) → never
    touched, even when _get_secret would return a value."""
    schema = {
        "auth_type": "oauth2",
        "setup_environment_variables": [
            {
                "name": "SLACK_TEAM_ID",
                "inject_into_auth_data": False,
                "only_for_custom": True,
            },
        ],
    }
    auth_data = {"access_token": "xoxb"}
    with patch(
        "app.tools.tool_executor._get_secret", return_value="SHOULD-NOT-USE"
    ) as gs:
        inject_server_secrets(auth_data, schema, "slack")
    gs.assert_not_called()
    assert auth_data == {"access_token": "xoxb"}


def test_no_inject_for_user_input_envvar():
    """only_for_custom=False (merchant_id — per-user input, carried via the
    OAuth2 flow instead) is NOT injected from the server env here."""
    schema = {
        "auth_type": "oauth2",
        "setup_environment_variables": [
            {
                "name": "GOOGLE_MERCHANT_CENTER_MERCHANT_ID",
                "inject_into_auth_data": True,
                "only_for_custom": False,
            },
        ],
    }
    auth_data = {"access_token": "ya29"}
    with patch("app.tools.tool_executor._get_secret", return_value="123") as gs:
        inject_server_secrets(auth_data, schema, "google_merchant_center")
    gs.assert_not_called()
    assert "merchant_id" not in auth_data


def test_empty_secret_not_written():
    """If the server env has no value (_get_secret returns ''), don't write
    an empty key — the tool's own 'missing' error is clearer than ''."""
    auth_data: dict = {}
    with patch("app.tools.tool_executor._get_secret", return_value=""):
        inject_server_secrets(auth_data, _GOOGLE_ADS_SCHEMA, "google_ads")
    assert auth_data == {}


def test_none_schema_is_noop():
    """No matched auth schema (loader miss) → nothing injected."""
    auth_data = {"access_token": "x"}
    inject_server_secrets(auth_data, None, "google_ads")
    assert auth_data == {"access_token": "x"}
