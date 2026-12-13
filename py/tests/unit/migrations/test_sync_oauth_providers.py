"""Unit tests for migrations.sync.sync_oauth_providers.extract_oauth2_providers.

These tests pin the lookup contract introduced by the
"OAuth provider sync bypasses Settings" hotfix: credentials must be
resolved via `_get_secret` (env -> Azure Key Vault) so newly-packaged
OAuth integrations such as linkedin/jira/zoom/docusign are picked up
without needing explicit attribute declarations on the Settings class.

Environment defaults (DATABASE_URL et al.) are set in py/tests/conftest.py
so this module's imports stay healthy under pytest collection.
"""
import pytest

from migrations.sync import sync_oauth_providers as soa


def _oauth_schema(integration_name: str, id_var: str, secret_var: str) -> dict:
    return {
        "name": integration_name,
        "display_name": integration_name.title(),
        "auth_schemas": [
            {
                "auth_type": "oauth2",
                "oauth_config": {
                    "auth_url": f"https://{integration_name}/auth",
                    "token_url": f"https://{integration_name}/token",
                    "scopes": ["read"],
                },
                "setup_environment_variables": [
                    {"name": id_var},
                    {"name": secret_var},
                ],
            }
        ],
    }


def test_extract_resolves_credentials_via_get_secret(monkeypatch):
    """Settings class does NOT declare LINKEDIN_*; lookup must hit _get_secret."""
    fake_secrets = {
        "LINKEDIN_OAUTH2_CLIENT_ID": "linkedin-id",
        "LINKEDIN_OAUTH2_CLIENT_SECRET": "linkedin-secret",
    }
    monkeypatch.setattr(
        soa, "_get_secret",
        lambda name, default="": fake_secrets.get(name, default),
    )

    providers = soa.extract_oauth2_providers([
        _oauth_schema(
            "linkedin",
            "LINKEDIN_OAUTH2_CLIENT_ID",
            "LINKEDIN_OAUTH2_CLIENT_SECRET",
        )
    ])

    assert len(providers) == 1
    assert providers[0]["provider_name"] == "linkedin"
    assert providers[0]["client_id"] == "linkedin-id"
    assert providers[0]["client_secret"] == "linkedin-secret"


def test_extract_skips_when_secret_returns_empty(monkeypatch):
    """Empty _get_secret return → integration skipped (no DB row)."""
    monkeypatch.setattr(soa, "_get_secret", lambda name, default="": default)

    providers = soa.extract_oauth2_providers([
        _oauth_schema(
            "zoom",
            "ZOOM_OAUTH2_CLIENT_ID",
            "ZOOM_OAUTH2_CLIENT_SECRET",
        )
    ])

    assert providers == []


def test_extract_skips_non_oauth2_auth_types(monkeypatch):
    """API-key authentication (e.g. monday) is not an OAuth2 provider."""
    monkeypatch.setattr(
        soa, "_get_secret", lambda name, default="": "would-not-matter"
    )

    schemas = [{
        "name": "monday",
        "display_name": "Monday.com",
        "auth_schemas": [
            {
                "auth_type": "api_key",
                "setup_environment_variables": [{"name": "MONDAY_API_KEY"}],
            }
        ],
    }]

    assert soa.extract_oauth2_providers(schemas) == []


def test_extract_skips_when_client_id_or_secret_var_missing(monkeypatch):
    """A schema that doesn't declare CLIENT_ID / CLIENT_SECRET vars is skipped."""
    monkeypatch.setattr(soa, "_get_secret", lambda name, default="": "any")

    schemas = [{
        "name": "weird_oauth",
        "display_name": "Weird",
        "auth_schemas": [
            {
                "auth_type": "oauth2",
                "oauth_config": {"auth_url": "x", "token_url": "y"},
                "setup_environment_variables": [
                    {"name": "WEIRD_ACCESS_TOKEN"},  # neither CLIENT_ID nor CLIENT_SECRET
                ],
            }
        ],
    }]

    assert soa.extract_oauth2_providers(schemas) == []


def test_extract_includes_oauth_config_metadata(monkeypatch):
    """Verify auth_url, token_url, scopes, token_auth_method round-trip."""
    fake_secrets = {
        "JIRA_OAUTH2_CLIENT_ID": "jid",
        "JIRA_OAUTH2_CLIENT_SECRET": "jsecret",
    }
    monkeypatch.setattr(
        soa, "_get_secret",
        lambda name, default="": fake_secrets.get(name, default),
    )

    schema = _oauth_schema(
        "jira", "JIRA_OAUTH2_CLIENT_ID", "JIRA_OAUTH2_CLIENT_SECRET"
    )
    schema["auth_schemas"][0]["oauth_config"]["token_auth_method"] = "basic"

    providers = soa.extract_oauth2_providers([schema])

    assert len(providers) == 1
    p = providers[0]
    assert p["auth_url"] == "https://jira/auth"
    assert p["token_url"] == "https://jira/token"
    assert p["scopes"] == ["read"]
    assert p["token_auth_method"] == "basic"
