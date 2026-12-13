"""Composer prompt (phase 8).

The centrepiece is `test_every_tool_named_in_the_prompt_exists` and its inverse. Three separate v1
defects — a phantom `list_knowledge_bases`, a phantom workflow-listing tool, and an
`oauth_initiate_endpoint` URL nothing in the system supplies — were all the same missing check. So
was the opposite failure: 4,196 tokens of BOUND tools (write_todos, seven filesystem tools, five
org-file tools) that v1's prompt never mentioned once, so the model paid for them and was never
told what they were for.

Both directions are checked here, because either one alone leaves half the bug.
"""
import re

import pytest

from app.services.composer import composer_graph_prompts as prompts
from app.services.composer.composer_graph_prompts import (
    AUTHOR,
    HITL,
    PROMPT_TOOL_REFERENCES,
    SHARED,
    build_system_prompt,
)
from app.services.composer.composer_graph_tools import (
    create_workflow_author_tools,
    create_workflow_read_tools,
)
from app.services.composer.tool_tiers import ENTER_BUILD_MODE


async def _lg():
    return [], []


async def _ap(_ops):
    return {}


def _v2_tool_names():
    names = {t.__name__ for t in create_workflow_read_tools(workflow_id="w", load_graph=_lg)}
    names |= {
        t.__name__
        for t in create_workflow_author_tools(
            workflow_id="w", load_graph=_lg, apply_operations=_ap
        )
    }
    names.add(ENTER_BUILD_MODE)
    return names


# Tools the composer inherits from the shared discovery/HITL/exec sets rather than defining itself.
# Listed so the consistency check covers the whole bound surface, not only the v2 module.
# The five HITL tools are described as a group ("the question tools") rather than by name, because
# naming five near-identical tools in prose costs more than it teaches — their docstrings carry the
# per-tool detail and sit closer to the call site.
_HITL_TOOLS = {
    "ask_user_choice",
    "ask_user_yes_no",
    "ask_user_free_text",
    "ask_user_multi_choice",
    "request_credential",
}

_INHERITED = {
    "get_available_integrations",
    "get_integration_details",
    "get_organization_credentials",
    "get_node_type_schema",
    "preflight_credentials",
    "test_run_workflow",
    "get_workflow_run",
    "execute_integration_tool",
    "set_workflow_input_parameters",
    "layout_workflow",
    "ask_user_choice",
    "ask_user_yes_no",
    "ask_user_free_text",
    "ask_user_multi_choice",
    "request_credential",
}


def test_every_tool_named_in_the_prompt_exists():
    """The check that would have caught all three of v1's phantom tools."""
    available = _v2_tool_names() | _INHERITED
    for section, referenced in PROMPT_TOOL_REFERENCES.items():
        missing = referenced - available
        assert not missing, f"{section} names tools that are not bound: {sorted(missing)}"


def test_the_declared_references_match_what_the_text_actually_names():
    """Keeps the declaration honest. Without this the map could drift from the prose it describes,
    and the check above would pass while testing nothing."""
    body = {"shared": SHARED, "author": AUTHOR, "hitl": HITL}
    known = _v2_tool_names() | _INHERITED
    for section, text in body.items():
        found = {name for name in known if re.search(rf"`{re.escape(name)}[`(]", text)}
        assert found == PROMPT_TOOL_REFERENCES[section], (
            f"{section}: text names {sorted(found)}, declaration says "
            f"{sorted(PROMPT_TOOL_REFERENCES[section])}"
        )


def test_every_bound_tool_is_taught_somewhere():
    """The inverse defect: v1 bound 4,196 tokens of tools its prompt never mentioned, so the model
    paid for them and had no idea what they were for.

    This covers the WHOLE bound surface, not just the tools this module defines. An earlier version
    of this test only checked the v2 module and passed while the prompt said nothing about the
    inherited discovery, execution and test-run tools — reproducing exactly the defect it claims to
    close. The hole is the point: "bound but untaught" is invisible unless the check starts from
    what is bound.
    """
    named = set().union(*PROMPT_TOOL_REFERENCES.values())
    bound = _v2_tool_names() | (_INHERITED - _HITL_TOOLS)
    untaught = bound - named
    assert not untaught, f"bound but never explained: {sorted(untaught)}"


def test_authoring_rules_appear_only_with_the_authoring_tools():
    """A prompt describing a tool the agent does not hold is exactly v1's phantom-tool defect in
    another form."""
    inspect_only = build_system_prompt(organization_id="org", workflow_id="wf")
    assert "apply_workflow_edit" not in inspect_only
    assert "apply_workflow_edit" in build_system_prompt(
        organization_id="org", workflow_id="wf", include_author=True
    )


def test_hitl_guidance_appears_only_when_those_tools_are_bound():
    without = build_system_prompt(organization_id="org", include_hitl=False)
    assert "Asking the user" not in without
    assert "Asking the user" in build_system_prompt(organization_id="org", include_hitl=True)


# --------------------------------------------------------------------------------------
# Defects that must not come back
# --------------------------------------------------------------------------------------

@pytest.mark.parametrize(
    "phantom", ["list_knowledge_bases", "search_knowledge", "write_todos", "read_file", "glob"]
)
def test_v1_phantom_and_untaught_tool_names_are_absent(phantom):
    full = build_system_prompt(
        organization_id="org", workflow_id="wf", include_author=True, include_hitl=True
    )
    assert phantom not in full


@pytest.mark.parametrize("removed", ["end_points", "__end__", "apply_workflow_changes", "add_nodes"])
def test_no_prose_about_things_that_no_longer_exist(removed):
    """v1 spent tokens teaching the model to ignore a field that had been removed from the system.
    Teaching something to disregard a thing requires first telling it the thing exists."""
    full = build_system_prompt(
        organization_id="org", workflow_id="wf", include_author=True, include_hitl=True
    )
    assert removed not in full


def test_no_stale_model_ids_are_recommended():
    """v1's subagent prompt recommended `claude-haiku-3.5` and `claude-sonnet-4` — neither in the
    catalog — inside a prompt that calls hallucinating model names a contract violation."""
    full = build_system_prompt(organization_id="org", include_author=True, include_hitl=True)
    assert not re.search(r"claude-[a-z]+-\d", full)
    assert not re.search(r"gpt-\d", full)


def test_option_count_is_stated_once_and_only_once():
    """v1 gave three different numbers for the same constraint (2-10, at most 3, 1-10 in the tool
    docstring). The docstring sits closest to the call site, so the prose was probably ignored."""
    counts = re.findall(r"\b(\d+)[-–](\d+)\s+options?\b", HITL)
    assert not counts, f"a second option-count range crept in: {counts}"
    assert HITL.count("three options at most") == 1


def test_emphasis_is_rationed():
    """v1 carried 34 emphasis markers (9x CRITICAL, 8x NEVER, 7x MUST...). When everything is
    critical nothing is, and the rule that genuinely matters gets lost among the other eight."""
    full = build_system_prompt(
        organization_id="org", workflow_id="wf", include_author=True, include_hitl=True
    )
    shouted = sum(full.count(w) for w in ("CRITICAL", "IMPORTANT", "NEVER", "ALWAYS", "MUST NOT"))
    assert shouted == 0, f"{shouted} shouted markers"
    # Bold is the one emphasis kept, and only for rules whose breach produces a workflow that looks
    # correct and fails at run time.
    assert len(re.findall(r"\*\*[^*]+\*\*", full)) <= 8


# --------------------------------------------------------------------------------------
# The rules that must survive
# --------------------------------------------------------------------------------------

def test_the_id_not_name_rule_survives():
    """The single highest-value rule in v1: a display name saves without complaint and resolves to
    nothing at run time."""
    author = build_system_prompt(organization_id="org", workflow_id="wf", include_author=True)
    assert "never by its display name" in author


def test_the_no_output_wrapper_rule_survives():
    author = build_system_prompt(organization_id="org", workflow_id="wf", include_author=True)
    assert ".output" in author and "no wrapper" in author


def test_the_destinations_first_ordering_rule_survives():
    author = build_system_prompt(organization_id="org", workflow_id="wf", include_author=True)
    assert "destinations before the routing node" in author


def test_leaving_a_large_field_alone_is_explicitly_free():
    """The behaviour the whole virtualization design depends on. If the model does not know that
    doing nothing preserves the field, it will read it 'to be safe' and the saving evaporates."""
    assert "preserved untouched and never costs you anything" in SHARED


def test_the_focused_and_unfocused_contexts_differ_and_both_render():
    focused = build_system_prompt(organization_id="org", workflow_id="wf-1")
    unfocused = build_system_prompt(organization_id="org")
    assert "wf-1" in focused
    assert "No workflow is focused" in unfocused
    assert "{" not in unfocused.split("## Context")[1].replace("{{", "").replace("}}", "")
