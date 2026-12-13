"""Capability scoping for project assistant endpoints.

The built-in assistant profile hands out org-wide knowledge search and org-wide
file reads. Served to an organization's EXTERNAL end-users that would be a
cross-customer data leak, so the project surface is deny-by-default. These tests
pin that.
"""

from __future__ import annotations

import uuid

import pytest

from app.services.composer.composer_exec_tools import create_execution_tools
from app.services.composer.tool_exec_gating import requires_approval
from app.services.projects.assistant import AssistantGrant, build_tools

pytestmark = pytest.mark.unit


def _grant(**overrides) -> AssistantGrant:
    base = {
        "allowed_integrations": frozenset(),
        "credential_ids": {},
        "knowledge_base_ids": (),
        "system_prompt": "be helpful",
    }
    base.update(overrides)
    return AssistantGrant(**base)


def _tool_names(tools) -> set[str]:
    return {getattr(t, "__name__", getattr(t, "name", "?")) for t in tools}


def test_an_endpoint_with_no_grants_gets_no_tools():
    """Deny-by-default: an admin who granted nothing exposes nothing."""
    tools = build_tools(
        organization_id=str(uuid.uuid4()),
        endpoint_id=str(uuid.uuid4()),
        db_session_maker=None,
        grant=_grant(),
    )
    assert tools == []


def test_org_wide_file_tools_are_never_exposed():
    """composer's assistant profile includes org-wide file read/list/find; an
    external end-user must not reach any of them."""
    tools = build_tools(
        organization_id=str(uuid.uuid4()),
        endpoint_id=str(uuid.uuid4()),
        db_session_maker=None,
        grant=_grant(allowed_integrations=frozenset({"firecrawl"}),
                     credential_ids={"firecrawl": str(uuid.uuid4())}),
    )
    names = _tool_names(tools)
    assert not any("file" in n for n in names), names
    assert not any(n.startswith("ask_user") for n in names), names
    assert "request_credential" not in names


def test_knowledge_tools_require_an_explicit_grant():
    without = build_tools(
        organization_id=str(uuid.uuid4()),
        endpoint_id=str(uuid.uuid4()),
        db_session_maker=None,
        grant=_grant(allowed_integrations=frozenset({"firecrawl"}),
                     credential_ids={"firecrawl": str(uuid.uuid4())}),
    )
    assert not any("knowledge" in n for n in _tool_names(without))

    with_kb = build_tools(
        organization_id=str(uuid.uuid4()),
        endpoint_id=str(uuid.uuid4()),
        db_session_maker=None,
        grant=_grant(knowledge_base_ids=("kb-1",)),
    )
    assert any("knowledge" in n for n in _tool_names(with_kb))


async def test_granted_knowledge_search_refuses_a_foreign_knowledge_base(monkeypatch):
    """A granted endpoint must not be able to pivot to the org's other KBs.

    The fakes below MUST mirror composer_knowledge_tools exactly — name,
    parameter order, payload keys. They previously did not: the search fake was
    called `search_knowledge_base` and the listing emitted `id`, both matching
    what the wrapper believed rather than what the tools do. So this test passed
    against a fiction while the real integration was inert: search was dropped
    for a name mismatch and every granted KB was filtered out for a key
    mismatch. `test_project_knowledge_scoping.py` now pins the wrapper against
    the REAL tools, which is what stops the two drifting apart again.
    """
    called: list = []

    async def _fake_search(query: str, knowledge_base_id: str, top_k: int = 5):
        called.append(knowledge_base_id)
        return {"status": "ok"}

    _fake_search.__name__ = "search_knowledge"

    async def _fake_list():
        return {
            "knowledge_bases": [
                {"knowledge_base_id": "kb-1"},
                {"knowledge_base_id": "kb-secret"},
            ],
            "count": 2,
        }

    _fake_list.__name__ = "list_knowledge_bases"

    monkeypatch.setattr(
        "app.services.composer.composer_knowledge_tools.create_knowledge_tools",
        lambda **kwargs: [_fake_list, _fake_search],
    )
    tools = build_tools(
        organization_id=str(uuid.uuid4()),
        endpoint_id=str(uuid.uuid4()),
        db_session_maker=None,
        grant=_grant(knowledge_base_ids=("kb-1",)),
    )
    by_name = {t.__name__: t for t in tools}

    allowed = await by_name["search_knowledge"](knowledge_base_id="kb-1", query="x")
    assert allowed["status"] == "ok"
    assert called == ["kb-1"]

    denied = await by_name["search_knowledge"](knowledge_base_id="kb-secret", query="x")
    assert denied["status"] == "error"
    assert called == ["kb-1"], "the underlying search must not have run"

    listing = await by_name["list_knowledge_bases"]()
    assert [kb["knowledge_base_id"] for kb in listing["knowledge_bases"]] == ["kb-1"]
    assert listing["count"] == 1, "the org's true total must not survive the filter"


async def test_execution_tool_refuses_an_integration_outside_the_allowlist():
    tools = create_execution_tools(
        organization_id=str(uuid.uuid4()),
        user_id=str(uuid.uuid4()),
        db_session_maker=None,
        profile="project_assistant",
        allowed_integrations=frozenset({"firecrawl"}),
        hitl_enabled=False,
    )
    execute = tools[0]
    result = await execute(integration_name="gmail", tool_name="send_email", parameters={})
    assert result["status"] == "error"
    assert "not available" in result["error"]


async def test_destructive_action_is_refused_when_no_human_can_approve():
    """The catastrophe floor still applies, but on an unattended surface it must
    REFUSE rather than raise interrupt() — which would hang the request behind a
    7-day sentinel nobody will ever answer."""
    assert requires_approval("postgres", "execute_raw_query", profile="project_assistant") is True

    tools = create_execution_tools(
        organization_id=str(uuid.uuid4()),
        user_id=str(uuid.uuid4()),
        db_session_maker=None,
        profile="project_assistant",
        allowed_integrations=frozenset({"postgres"}),
        hitl_enabled=False,
    )
    result = await tools[0](
        integration_name="postgres", tool_name="execute_raw_query", parameters={"sql": "drop"}
    )
    assert result["status"] == "blocked"
    assert "human approval" in result["reason"]


def test_non_destructive_actions_are_not_gated_on_the_project_surface():
    assert requires_approval("firecrawl", "scrape", profile="project_assistant") is False


def test_composer_and_assistant_policies_are_unchanged():
    """The shared gating helper must not have shifted for existing surfaces."""
    assert requires_approval("postgres", "execute_raw_query", profile="composer") is True
    assert requires_approval("postgres", "execute_raw_query", profile="assistant") is True
    assert requires_approval("firecrawl", "scrape", profile="assistant") is False
    # composer default-denies an unknown action.
    assert requires_approval("gmail", "send_email", profile="composer") is True
