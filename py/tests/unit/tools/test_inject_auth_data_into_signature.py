"""Tests for tool_executor.inject_auth_data_into_signature (brief #018).

Auto-injects auth_data values into tool call kwargs when their names match
the tool function's declared parameters and the caller did not supply
them. LLM-supplied values always win.
"""
from typing import Any

from langchain_core.tools import tool

from app.tools.tool_executor import inject_auth_data_into_signature


def test_injects_when_caller_omits_param():
    """The PostHog case: action declares project_id, auth_data has
    POSTHOG_PROJECT_ID (raw) + project_id (stripped via brief #016),
    LLM omitted project_id → inject from auth_data."""
    def sample_tool(project_id: int, query: str, auth_type: str = "api_key", auth_data: dict = None) -> dict:
        return {"project_id": project_id, "query": query}

    auth_data = {
        "POSTHOG_API_KEY": "phc_xxx",
        "POSTHOG_PROJECT_ID": "123",
        "api_key": "phc_xxx",
        "project_id": "123",
    }
    call_kwargs: dict[str, Any] = {"query": "errors yesterday"}
    inject_auth_data_into_signature(sample_tool, auth_data, call_kwargs)
    assert call_kwargs["project_id"] == "123"
    assert call_kwargs["query"] == "errors yesterday"


def test_llm_supplied_value_wins():
    """If the LLM supplied project_id=999 (e.g. user asked for a
    different project), don't override."""
    def sample_tool(project_id: int, auth_type: str = "api_key", auth_data: dict = None) -> dict:
        return {"project_id": project_id}

    auth_data = {"project_id": "123"}
    call_kwargs: dict[str, Any] = {"project_id": 999}
    inject_auth_data_into_signature(sample_tool, auth_data, call_kwargs)
    assert call_kwargs["project_id"] == 999


def test_skips_auth_type_and_auth_data():
    """auth_type and auth_data are wired by _prepare_tool_params; never
    overwrite them from auth_data (would be a no-op anyway, but the
    explicit skip is intent-preserving)."""
    def sample_tool(auth_type: str, auth_data: dict, query: str) -> dict:
        return {}

    auth_data = {"auth_type": "STALE_SHOULD_NOT_OVERWRITE"}
    call_kwargs: dict[str, Any] = {
        "auth_type": "api_key",
        "auth_data": {"api_key": "x"},
        "query": "hello",
    }
    inject_auth_data_into_signature(sample_tool, auth_data, call_kwargs)
    assert call_kwargs["auth_type"] == "api_key"
    assert call_kwargs["auth_data"] == {"api_key": "x"}


def test_works_with_basetool():
    """LangChain BaseTool path uses .args dict (not inspect.signature)."""
    @tool
    def my_basetool(project_id: int, query: str) -> dict:
        """Sample BaseTool for the test."""
        return {"project_id": project_id, "query": query}

    auth_data = {"project_id": "456"}
    call_kwargs: dict[str, Any] = {"query": "test"}
    inject_auth_data_into_signature(my_basetool, auth_data, call_kwargs)
    assert call_kwargs["project_id"] == "456"


def test_skips_none_values_in_auth_data():
    """If auth_data[name] is None, don't inject — caller likely wants
    the action's default to apply."""
    def sample_tool(project_id: int = 1, query: str = "") -> dict:
        return {}

    auth_data = {"project_id": None}
    call_kwargs: dict[str, Any] = {}
    inject_auth_data_into_signature(sample_tool, auth_data, call_kwargs)
    assert "project_id" not in call_kwargs


def test_signature_param_not_in_auth_data():
    """Params declared by the function but absent from auth_data stay
    absent from call_kwargs — the function's default (or pydantic's
    validation error) takes over."""
    def sample_tool(start_date: str, end_date: str) -> dict:
        return {}

    auth_data = {"api_key": "x"}  # no date fields
    call_kwargs: dict[str, Any] = {"start_date": "2026-05-01"}
    inject_auth_data_into_signature(sample_tool, auth_data, call_kwargs)
    assert call_kwargs == {"start_date": "2026-05-01"}


def test_uninspectable_callable_no_crash():
    """Some callables (C extensions, certain partials) can't be
    introspected. Helper should be defensive — no crash, no injection."""
    # A bound method of a builtin type is harder to introspect
    builtin = list.append
    auth_data = {"x": 1}
    call_kwargs: dict[str, Any] = {}
    # Should not raise
    inject_auth_data_into_signature(builtin, auth_data, call_kwargs)
    assert call_kwargs == {}
