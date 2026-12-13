"""Unit tests for app.api.health: check functions, helpers, aggregator.

Each check returns a ``CheckResult`` with deterministic status based on
inputs we mock — there is no live DB / Key Vault traffic. The endpoint
itself is left to integration tests; here we pin the check contract.
"""
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.api.health import (
    CheckResult,
    CheckStatus,
    _aggregate_overall,
    _find_oauth_env_var_names,
    _verify_health_api_key,
    check_oauth_providers_completeness,
    check_package_catalog_parity,
    check_settings_class_obsolete_attrs,
)


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------

def _make_db(catalog_rows=None, oauth_provider_rows=None):
    """Build an AsyncMock that returns prepared results for sequential executes.

    Check functions call ``db.execute`` once for catalog and (in the OAuth
    completeness check) once for providers — in that order.
    """
    db = AsyncMock()

    catalog_result = MagicMock()
    catalog_result.all.return_value = catalog_rows or []

    providers_result = MagicMock()
    providers_result.all.return_value = oauth_provider_rows or []

    db.execute.side_effect = [catalog_result, providers_result]
    return db


# ----------------------------------------------------------------------------
# API key verification
# ----------------------------------------------------------------------------

def test_verify_api_key_503_when_settings_missing(monkeypatch):
    import app.api.health as h
    monkeypatch.setattr(h.settings, "HEALTH_CHECK_API_KEY", "")
    with pytest.raises(HTTPException) as exc:
        _verify_health_api_key("anything")
    assert exc.value.status_code == 503


def test_verify_api_key_401_when_header_missing(monkeypatch):
    import app.api.health as h
    monkeypatch.setattr(h.settings, "HEALTH_CHECK_API_KEY", "expected")
    with pytest.raises(HTTPException) as exc:
        _verify_health_api_key(None)
    assert exc.value.status_code == 401


def test_verify_api_key_401_when_wrong_value(monkeypatch):
    import app.api.health as h
    monkeypatch.setattr(h.settings, "HEALTH_CHECK_API_KEY", "expected")
    with pytest.raises(HTTPException) as exc:
        _verify_health_api_key("nope")
    assert exc.value.status_code == 401


def test_verify_api_key_passes_when_matching(monkeypatch):
    import app.api.health as h
    monkeypatch.setattr(h.settings, "HEALTH_CHECK_API_KEY", "expected")
    _verify_health_api_key("expected")  # no exception


# ----------------------------------------------------------------------------
# _find_oauth_env_var_names
# ----------------------------------------------------------------------------

def test_find_oauth_vars_extracts_client_id_and_secret():
    schemas = [
        {
            "auth_type": "oauth2",
            "setup_environment_variables": [
                {"name": "GITHUB_OAUTH2_CLIENT_ID"},
                {"name": "GITHUB_OAUTH2_CLIENT_SECRET"},
            ],
        }
    ]
    assert _find_oauth_env_var_names(schemas) == (
        "GITHUB_OAUTH2_CLIENT_ID", "GITHUB_OAUTH2_CLIENT_SECRET"
    )


def test_find_oauth_vars_skips_non_oauth2_schemas():
    schemas = [
        {
            "auth_type": "api_key",
            "setup_environment_variables": [{"name": "FOO_API_KEY"}],
        },
        {
            "auth_type": "oauth2",
            "setup_environment_variables": [
                {"name": "X_CLIENT_ID"},
                {"name": "X_CLIENT_SECRET"},
            ],
        },
    ]
    assert _find_oauth_env_var_names(schemas) == ("X_CLIENT_ID", "X_CLIENT_SECRET")


def test_find_oauth_vars_returns_none_when_vars_missing():
    schemas = [
        {
            "auth_type": "oauth2",
            "setup_environment_variables": [{"name": "WEIRD_TOKEN"}],
        }
    ]
    assert _find_oauth_env_var_names(schemas) == (None, None)


def test_find_oauth_vars_handles_empty_inputs():
    assert _find_oauth_env_var_names(None) == (None, None)
    assert _find_oauth_env_var_names([]) == (None, None)


# ----------------------------------------------------------------------------
# check_package_catalog_parity
# ----------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_package_catalog_parity_passes_when_in_sync(monkeypatch):
    import app.api.health as h
    monkeypatch.setattr(
        h, "discover_package_integrations",
        lambda: {"github": {}, "slack": {}},
    )
    db = _make_db(catalog_rows=[("github",), ("slack",), ("mcp_server",)])

    result = await check_package_catalog_parity(db)

    assert result.status == CheckStatus.PASS
    assert "All 2 package tools" in result.summary


@pytest.mark.asyncio
async def test_package_catalog_parity_fails_when_package_tool_missing_from_catalog(monkeypatch):
    import app.api.health as h
    monkeypatch.setattr(
        h, "discover_package_integrations",
        lambda: {"github": {}, "newtool": {}},
    )
    db = _make_db(catalog_rows=[("github",)])

    result = await check_package_catalog_parity(db)

    assert result.status == CheckStatus.FAIL
    assert "newtool" in result.details["missing_in_catalog"]


@pytest.mark.asyncio
async def test_package_catalog_parity_warns_on_ghost_catalog_entry(monkeypatch):
    import app.api.health as h
    monkeypatch.setattr(
        h, "discover_package_integrations",
        lambda: {"github": {}},
    )
    db = _make_db(catalog_rows=[("github",), ("deprecated",), ("mcp_server",)])

    result = await check_package_catalog_parity(db)

    assert result.status == CheckStatus.WARN
    assert "deprecated" in result.details["ghost_in_catalog"]
    assert "mcp_server" not in result.details["ghost_in_catalog"]


@pytest.mark.asyncio
async def test_package_catalog_parity_fails_on_discovery_error(monkeypatch):
    import app.api.health as h

    def boom():
        raise RuntimeError("entry point load failed")

    monkeypatch.setattr(h, "discover_package_integrations", boom)
    db = _make_db()

    result = await check_package_catalog_parity(db)

    assert result.status == CheckStatus.FAIL
    assert "discovery failed" in result.summary.lower()


# ----------------------------------------------------------------------------
# check_oauth_providers_completeness
# ----------------------------------------------------------------------------

def _oauth_catalog_row(name, id_var, secret_var):
    return (
        name,
        [
            {
                "auth_type": "oauth2",
                "setup_environment_variables": [
                    {"name": id_var},
                    {"name": secret_var},
                ],
            }
        ],
    )


@pytest.mark.asyncio
async def test_oauth_completeness_passes_when_all_kv_configured_are_in_db(monkeypatch):
    import app.api.health as h
    monkeypatch.setattr(h, "_get_secret", lambda name, default="": "configured")

    catalog_rows = [
        _oauth_catalog_row("github", "GITHUB_OAUTH2_CLIENT_ID", "GITHUB_OAUTH2_CLIENT_SECRET"),
    ]
    db = _make_db(catalog_rows=catalog_rows, oauth_provider_rows=[("github",)])

    result = await check_oauth_providers_completeness(db)

    assert result.status == CheckStatus.PASS


@pytest.mark.asyncio
async def test_oauth_completeness_fails_when_kv_has_secret_but_no_db_row(monkeypatch):
    """The exact bug class PR #25/#26 closed — this catches its regression."""
    import app.api.health as h
    monkeypatch.setattr(h, "_get_secret", lambda name, default="": "configured")

    catalog_rows = [
        _oauth_catalog_row("linkedin", "LINKEDIN_OAUTH2_CLIENT_ID", "LINKEDIN_OAUTH2_CLIENT_SECRET"),
    ]
    db = _make_db(catalog_rows=catalog_rows, oauth_provider_rows=[])

    result = await check_oauth_providers_completeness(db)

    assert result.status == CheckStatus.FAIL
    assert "sync regression" in result.summary.lower()
    assert any(
        m["name"] == "linkedin" for m in result.details["missing_with_secret"]
    )


@pytest.mark.asyncio
async def test_oauth_completeness_passes_when_no_secret_configured_yet(monkeypatch):
    """Missing-from-DB + no-KV-secret = expected unconfigured state (not a bug)."""
    import app.api.health as h
    monkeypatch.setattr(h, "_get_secret", lambda name, default="": default)  # empty

    catalog_rows = [
        _oauth_catalog_row("future_tool", "FUTURE_TOOL_OAUTH2_CLIENT_ID", "FUTURE_TOOL_OAUTH2_CLIENT_SECRET"),
    ]
    db = _make_db(catalog_rows=catalog_rows, oauth_provider_rows=[])

    result = await check_oauth_providers_completeness(db)

    assert result.status == CheckStatus.PASS
    assert any(
        m["name"] == "future_tool" for m in result.details["missing_no_secret"]
    )


@pytest.mark.asyncio
async def test_oauth_completeness_warns_when_schema_missing_required_vars(monkeypatch):
    import app.api.health as h
    monkeypatch.setattr(h, "_get_secret", lambda name, default="": "")

    catalog_rows = [
        (
            "weird_oauth",
            [
                {
                    "auth_type": "oauth2",
                    "setup_environment_variables": [{"name": "ACCESS_TOKEN"}],
                }
            ],
        ),
    ]
    db = _make_db(catalog_rows=catalog_rows, oauth_provider_rows=[])

    result = await check_oauth_providers_completeness(db)

    assert result.status == CheckStatus.WARN
    assert result.details["schema_missing_vars"][0]["name"] == "weird_oauth"


@pytest.mark.asyncio
async def test_oauth_completeness_ignores_non_oauth2_integrations(monkeypatch):
    import app.api.health as h
    monkeypatch.setattr(h, "_get_secret", lambda name, default="": "configured")

    catalog_rows = [
        ("monday", [{"auth_type": "api_key", "setup_environment_variables": [{"name": "MONDAY_API_KEY"}]}]),
    ]
    db = _make_db(catalog_rows=catalog_rows, oauth_provider_rows=[])

    result = await check_oauth_providers_completeness(db)

    assert result.status == CheckStatus.PASS
    assert result.details["oauth_candidates_count"] == 0


# ----------------------------------------------------------------------------
# check_settings_class_obsolete_attrs
# ----------------------------------------------------------------------------

def test_settings_obsolete_attrs_runs_without_db():
    """Real Settings inspection — status depends on current code state."""
    result = check_settings_class_obsolete_attrs()
    assert result.status in {CheckStatus.WARN, CheckStatus.PASS}
    if result.status == CheckStatus.WARN:
        for attr in result.details["obsolete_attrs"]:
            assert attr.endswith("_OAUTH2_CLIENT_ID") or attr.endswith(
                "_OAUTH2_CLIENT_SECRET"
            )


# ----------------------------------------------------------------------------
# _aggregate_overall
# ----------------------------------------------------------------------------

def test_aggregate_all_pass_is_healthy():
    checks = [
        CheckResult(name="a", status=CheckStatus.PASS, summary="ok"),
        CheckResult(name="b", status=CheckStatus.PASS, summary="ok"),
    ]
    assert _aggregate_overall(checks) == "healthy"


def test_aggregate_any_warn_is_warning():
    checks = [
        CheckResult(name="a", status=CheckStatus.PASS, summary="ok"),
        CheckResult(name="b", status=CheckStatus.WARN, summary="meh"),
    ]
    assert _aggregate_overall(checks) == "warning"


def test_aggregate_any_fail_is_unhealthy_even_with_warn():
    checks = [
        CheckResult(name="a", status=CheckStatus.WARN, summary="meh"),
        CheckResult(name="b", status=CheckStatus.FAIL, summary="bad"),
    ]
    assert _aggregate_overall(checks) == "unhealthy"


def test_aggregate_empty_is_healthy():
    assert _aggregate_overall([]) == "healthy"
