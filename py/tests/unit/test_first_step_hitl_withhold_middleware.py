"""Unit tests for FirstStepHITLWithholdMiddleware (assistant token lever, C1).

Contract:
- On the FIRST model step of a turn (last message is a HumanMessage), the 5 HITL
  tools (ask_user_* + request_credential) are dropped from the toolset, leaving the
  6 act-now tools (3 discovery + execute_integration_tool + 2 knowledge).
- On any LATER step (last message is an AI/Tool message — tool-loop continuation or
  HITL resume), the full 11-tool set is exposed unchanged.
- The middleware mutates nothing in place: it returns request.override(tools=...)
  (a fresh request) only when it drops something, else the same request object.

These exercise the static filter rule directly with a fake ModelRequest, mirroring
how LangChain's real ModelRequest.override delegates to dataclasses.replace.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.services.composer.composer_agent import (
    FirstStepHITLWithholdMiddleware,
    _ASSISTANT_FIRST_STEP_WITHHELD_TOOLS,
)

# The 11 tools the assistant profile binds (composer_tools.py assembly).
_ASSISTANT_TOOL_NAMES = [
    "get_available_integrations", "get_integration_details",
    "get_organization_credentials", "execute_integration_tool",
    "list_knowledge_bases", "search_knowledge",
    "ask_user_choice", "ask_user_yes_no", "ask_user_free_text",
    "ask_user_multi_choice", "request_credential",
]


class _FakeTool:
    """A stand-in BaseTool — the middleware only reads `.name`."""

    def __init__(self, name: str):
        self.name = name


@dataclass
class _FakeRequest:
    """Minimal ModelRequest stand-in. `override` mirrors the real one
    (dataclasses.replace), returning a NEW request — never mutating in place."""

    messages: list
    tools: list

    def override(self, **overrides: Any) -> "_FakeRequest":
        return replace(self, **overrides)


def _make_request(last_message) -> _FakeRequest:
    return _FakeRequest(
        messages=[last_message],
        tools=[_FakeTool(n) for n in _ASSISTANT_TOOL_NAMES],
    )


def test_withheld_set_is_exactly_the_five_hitl_tools():
    assert _ASSISTANT_FIRST_STEP_WITHHELD_TOOLS == {
        "ask_user_choice", "ask_user_yes_no", "ask_user_free_text",
        "ask_user_multi_choice", "request_credential",
    }


def test_first_step_drops_the_five_hitl_tools():
    mw = FirstStepHITLWithholdMiddleware()
    req = _make_request(HumanMessage("selam"))
    out = mw._filter(req)

    names = {t.name for t in out.tools}
    assert len(out.tools) == 6
    # none of the 5 HITL tools survive
    assert not (names & _ASSISTANT_FIRST_STEP_WITHHELD_TOOLS)
    # the survivors are exactly the non-HITL tools (discovery + execute + knowledge)
    assert names == set(_ASSISTANT_TOOL_NAMES) - _ASSISTANT_FIRST_STEP_WITHHELD_TOOLS
    # original request was not mutated (override returns a fresh object)
    assert len(req.tools) == 11
    assert out is not req


def test_later_step_after_tool_message_keeps_all_eleven():
    mw = FirstStepHITLWithholdMiddleware()
    req = _make_request(ToolMessage(content="ok", tool_call_id="t1"))
    out = mw._filter(req)

    assert out is req  # untouched — no override on a non-first step
    assert len(out.tools) == 11


def test_later_step_after_ai_message_keeps_all_eleven():
    """A tool-loop continuation / HITL resume ends in an AI message -> full set."""
    mw = FirstStepHITLWithholdMiddleware()
    req = _make_request(AIMessage(content="thinking..."))
    out = mw._filter(req)

    assert out is req
    assert len(out.tools) == 11


def test_empty_messages_is_a_safe_noop():
    mw = FirstStepHITLWithholdMiddleware()
    req = _FakeRequest(messages=[], tools=[_FakeTool(n) for n in _ASSISTANT_TOOL_NAMES])
    out = mw._filter(req)

    assert out is req
    assert len(out.tools) == 11


def test_nothing_to_drop_returns_same_request():
    """If the toolset has none of the 5 HITL tools, the first-step path still
    returns the same object (no needless override)."""
    mw = FirstStepHITLWithholdMiddleware()
    req = _FakeRequest(
        messages=[HumanMessage("hi")],
        tools=[_FakeTool("get_available_integrations"), _FakeTool("search_knowledge")],
    )
    out = mw._filter(req)

    assert out is req
    assert len(out.tools) == 2
