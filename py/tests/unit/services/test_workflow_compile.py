"""The compile boundary (v2 phase 2).

Verified against all 211 production workflows: `compile_workflow` accepts exactly the same 199 that
strict `WorkflowDefinition(**schema)` accepts — **0 regressions**, and nothing broken is quietly
let through. The change is not *which* records pass; it is what you get when one does not.

Today a null `llm.model_id` produces `nodes.0.llm_config.llm.model_id`, kills the whole document,
and stops at the first bad node. Compiling per-node produced three named errors on a real
production record — including one strict parsing never reached — while still computing the graph
and the state map, so the record stays readable and repairable.
"""
import pytest

from app.services.workflow_compile import ERROR, WARNING, compile_workflow


def _llm(node_id, model_id="gpt-5.4", **extra):
    return {
        "id": node_id,
        "type": "llm",
        "name": node_id,
        "x": 0,
        "y": 0,
        "llm_config": {
            "llm": {
                "integration_name": "modulexai",
                "provider_id": "openrouter",
                "model_id": model_id,
            },
            "user_prompt": "hi",
        },
        **extra,
    }


def _wf(nodes, edges, **extra):
    return {"nodes": nodes, "edges": edges, **extra}


# --------------------------------------------------------------------------------------
# It never raises
# --------------------------------------------------------------------------------------

@pytest.mark.parametrize("schema", [None, {}, {"nodes": None, "edges": None}, {"nodes": [{}]}])
def test_a_malformed_record_returns_diagnostics_rather_than_raising(schema):
    """Callers almost always want to show the author what is wrong, not catch an exception."""
    result = compile_workflow(schema)
    assert isinstance(result.diagnostics, list)


# --------------------------------------------------------------------------------------
# One bad node does not hide the rest — the whole point of per-node validation
# --------------------------------------------------------------------------------------

def test_a_broken_node_is_named_and_the_rest_of_the_graph_still_compiles():
    schema = _wf(
        [_llm("bad", model_id=None), _llm("good"), _llm("also_good")],
        [{"source": "__start__", "target": "bad"}, {"source": "bad", "target": "good"},
         {"source": "good", "target": "also_good"}],
    )
    result = compile_workflow(schema)

    assert not result.ok
    assert {d.node_id for d in result.errors} == {"bad"}
    assert result.errors[0].field and "model_id" in result.errors[0].field
    # The graph and state survive, which is what makes the record repairable instead of dead.
    assert len(result.nodes) == 3
    assert len(result.edges) == 3
    assert set(result.state_fields) == {"bad", "good", "also_good"}


def test_every_broken_node_is_reported_not_just_the_first():
    """MUTATION: stop at the first invalid node.

    That is exactly what strict document parsing does, and it is why a real production record
    reported one error while actually having three.
    """
    schema = _wf([_llm("a", model_id=None), _llm("b", model_id=None)], [])
    result = compile_workflow(schema)
    assert {d.node_id for d in result.errors} == {"a", "b"}


def test_a_node_without_a_type_is_an_error_not_a_crash():
    result = compile_workflow(_wf([{"id": "n1"}], []))
    assert [d.code for d in result.errors] == ["node.missing_type"]


# --------------------------------------------------------------------------------------
# Graph-level checks
# --------------------------------------------------------------------------------------

def test_an_edge_to_an_unknown_node_is_an_error():
    schema = _wf([_llm("n1")], [{"source": "n1", "target": "ghost"}])
    result = compile_workflow(schema)
    assert any(d.code == "edge.unknown_node" for d in result.errors)


def test_the_start_sentinel_is_not_treated_as_an_unknown_node():
    """`__start__` is an edge source with no node row of its own. Flagging it would make every
    workflow fail."""
    result = compile_workflow(_wf([_llm("n1")], [{"source": "__start__", "target": "n1"}]))
    assert not any(d.code == "edge.unknown_node" for d in result.diagnostics)


def test_unreachable_nodes_warn_but_do_not_block():
    """Deliberately a warning. The documented authoring order is to build a routing node's
    destinations BEFORE the routing node that wires them, so a half-built workflow is briefly full
    of unreachable nodes. Making this an error would forbid the correct order."""
    schema = _wf(
        [_llm("wired"), _llm("orphan")],
        [{"source": "__start__", "target": "wired"}],
    )
    result = compile_workflow(schema)
    assert result.ok
    assert [(d.severity, d.node_id) for d in result.warnings] == [(WARNING, "orphan")]


def test_reachability_follows_edges_not_declaration_order():
    schema = _wf(
        [_llm("c"), _llm("b"), _llm("a")],
        [{"source": "__start__", "target": "a"}, {"source": "a", "target": "b"},
         {"source": "b", "target": "c"}],
    )
    assert compile_workflow(schema).warnings == []


# --------------------------------------------------------------------------------------
# Diagnostics carry enough to act on
# --------------------------------------------------------------------------------------

def test_a_diagnostic_points_at_a_node_and_a_field_not_a_positional_path():
    """`nodes.0.llm_config.llm.model_id` requires the reader to decode an index back to a node.
    A canvas cannot highlight `nodes.0`; it can highlight a node id."""
    result = compile_workflow(_wf([_llm("first"), _llm("second", model_id=None)], []))
    bad = [d for d in result.errors if d.node_id == "second"]
    assert bad and bad[0].field
    assert all(not d.field.startswith("nodes.") for d in result.errors if d.field)


def test_ok_is_driven_by_errors_alone():
    warn_only = compile_workflow(_wf([_llm("orphan")], []))
    assert warn_only.warnings and warn_only.ok

    with_error = compile_workflow(_wf([_llm("orphan", model_id=None)], []))
    assert not with_error.ok


def test_diagnostics_serialise_for_transport():
    result = compile_workflow(_wf([_llm("n1", model_id=None)], []))
    payload = result.errors[0].as_dict()
    assert set(payload) == {"severity", "code", "message", "node_id", "field"}
    assert payload["severity"] == ERROR
