"""Prompt regression canary for the composer system prompt.

Phase 1a added a `## When to ask the user` section to
`COMPOSER_STATIC_PROMPT` listing the 4 production HITL tools. This
test guards against silent drift — if a tool is renamed or the
section header is mangled, the failure surfaces here before the LLM
quietly drops a tool from its behaviour catalogue.

P1a-A7.
"""
from __future__ import annotations


from app.services.composer.composer_prompts import (
    COMPOSER_STATIC_PROMPT,
    COMPOSER_SYSTEM_PROMPT,
)


def test_prompt_has_when_to_ask_section():
    """The section header is present in the static prompt."""
    assert "## When to ask the user" in COMPOSER_STATIC_PROMPT


def test_prompt_lists_all_five_hitl_tools():
    """All 5 HITL tool names (4 Phase 1a basic + Phase 1b
    `request_credential`) appear inside the section."""
    section_marker = "## When to ask the user"
    next_section_marker = "## Node Positioning"
    start = COMPOSER_STATIC_PROMPT.index(section_marker)
    end = COMPOSER_STATIC_PROMPT.index(next_section_marker)
    section = COMPOSER_STATIC_PROMPT[start:end]
    for tool_name in (
        "ask_user_choice",
        "ask_user_yes_no",
        "ask_user_free_text",
        "ask_user_multi_choice",
        "request_credential",
    ):
        assert tool_name in section, (
            f"Expected '{tool_name}' inside the 'When to ask the user' "
            f"section; missing from prompt."
        )


def test_prompt_when_to_ask_section_is_positioned_before_node_positioning():
    """Section sits between credential resolution and node positioning
    so it lands near the other UX-shaping guidance and is prompt-cached
    (composer_prompts.py docstring + plan Appendix B.1)."""
    when_to_ask = COMPOSER_STATIC_PROMPT.index("## When to ask the user")
    node_positioning = COMPOSER_STATIC_PROMPT.index("## Node Positioning")
    cred_resolution = COMPOSER_STATIC_PROMPT.index(
        "## Integration and Credential Resolution"
    )
    assert cred_resolution < when_to_ask < node_positioning


def test_prompt_has_use_the_answer_reinforcement():
    """Smoke finding 2026-05-23: composer agent was ignoring the
    user's `ask_user_choice` selection and falling back to the
    default LLM (gpt-5.2). The reinforcement section explicitly
    tells the LLM to honour the returned selection. This canary
    guards against the reinforcement being silently dropped on a
    future prompt refactor."""
    assert "After the user answers — USE their selection" in (
        COMPOSER_STATIC_PROMPT
    )
    # The example call-out (LLM provider) is the most common failure
    # mode this section addresses; if a refactor removes the example,
    # we want to know.
    assert "anthropic" in COMPOSER_STATIC_PROMPT
    assert "Falling back to defaults" in COMPOSER_STATIC_PROMPT


def test_composer_system_prompt_formats_cleanly():
    """Phase 1c regression guard 2026-05-23: a literal `{"received":
    {...}}` snippet in the "After the user answers" section blew up
    `COMPOSER_SYSTEM_PROMPT.format(...)` at runtime, surfacing as the
    SSE error on every composer chat. ALL literal curly braces MUST be
    escaped as `{{...}}` — only the intended placeholders
    (`{focus_section}`, `{organization_id}`) are real format keys.

    Track B 2026-05-27: the `{workflow_id}` placeholder was replaced by
    `{focus_section}`; the agent factory pre-renders one of two
    section bodies (focused vs unfocused). This canary covers both."""
    rendered = COMPOSER_SYSTEM_PROMPT.format(
        focus_section="## Current focus\nFocused on workflow wf-abc.",
        organization_id="org-xyz",
    )
    # Spot-check that the intended placeholders DID get replaced
    # (proves format() ran end-to-end, not just no-op).
    assert "wf-abc" in rendered
    assert "org-xyz" in rendered
    # Spot-check that the {received} literal still rendered as
    # expected (LLM-visible text, not as a format spec).
    assert '`{"received": {...}}`' in rendered

    # Unfocused branch must also format cleanly.
    rendered_unfocused = COMPOSER_SYSTEM_PROMPT.format(
        focus_section="## Current focus\nNo workflow is currently focused.",
        organization_id="org-xyz",
    )
    assert "No workflow is currently focused" in rendered_unfocused
    assert "org-xyz" in rendered_unfocused


def test_prompt_requires_asking_for_each_missing_credential():
    """Smoke finding 2026-05-23 (GitHub PR → Slack retest): agent
    asked the user for the Slack credential but silently skipped
    asking for the GitHub credential — added the GitHub tool node
    with `credential_id=None` without ever giving the user the
    chance to authenticate.

    The fix is a prompt clause that explicitly tells the LLM to
    call `request_credential` once per missing credential. This
    canary guards against the clause being silently dropped in a
    future prompt edit."""
    assert "Ask for EACH missing credential separately" in (
        COMPOSER_STATIC_PROMPT
    )
    assert "skipping one\ndoesn't cancel the others" in (
        COMPOSER_STATIC_PROMPT
    )


def test_prompt_caps_option_count_at_three():
    """Smoke finding 2026-05-25 (round 3): agent listed 8 LLM
    options after the catalog-fetch fix took effect. User: 'this
    is too many, didn't need so many, max 3 options + type-your-own
    + skip'.

    Global cap at 3 options across ask_user_choice and
    ask_user_multi_choice (unless genuinely multi-target). LLM-
    specific guidance is tightened to 'Never list 4+ LLM model
    options'. This canary guards against the cap being silently
    raised on a future prompt edit."""
    assert (
        "Keep option lists SHORT — 3 max as the default"
        in COMPOSER_STATIC_PROMPT
    )
    assert (
        "Never list 4+ LLM model options"
        in COMPOSER_STATIC_PROMPT
    )
    # The "type-your-own + skip" pattern is the standard shape of
    # every choice popup; if the prompt drifts back to bare option
    # lists, this guard fires.
    assert "type-your-own" in COMPOSER_STATIC_PROMPT
    assert "allow_free_text=True" in COMPOSER_STATIC_PROMPT


def test_prompt_requires_catalog_fetch_before_system_entity_choice():
    """Smoke finding 2026-05-25: composer agent hallucinated LLM model
    names ("Claude Sonnet 4.5", "GPT-4o", "GPT-5.2" — all absent from
    the live catalog) when asked which LLM to use, instead of calling
    `get_available_integrations` first to fetch the real model list.
    Suggestions referenced models that don't exist in the system,
    confusing the user.

    The fix is a prompt clause that mandates a catalog pre-call for
    any ask_user_choice whose options come from a system-defined
    entity set (LLM models, tool integrations, credentials,
    knowledge providers). This canary guards against the clause
    being silently dropped on a future prompt refactor."""
    assert (
        "Before asking about system-known entities — FETCH the live catalog first"
        in COMPOSER_STATIC_PROMPT
    )
    # The mandatory-pre-call table is the substance of this section.
    # If a refactor removes it, the rule's behaviour evaporates.
    assert (
        'get_available_integrations(integration_type="llm_providers")'
        in COMPOSER_STATIC_PROMPT
    )
    assert "MUST query the live\ncatalog" in COMPOSER_STATIC_PROMPT


def test_prompt_has_tool_result_filtering_principle():
    """Smoke finding 2026-05-25 (round 5): user asked "let's add a
    GitHub credential" and the agent dumped 200+ lines of GitHub's
    full action catalog (16 actions, every parameter schema, setup
    notes) before calling request_credential. The action catalog
    came from get_integration_details — needed by the agent for
    auth_options extraction, but absolutely not user-relevant for
    a credential-creation task.

    Root cause: Reasoning Discipline section had no principle
    governing how tool results should flow into the conversational
    reply. Strong reasoning models default to "show your work" —
    dumping ham veriyi instead of filtering for relevance.

    Fix is Reasoning Discipline #7: tool results are inputs to
    reasoning, not outputs to the user. This canary guards against
    the principle being silently dropped on a future prompt
    refactor."""
    assert (
        "Tool results are inputs to YOUR reasoning, not outputs to the user"
        in COMPOSER_STATIC_PROMPT
    )
    # The three pattern examples ("Show me X" / "Do X" / "Use X to
    # accomplish Y") concretize the principle — if they go missing
    # the rule degrades to a vague instruction.
    assert '"Show me X"' in COMPOSER_STATIC_PROMPT
    assert '"Do X"' in COMPOSER_STATIC_PROMPT
    assert '"Use X to accomplish Y"' in COMPOSER_STATIC_PROMPT


def test_prompt_has_credential_creation_worked_example():
    """Companion to test_prompt_has_tool_result_filtering_principle:
    the request_credential section gains a concrete worked example
    for the most-frequently-observed violation of #7 (credential
    creation triggering an action catalog dump). The worked
    example anchors the abstract principle to the smoke-test
    scenario users actually run into."""
    assert (
        'Concrete instance — "add a credential" as the user\'s whole task'
        in COMPOSER_STATIC_PROMPT
    )
    # The negative call-out is the load-bearing sentence: explicitly
    # forbidding enumeration of actions / parameter schemas /
    # setup instructions.
    assert (
        "do NOT enumerate the integration's available actions, parameter\nschemas, OAuth scopes, or setup instructions"
        in COMPOSER_STATIC_PROMPT
        or "Do NOT enumerate the integration's available actions"
        in COMPOSER_STATIC_PROMPT
    )


def test_prompt_has_new_workflow_creation_guidance():
    """Smoke finding 2026-05-23: composer agent treated
    `set_workflow_input_parameters` as the END of a 'create new
    workflow' request, leaving the canvas with only __start__ and
    no actual nodes. The new sub-section under 'How to Work'
    requires the agent to either add nodes immediately when the
    intent is clear OR ask via ask_user_* when it isn't."""
    assert (
        'When the user asks to "create a new workflow"'
        in COMPOSER_STATIC_PROMPT
    )
    # Key negative signal: the prompt must explicitly call out that
    # metadata + inputs alone is NOT a finished workflow.
    assert (
        "Stopping at metadata + inputs without nodes is a failed creation"
        in COMPOSER_STATIC_PROMPT
    )
