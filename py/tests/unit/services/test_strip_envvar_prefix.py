"""Tests for credential_service.strip_envvar_prefix (brief #021).

Single-sources the raw ``EnvVar.name`` -> stripped key rule shared by
``normalize_auth_data`` (brief #016) and the ``inject_into_auth_data``
loops in ``tool_executor`` / ``credentials``. Keeping one rule guarantees
the raw<->stripped mapping never drifts between the bridge and the
injectors.
"""
from app.services.credential_service import strip_envvar_prefix


def test_strips_integration_prefix():
    assert (
        strip_envvar_prefix("GOOGLE_ADS_DEVELOPER_TOKEN", "google_ads")
        == "developer_token"
    )


def test_strips_multiword_integration_prefix():
    assert (
        strip_envvar_prefix(
            "GOOGLE_MERCHANT_CENTER_MERCHANT_ID", "google_merchant_center"
        )
        == "merchant_id"
    )


def test_name_without_prefix_is_lowercased():
    # Already in stripped form (no <INTEGRATION>_ prefix) -> just lowercase.
    assert strip_envvar_prefix("merchant_id", "google_merchant_center") == "merchant_id"
    assert strip_envvar_prefix("API_KEY", "posthog") == "api_key"


def test_prefix_match_is_case_insensitive_on_name():
    # The prefix compare uppercases the name, so a lowercase raw still strips.
    assert (
        strip_envvar_prefix("google_ads_developer_token", "google_ads")
        == "developer_token"
    )
