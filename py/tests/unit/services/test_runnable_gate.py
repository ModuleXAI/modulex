"""The compile boundary as the gate it was built to be.

Phase 2 moved typed validation off the write path and into `compile_workflow`, on the stated
premise that "write time WARNS, compile time GATES: a record that does not compile cannot run or
deploy". The boundary was built and then reached from exactly one place — the composer's write
path. Every actual run still parsed the whole document with `WorkflowDefinition(**schema)`:

    /workflows/run · /workflows/resume · the scheduler worker · the MCP gateway · a project runtime

So the promise held nowhere it mattered. That is why the twelve production workflows which cannot
be parsed report `nodes.3.llm_config.llm.model_id` rather than naming the node — and why nothing
records the reason when a *schedule* fires one unattended.

What this does NOT change is which workflows run. `compile_workflow` rejects exactly the same
records the whole-document parse rejects — verified identical across all 211 production workflows.
The change is entirely in whether the author can act on the answer.
"""
from __future__ import annotations

import pytest

from app.models.workflow_schemas import WorkflowDefinition
from app.services.workflow_compile import (
    WorkflowNotRunnable,
    compile_workflow,
    load_runnable_definition,
)

LLM = {"prompt": "x", "llm": {"integration_name": "i", "provider_id": "p", "model_id": "m"}}


def _schema(nodes, edges=None):
    return {
        "metadata": {"name": "t"},
        "state_schema": {"fields": {}},
        "nodes": nodes,
        "edges": edges if edges is not None else [{"source": "__start__", "target": nodes[0]["id"]}],
    }


def _llm_node(node_id, **overrides):
    config = {**LLM, **overrides}
    return {"id": node_id, "type": "llm", "x": 0, "y": 0, "llm_config": config}


# --------------------------------------------------------------------------- acceptance

def test_a_valid_record_yields_the_same_definition_the_engine_always_received():
    schema = _schema([_llm_node("a")])
    definition = load_runnable_definition(schema)

    assert isinstance(definition, WorkflowDefinition)
    assert definition.metadata.name == "t"
    assert [n.id for n in definition.nodes] == ["a"]


def test_the_gate_accepts_exactly_what_the_whole_document_parse_accepts():
    """The property that makes this safe to put in front of every run: it is not stricter."""
    cases = [
        _schema([_llm_node("a")]),
        _schema([{"id": "a", "type": "llm", "x": 0, "y": 0,
                  "llm_config": {**LLM, "llm": {**LLM["llm"], "model_id": None}}}]),
        _schema([{"id": "a", "type": "transformer", "x": 0, "y": 0}]),
    ]
    for schema in cases:
        try:
            WorkflowDefinition(**schema)
            parses = True
        except Exception:
            parses = False
        try:
            load_runnable_definition(schema)
            gated = True
        except WorkflowNotRunnable:
            gated = False
        assert parses == gated, schema["nodes"][0]


# --------------------------------------------------------------------------- the actual value

def test_a_refusal_names_the_node_and_the_field():
    """The whole point. `nodes.0.llm_config.llm.model_id` tells an author which position in an
    array they cannot see; a node id is something they can find on the canvas."""
    broken = {"id": "summarise_step", "type": "llm", "x": 0, "y": 0,
              "llm_config": {**LLM, "llm": {**LLM["llm"], "model_id": None}}}

    with pytest.raises(WorkflowNotRunnable) as excinfo:
        load_runnable_definition(_schema([broken]))

    summary = excinfo.value.summary()
    assert "summarise_step" in summary
    assert "model_id" in summary


def test_every_broken_node_is_reported_not_just_the_first():
    """A whole-document parse stops at the first problem, so repairing a workflow with three broken
    nodes took three round trips through the run endpoint."""
    nodes = [
        {"id": f"n{i}", "type": "llm", "x": 0, "y": 0,
         "llm_config": {**LLM, "llm": {**LLM["llm"], "model_id": None}}}
        for i in range(3)
    ]
    with pytest.raises(WorkflowNotRunnable) as excinfo:
        load_runnable_definition(_schema(nodes))

    reported = {d.node_id for d in excinfo.value.diagnostics}
    assert reported == {"n0", "n1", "n2"}


def test_the_refusal_is_machine_readable_for_a_client_that_wants_to_highlight():
    with pytest.raises(WorkflowNotRunnable) as excinfo:
        load_runnable_definition(_schema([
            {"id": "a", "type": "llm", "x": 0, "y": 0,
             "llm_config": {**LLM, "llm": {**LLM["llm"], "model_id": None}}}
        ]))

    payload = excinfo.value.as_dict()
    assert payload["error"]
    assert payload["diagnostics"][0]["node_id"] == "a"
    assert payload["diagnostics"][0]["field"]
    assert payload["diagnostics"][0]["severity"] == "error"


def test_a_warning_alone_does_not_block_a_run():
    """Unreachable nodes warn, because building destinations before the routing node that wires
    them is the documented authoring order. Gating on warnings would refuse to run a workflow that
    is merely half-arranged."""
    schema = _schema([_llm_node("a"), _llm_node("orphan")],
                     edges=[{"source": "__start__", "target": "a"}])
    compiled = compile_workflow(schema)

    assert any(d.code == "node.unreachable" for d in compiled.warnings)
    assert load_runnable_definition(schema) is not None


# --------------------------------------------------------------------------- wiring

def test_every_run_surface_goes_through_the_gate():
    """A registry check, because the defect this fixes was not a wrong gate — it was five run
    surfaces that never reached one. A new surface added without it fails silently in exactly the
    same way, so the list is asserted rather than trusted."""
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[3]
    surfaces = {
        "app/api/workflows.py": 3,          # /run (two branches) and /resume
        "app/workers/tasks/scheduler_tasks.py": 1,
        "app/services/mcp/gateway.py": 1,
        "app/api/project_runtime.py": 1,
        "app/services/workflow_engine.py": 1,   # a sub-workflow node running its child
    }
    # Both names are the same gate: `load_runnable_definition` is a wrapper that discards the
    # resolved trigger id, and a surface that writes a run row calls `load_runnable_entry` to keep
    # it. Counting only one of them is how this check went blind the first time the gate grew a
    # second entry point — it kept passing while two of these surfaces no longer matched it.
    gates = ("load_runnable_definition(", "load_runnable_entry(")
    for relative, expected in surfaces.items():
        source = (root / relative).read_text()
        found = sum(source.count(gate) for gate in gates)
        assert found >= expected, f"{relative}: {found} call sites, expected at least {expected}"


def test_an_uncompilable_workflow_is_a_client_error_not_a_server_fault():
    """Registered centrally, or the catch-all handler reports it as a 500 with no detail — which
    is what a project's caller saw."""
    from app.main import app

    handled = {exc.__name__ for exc in app.exception_handlers if isinstance(exc, type)}
    assert "WorkflowNotRunnable" in handled
