"""The two node types that sit at the edges of execution: one never runs, one ends the run.

`note` is the harder of the two to get right, because every failure mode is a workflow that stops
working for a reason nobody would connect to leaving a comment on a canvas:

  * reaching the node factory      → "Unsupported node type" at run time
  * counted in reachability        → a permanent warning about your own comments
  * given a state field            → `{{myNote}}` advertised as referenceable, resolving to nothing
  * left in the predecessor map    → a fan-in guard waiting on a node that never executes

`response` is the first typed exit the system has had. A run that never reaches one must keep
returning exactly what it returned before, or adding the type would change every existing
deployment's output — which is why the whole feature is opt-in from the graph's side.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.models.workflow_schemas import NON_EXECUTING_NODE_TYPES, WorkflowDefinition
from app.services import checkpointer_service
from app.services.workflow_compile import compile_workflow
from app.services.workflow_composer_view import build_outline
from app.services.workflow_engine import (
    WORKFLOW_RESPONSE_KEY,
    NodeFunctionFactory,
    WorkflowBuilder,
)
from app.services.workflow_graph_projection import project_schema


def _node(node_id, node_type, **extra):
    return {"id": node_id, "type": node_type, "x": 0, "y": 0, **extra}


def _passthrough(node_id, **extra):
    return _node(node_id, "transformer",
                 transformer_config={"source": "{{payload}}", "operations": []}, **extra)


def _workflow(nodes, edges):
    return WorkflowDefinition.model_validate({
        "metadata": {"name": "t"},
        "state_schema": {"fields": {"payload": {"type": "string"}}},
        "nodes": nodes,
        "edges": edges,
    })


async def _build(workflow_def, monkeypatch):
    async def _no_checkpointer(_bind):
        return None

    monkeypatch.setattr(checkpointer_service, "get_checkpointer", _no_checkpointer)
    builder = WorkflowBuilder(db=SimpleNamespace(bind=None), organization_id="o", user_id="u")
    compiled = await builder.build_workflow(workflow_def)
    return compiled.builder


def _factory():
    """The response builder lives on the node factory, like every other per-node builder."""
    return NodeFunctionFactory(
        db=SimpleNamespace(bind=None), organization_id="o", user_id="u", run_id=None,
        redis_service=None,
    )


def _annotated_schema(text="load-bearing: a customer integration reads this branch"):
    return {
        "nodes": [
            _passthrough("a"),
            _node("n1", "note", note_config={"text": text}),
        ],
        "edges": [{"source": "__start__", "target": "a"}],
    }


# --------------------------------------------------------------------------- note: stays out

@pytest.mark.asyncio
async def test_a_note_never_becomes_a_graph_node(monkeypatch):
    graph = await _build(_workflow(**{
        "nodes": [_passthrough("a"), _node("n1", "note", note_config={"text": "hi"})],
        "edges": [{"source": "__start__", "target": "a"}],
    }), monkeypatch)

    assert "a" in graph.nodes
    assert "n1" not in graph.nodes


@pytest.mark.asyncio
async def test_a_note_does_not_stop_a_workflow_building(monkeypatch):
    """The failure this guards is total: the node factory raises on an unknown type, so one
    annotation would make the whole workflow unrunnable."""
    graph = await _build(_workflow(**{
        "nodes": [_passthrough("a"), _passthrough("b"),
                  _node("n1", "note", note_config={"text": "why b exists"})],
        "edges": [{"source": "__start__", "target": "a"}, {"source": "a", "target": "b"}],
    }), monkeypatch)

    assert ("a", "b") in graph.edges


def test_a_note_is_not_reported_unreachable():
    """It has no path from anywhere by design, so counting it would make every commented workflow
    permanently warn about its own comments."""
    compiled = compile_workflow(_annotated_schema())
    unreachable = {d.node_id for d in compiled.diagnostics if d.code == "node.unreachable"}

    assert "n1" not in unreachable


def test_a_note_is_not_advertised_as_a_referenceable_value():
    """Every node id becomes a state field named after it — an output other nodes may reference.
    A note produces no output, so publishing one would offer `{{n1}}` to the canvas and the
    composer as something they could read."""
    compiled = compile_workflow(_annotated_schema())

    assert "a" in compiled.state_fields
    assert "n1" not in compiled.state_fields


def test_a_note_still_compiles_the_workflow_cleanly():
    compiled = compile_workflow(_annotated_schema())
    assert compiled.ok, [d.as_dict() for d in compiled.errors]


# --------------------------------------------------------------------------- note: stays visible

def test_the_composer_reads_the_annotation():
    """The reason the type exists. "Don't touch this branch, a customer depends on it" is intent
    that lives nowhere else — not in the graph, not in the code, not in git."""
    nodes, edges = project_schema(_annotated_schema())
    outline = build_outline(nodes, edges)

    assert "n1" in outline["nodes"]
    assert "customer integration" in outline["nodes"]["n1"]["annotation"]["author_text"]


def test_the_annotation_is_labelled_as_authored_text_not_emitted_as_a_bare_field():
    """It is the only free prose in the always-read view, and anyone who can write the schema can
    put it there — including the collaborative layer, which does not validate. The composer holds
    credential and tool-execution tools, so authored text must not arrive looking like a
    structural fact."""
    nodes, edges = project_schema(_annotated_schema())
    entry = build_outline(nodes, edges)["nodes"]["n1"]

    assert set(entry["annotation"]) == {"author_text"}
    assert "text" not in entry


def test_a_long_annotation_is_truncated_like_every_other_large_value():
    nodes, edges = project_schema(_annotated_schema(text="x" * 5000))
    entry = build_outline(nodes, edges)["nodes"]["n1"]

    assert len(entry["annotation"]["author_text"]) < 200


def test_an_empty_note_costs_nothing_in_the_outline():
    nodes, edges = project_schema(_annotated_schema(text=""))
    assert "annotation" not in build_outline(nodes, edges)["nodes"]["n1"]


def test_the_registry_and_the_engine_agree_on_what_never_executes():
    assert "note" in NON_EXECUTING_NODE_TYPES


# --------------------------------------------------------------------------- response

@pytest.mark.asyncio
async def test_a_response_resolves_references_and_passes_literals_through():
    builder = _factory()
    node = WorkflowDefinition.model_validate({
        "metadata": {"name": "t"}, "state_schema": {"fields": {}},
        "nodes": [_node("r", "response", response_config={
            "status_code": 201,
            "headers": {"X-Source": "modulex"},
            "body": {"summary": "{{step.text}}", "version": 2},
        })],
        "edges": [],
    }).nodes[0]

    result = await builder._create_response_node(node)({"step": {"text": "done"}})
    payload = result[WORKFLOW_RESPONSE_KEY]

    assert payload["status_code"] == 201
    assert payload["body"] == {"summary": "done", "version": 2}
    assert payload["headers"] == {"X-Source": "modulex"}


@pytest.mark.asyncio
async def test_an_unresolvable_reference_lands_as_none_rather_than_failing_the_run():
    """A response naming a missing field is more useful to a caller than a 500 at the last step,
    after the run has already spent everything it was going to spend."""
    builder = _factory()
    node = WorkflowDefinition.model_validate({
        "metadata": {"name": "t"}, "state_schema": {"fields": {}},
        "nodes": [_node("r", "response", response_config={"body": {"x": "{{nope.field}}"}})],
        "edges": [],
    }).nodes[0]

    result = await builder._create_response_node(node)({})
    assert result[WORKFLOW_RESPONSE_KEY]["body"] == {"x": None}


@pytest.mark.asyncio
async def test_the_whole_state_is_opt_in():
    """Including it by default would make declaring a body pointless — and every existing
    deployment already receives the full state, so this is the field that keeps them unchanged."""
    builder = _factory()

    def _node_def(passthrough):
        return WorkflowDefinition.model_validate({
            "metadata": {"name": "t"}, "state_schema": {"fields": {}},
            "nodes": [_node("r", "response", response_config={
                "body": {"only": "this"}, "passthrough_state": passthrough})],
            "edges": [],
        }).nodes[0]

    lean = await builder._create_response_node(_node_def(False))({"secret": "s"})
    full = await builder._create_response_node(_node_def(True))({"secret": "s"})

    assert "state" not in lean[WORKFLOW_RESPONSE_KEY]
    assert full[WORKFLOW_RESPONSE_KEY]["state"]["secret"] == "s"


@pytest.mark.asyncio
async def test_a_response_publishes_under_a_well_known_key_as_well_as_its_node_id(monkeypatch):
    """Two branches can end in different responses, so a caller reading the result must not have
    to know which one ran."""
    builder = _factory()
    node = WorkflowDefinition.model_validate({
        "metadata": {"name": "t"}, "state_schema": {"fields": {}},
        "nodes": [_node("r", "response", response_config={"body": {"a": 1}})],
        "edges": [],
    }).nodes[0]

    result = await builder._create_response_node(node)({})
    assert result["r"] == result[WORKFLOW_RESPONSE_KEY]


@pytest.mark.asyncio
async def test_a_response_node_builds_into_the_graph(monkeypatch):
    graph = await _build(_workflow(**{
        "nodes": [_passthrough("a"), _node("r", "response", response_config={"body": {}})],
        "edges": [{"source": "__start__", "target": "a"}, {"source": "a", "target": "r"}],
    }), monkeypatch)

    assert "r" in graph.nodes
    assert ("a", "r") in graph.edges
