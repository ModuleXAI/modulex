"""The Projects assistant must be told what it actually has.

Shipped behaviour: `assistant_config.system_prompt` was stored, surfaced in the
admin UI, loaded into the grant and truncated to 8000 characters — and then
never passed to the agent, which did not accept such an argument at all. The
surface silently ran on the IN-APP assistant's prompt, which opens "You are the
ModuleX Assistant", mentions ModuleX three times and names fourteen tools.

`build_tools` meanwhile is deny-by-default and returns `[]` for an endpoint with
no grants. So a customer's own external end-users were told about a vendor they
have no relationship with, and about capabilities that were not there. Observed
live on 2026-08-02: asked to list only the tools it could really call, the
assistant produced all fourteen.

Two failures worth separating, because they need different guards:

* the capability scoping was CORRECT — the tool list really was empty;
* the prompt describing that scoping was inherited from another surface.

Nothing raised. Every layer an operator could inspect said "configured".
"""

from __future__ import annotations

import pytest

from app.services.projects.assistant import (
    BASE_SYSTEM_PROMPT,
    AssistantGrant,
    build_system_prompt,
)

pytestmark = pytest.mark.unit


def _grant(system_prompt: str = "") -> AssistantGrant:
    return AssistantGrant(
        allowed_integrations=frozenset(),
        credential_ids={},
        knowledge_base_ids=(),
        system_prompt=system_prompt,
    )


class _Tool:
    """Stands in for a LangChain tool, which exposes `name`."""

    def __init__(self, name: str):
        self.name = name


def test_an_empty_toolset_is_stated_as_empty():
    prompt = build_system_prompt(grant=_grant(), tools=[])
    assert "NO tools" in prompt
    assert BASE_SYSTEM_PROMPT in prompt


def test_the_inventory_names_exactly_the_bound_tools():
    tools = [_Tool("search_knowledge_base"), _Tool("list_knowledge_bases")]
    prompt = build_system_prompt(grant=_grant(), tools=tools)

    assert "search_knowledge_base" in prompt
    assert "list_knowledge_bases" in prompt
    assert "no others" in prompt


def test_unbound_tools_are_never_advertised():
    """The regression that was live: describing capabilities that are absent."""
    prompt = build_system_prompt(grant=_grant(), tools=[_Tool("search_knowledge_base")])

    for absent in (
        "read_org_file",
        "write_org_file",
        "find_org_files",
        "get_organization_credentials",
        "execute_integration_tool",
        "request_credential",
        "ask_user_yes_no",
    ):
        assert absent not in prompt, (
            f"the prompt advertises {absent!r}, which build_tools does not bind on this "
            "surface — an external end-user would be told about a capability that "
            "cannot exist"
        )


def test_the_vendor_is_not_named_to_someone_elses_end_users():
    """This surface serves the CUSTOMER's users, who never signed up with us."""
    prompt = build_system_prompt(grant=_grant("You are Acme's support bot."), tools=[])
    assert "ModuleX" not in prompt


def test_the_admin_prompt_is_appended_and_not_substituted():
    """An operator writing a persona must not be able to delete the boundary rules."""
    admin = "You are Acme's support bot. Only discuss orders."
    prompt = build_system_prompt(grant=_grant(admin), tools=[])

    assert admin in prompt
    assert BASE_SYSTEM_PROMPT in prompt
    assert prompt.index(BASE_SYSTEM_PROMPT) < prompt.index(admin)


def test_the_agent_accepts_the_prompt_it_is_handed():
    """Pins the half that was missing: the parameter did not exist."""
    import inspect

    from app.services.composer.composer_agent import create_composer_agent

    assert "system_prompt" in inspect.signature(create_composer_agent).parameters, (
        "create_composer_agent no longer accepts system_prompt; the Projects surface "
        "would silently fall back to the in-app assistant prompt again"
    )


def test_the_runtime_actually_passes_it():
    """Source-level, because the alternative needs an LLM and a database.

    The defect was never a wrong value — it was a value that was computed and
    then dropped, so the guard has to be that the call site still hands it over.
    """
    import ast
    from pathlib import Path

    runtime = Path(__file__).resolve().parents[3] / "app" / "api" / "project_runtime.py"
    tree = ast.parse(runtime.read_text())

    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "create_composer_agent"
        ):
            kwargs = {kw.arg for kw in node.keywords}
            assert "system_prompt" in kwargs, (
                "the Projects assistant builds a system prompt and then does not pass "
                "it to create_composer_agent — exactly the shipped bug"
            )
            return

    pytest.fail("project_runtime.py no longer calls create_composer_agent")
