"""Composer tier binding and graph tools (phase 8).

Measured floors against v1's 26,274: **INSPECT 7,708 (-70.7%)**, **AUTHOR 14,516 (-44.8%)**. The
batch tool alone replaces 6,187 tokens of `add_*_node` schema with 328 (-94.7%).

The property that matters most here is the failure mode. Build mode is the ABSENCE of narrowing, so
a bug in tier selection must leave every tool bound — degraded to v1, never to a builder that
cannot build. Several tests below exist only to pin that direction.
"""
import asyncio

import pytest

from app.services.composer.tool_tiers import ENTER_BUILD_MODE, TierMiddleware, enter_build_mode
from app.services.composer.composer_graph_tools import (
    AUTHORING_TOOL_NAMES,
    create_workflow_author_tools,
    create_workflow_read_tools,
)


class _Msg:
    def __init__(self, tool_calls=None):
        self.tool_calls = tool_calls or []


class _Req:
    """Minimal stand-in for the middleware's request object."""

    def __init__(self, tools, messages):
        self.tools = tools
        self.messages = messages
        self.overridden = None

    def override(self, tools=None, **_kw):
        self.overridden = tools
        return _Req(tools, self.messages)


def _named(name):
    def fn():
        ...

    fn.__name__ = name
    return fn


ALL_TOOLS = [_named(n) for n in ("get_workflow_outline", "apply_workflow_edit", "patch_node_text")]
AUTHORING = {"apply_workflow_edit", "patch_node_text"}


def _bound(messages):
    mw = TierMiddleware(AUTHORING)
    captured = {}

    def handler(request):
        captured["names"] = {t.__name__ for t in request.tools}
        return "ok"

    mw.wrap_model_call(_Req(list(ALL_TOOLS), messages), handler)
    return captured["names"]


# --------------------------------------------------------------------------------------
# Tier selection
# --------------------------------------------------------------------------------------

def test_a_fresh_turn_withholds_the_authoring_tools():
    assert _bound([_Msg()]) == {"get_workflow_outline"}


def test_calling_enter_build_mode_binds_them():
    assert _bound([_Msg([{"name": ENTER_BUILD_MODE}])]) == {t.__name__ for t in ALL_TOOLS}


def test_the_tier_is_derived_from_history_so_a_resumed_run_recovers_it():
    """A human-in-the-loop interrupt resumes mid-turn. Deriving the tier from the transcript means
    the resume path does not have to remember to carry it — state it forgets is state that breaks
    exactly once, in production, after an OAuth popup."""
    history = [_Msg([{"name": ENTER_BUILD_MODE}]), _Msg(), _Msg([{"name": "get_nodes"}])]
    assert _bound(history) == {t.__name__ for t in ALL_TOOLS}


def test_an_unrelated_tool_call_does_not_unlock_authoring():
    assert _bound([_Msg([{"name": "get_nodes"}])]) == {"get_workflow_outline"}


def test_tool_call_objects_are_read_as_well_as_dicts():
    class _Call:
        name = ENTER_BUILD_MODE

    assert _bound([_Msg([_Call()])]) == {t.__name__ for t in ALL_TOOLS}


# --------------------------------------------------------------------------------------
# The failure direction
# --------------------------------------------------------------------------------------

def test_a_broken_request_leaves_every_tool_bound():
    """MUTATION: let the exception propagate, or return an empty tool list on failure.

    Either turns a tier bug into an agent that cannot author anything. Degrading to v1's behaviour
    is the only acceptable direction.
    """
    class _Hostile(_Req):
        @property
        def messages(self):
            raise RuntimeError("boom")

        @messages.setter
        def messages(self, _v):
            pass

    mw = TierMiddleware(AUTHORING)
    seen = {}
    mw.wrap_model_call(
        _Hostile(list(ALL_TOOLS), []), lambda r: seen.update(n={t.__name__ for t in r.tools})
    )
    assert seen["n"] == {t.__name__ for t in ALL_TOOLS}


def test_an_unknown_authoring_name_simply_stops_withholding_it():
    """A stale entry costs the saving, never correctness."""
    mw = TierMiddleware({"renamed_away"})
    seen = {}
    mw.wrap_model_call(_Req(list(ALL_TOOLS), [_Msg()]), lambda r: seen.update(n=len(r.tools)))
    assert seen["n"] == len(ALL_TOOLS)


# --------------------------------------------------------------------------------------
# Registry agreement — the class of bug that put three phantom tools in v1's prompt
# --------------------------------------------------------------------------------------

def test_every_withheld_name_is_a_real_authoring_tool():
    async def _lg():
        return [], []

    async def _ap(_ops):
        return {}

    built = {
        t.__name__
        for t in create_workflow_author_tools(
            workflow_id="w", load_graph=_lg, apply_operations=_ap
        )
    }
    assert AUTHORING_TOOL_NAMES == built


def test_no_read_tool_is_accidentally_withheld():
    async def _lg():
        return [], []

    read = {t.__name__ for t in create_workflow_read_tools(workflow_id="w", load_graph=_lg)}
    assert not (read & AUTHORING_TOOL_NAMES)


# --------------------------------------------------------------------------------------
# Tools
# --------------------------------------------------------------------------------------

def _run(coro):
    return asyncio.run(coro)


def test_reading_without_a_focused_workflow_explains_itself():
    async def _lg():
        return [], []

    outline = [t for t in create_workflow_read_tools(workflow_id=None, load_graph=_lg)][0]
    assert "error" in _run(outline())


def test_the_outline_is_built_from_the_graph_rows():
    async def _lg():
        return (
            [{"id": "n1", "type": "llm", "name": "Draft", "config": {}}],
            [{"source_node_id": "n1", "target_node_id": "n2", "source_port": "out"}],
        )

    outline = [t for t in create_workflow_read_tools(workflow_id="w", load_graph=_lg)][0]
    result = _run(outline())
    assert result["nodes"]["n1"]["connects_to"] == "n2"
    assert "config" not in result["nodes"]["n1"]


def test_an_empty_edit_batch_is_refused_rather_than_applied():
    calls = []

    async def _lg():
        return [], []

    async def _ap(ops):
        calls.append(ops)
        return {"applied": len(ops)}

    edit = create_workflow_author_tools(
        workflow_id="w", load_graph=_lg, apply_operations=_ap
    )[0]
    assert "error" in _run(edit([]))
    assert calls == []


def test_patching_an_ambiguous_string_never_reaches_the_write_path():
    """The refusal has to happen before the operation is queued — an ambiguous edit that gets
    applied and then reported as an error is the worst of both."""
    writes = []

    async def _lg():
        return [{"id": "n1", "type": "llm", "config": {"p": "same\nsame"}}], []

    async def _ap(ops):
        writes.append(ops)
        return {}

    patch = create_workflow_author_tools(
        workflow_id="w", load_graph=_lg, apply_operations=_ap
    )[1]
    assert "error" in _run(patch("n1", "p", "same", "x"))
    assert writes == []


def test_enter_build_mode_reports_the_reason_back():
    assert _run(enter_build_mode("add a summariser"))["reason"] == "add a summariser"
