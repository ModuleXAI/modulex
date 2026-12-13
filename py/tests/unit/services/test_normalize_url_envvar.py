"""Tests for credential_service.normalize_url_envvar (brief #019).

User-supplied URL credential values arrive in many shapes; the helper
normalizes them so manifest URL placeholders don't break on duplicated
paths or missing schemes.
"""
import pytest

from app.services.credential_service import (
    URL_LIKE_HINTS,
    normalize_url_envvar,
)


@pytest.mark.parametrize(
    "user_input,expected",
    [
        # The four PostHog input shapes from the bug report
        ("https://us.posthog.com", "https://us.posthog.com"),
        ("https://us.posthog.com/api/projects/", "https://us.posthog.com"),
        ("us.posthog.com/api/projects/", "https://us.posthog.com"),
        ("us.posthog.com", "https://us.posthog.com"),
        # Trailing slash only
        ("https://us.posthog.com/", "https://us.posthog.com"),
        # Bare subdomain stays as-is (Okta-style EnvVar)
        ("acme", "acme"),
        # Empty / whitespace are pass-through
        ("", ""),
        ("   ", "   "),
        # Different scheme + API suffix combos
        ("HTTPS://eu.posthog.com/api/", "HTTPS://eu.posthog.com"),
        ("http://localhost.example/v1/", "http://localhost.example"),
        ("https://api.example.com/api/v2/", "https://api.example.com"),
        ("https://api.example.com/api/v3", "https://api.example.com"),
        # Non-API trailing path is preserved (only the well-known suffixes strip)
        ("https://example.com/oauth/callback", "https://example.com/oauth/callback"),
    ],
)
def test_normalize_url_envvar(user_input, expected):
    assert normalize_url_envvar(user_input) == expected


def test_normalize_url_envvar_non_string():
    """Non-string inputs (None, ints) pass through untouched."""
    assert normalize_url_envvar(None) is None  # type: ignore[arg-type]
    assert normalize_url_envvar(123) == 123  # type: ignore[arg-type]


def test_url_like_hints_covers_expected_keys():
    """Sanity check on the URL-detection heuristic: keys we expect to be
    normalized must match at least one hint; keys we don't must not."""
    def matches(k: str) -> bool:
        return any(h in k.lower() for h in URL_LIKE_HINTS)

    # These SHOULD be detected as URL-like
    assert matches("POSTHOG_BASE_URL")
    assert matches("base_url")
    assert matches("GODADDY_API_URL")
    assert matches("OKTA_SUBDOMAIN")
    assert matches("DATABRICKS_DOMAIN")
    assert matches("SENTRY_HOST")

    # These should NOT (no false positives)
    assert not matches("api_key")
    assert not matches("POSTHOG_API_KEY")
    assert not matches("access_token")
    assert not matches("bearer_token")
    assert not matches("MAILCHIMP_DATACENTER")  # not URL-like, user inputs "us18"
    assert not matches("SHOPIFY_SHOP_ID")  # not URL-like, user inputs shop_id
