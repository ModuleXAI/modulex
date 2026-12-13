"""Tests for credential_service.normalize_auth_data (brief #016).

The helper bridges raw EnvVar.name (UI wire format) <-> stripped+lowercased
form (historical tools.py read format) so both halves of the boundary
work without per-integration key dances.
"""
from app.services.credential_service import BasicAuthSpec, normalize_auth_data

_POSTHOG_SCHEMA = {
    "auth_type": "api_key",
    "setup_environment_variables": [
        {"name": "POSTHOG_API_KEY", "required": True},
        {"name": "POSTHOG_PROJECT_ID", "required": True},
        {"name": "POSTHOG_BASE_URL", "required": False, "default": "https://app.posthog.com"},
    ],
}


def test_raw_to_stripped_bridging():
    """UI ships raw EnvVar.name keys; helper exposes stripped form too."""
    auth_data = {
        "POSTHOG_API_KEY": "phc_xxx",
        "POSTHOG_PROJECT_ID": "12345",
        "POSTHOG_BASE_URL": "https://eu.posthog.com",
    }
    out = normalize_auth_data(auth_data, "posthog", _POSTHOG_SCHEMA)
    assert out["POSTHOG_API_KEY"] == "phc_xxx"
    assert out["api_key"] == "phc_xxx"
    assert out["project_id"] == "12345"
    assert out["base_url"] == "https://eu.posthog.com"


def test_stripped_to_raw_bridging():
    """tools.py-style stripped keys also get the raw form populated."""
    auth_data = {
        "api_key": "phc_xxx",
        "project_id": "12345",
        "base_url": "https://eu.posthog.com",
    }
    out = normalize_auth_data(auth_data, "posthog", _POSTHOG_SCHEMA)
    assert out["api_key"] == "phc_xxx"
    assert out["POSTHOG_API_KEY"] == "phc_xxx"
    assert out["POSTHOG_PROJECT_ID"] == "12345"
    assert out["POSTHOG_BASE_URL"] == "https://eu.posthog.com"


def test_idempotency():
    """Multiple calls return the same result — important because the
    runtime calls it before AND after the defaults-injection pass."""
    auth_data = {"POSTHOG_API_KEY": "phc_xxx"}
    once = normalize_auth_data(auth_data, "posthog", _POSTHOG_SCHEMA)
    twice = normalize_auth_data(once, "posthog", _POSTHOG_SCHEMA)
    thrice = normalize_auth_data(twice, "posthog", _POSTHOG_SCHEMA)
    assert once == twice == thrice


def test_bearer_token_bridging_both_directions():
    """bearer_token <-> token bridging happens even without a schema entry."""
    forward = normalize_auth_data({"bearer_token": "abc"}, "linear", None)
    assert forward["bearer_token"] == "abc"
    assert forward["token"] == "abc"

    backward = normalize_auth_data({"token": "xyz"}, "linear", None)
    assert backward["token"] == "xyz"
    assert backward["bearer_token"] == "xyz"


def test_empty_auth_schema_noop():
    """None / missing schema leaves prefix-based keys untouched but still
    bridges bearer_token/token (which is not schema-driven)."""
    auth_data = {"POSTHOG_API_KEY": "phc_xxx", "bearer_token": "abc"}
    out_none = normalize_auth_data(auth_data, "posthog", None)
    out_empty = normalize_auth_data(auth_data, "posthog", {})
    # POSTHOG_API_KEY should NOT be bridged without a schema telling us
    # which env_vars exist.
    assert "api_key" not in out_none
    assert "api_key" not in out_empty
    # bearer_token/token bridging is schema-independent.
    assert out_none["token"] == "abc"
    assert out_empty["token"] == "abc"


def test_does_not_overwrite_existing_keys():
    """If both raw and stripped forms are already present, helper leaves
    them alone (user-supplied wins)."""
    auth_data = {
        "POSTHOG_API_KEY": "raw_value",
        "api_key": "stripped_value",
    }
    out = normalize_auth_data(auth_data, "posthog", _POSTHOG_SCHEMA)
    assert out["POSTHOG_API_KEY"] == "raw_value"
    assert out["api_key"] == "stripped_value"


def test_env_var_without_integration_prefix():
    """Some integrations use env_var names that don't follow the
    INTEGRATION_FOO convention — fall back to plain lowercase."""
    schema = {
        "auth_type": "api_key",
        "setup_environment_variables": [
            {"name": "ANTHROPIC_API_KEY", "required": True},
        ],
    }
    # Integration name is "anthropic" — prefix matches, strips to "api_key".
    out = normalize_auth_data({"ANTHROPIC_API_KEY": "sk-x"}, "anthropic", schema)
    assert out["api_key"] == "sk-x"

    # Now an env_var that doesn't start with the integration prefix.
    odd_schema = {
        "setup_environment_variables": [
            {"name": "REGION", "required": True},
        ],
    }
    out = normalize_auth_data({"REGION": "us-east-1"}, "weird_integration", odd_schema)
    assert out["region"] == "us-east-1"


def test_basic_auth_spec_validates():
    """BasicAuthSpec is the pydantic shape for test_endpoint.auth."""
    spec = BasicAuthSpec.model_validate({
        "type": "basic",
        "username_placeholder": "api",
        "password_placeholder": "api_key",
    })
    assert spec.type == "basic"
    assert spec.username_placeholder == "api"
    assert spec.password_placeholder == "api_key"
