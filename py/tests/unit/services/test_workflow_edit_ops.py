"""Composer edit operations (v2 phase 8, write path).

The property being protected everywhere below is that a batch is applied to a COPY and the caller
writes only if the whole thing worked. Half-applied batches leave a workflow the user has to repair
by hand — and they are what made v1's `apply_workflow_changes(add_nodes)` so confusing: it silently
ignored part of its input and still reported success.
"""
import pytest

from app.services.workflow_edit_ops import EditError, apply_operations


def _wf(nodes=None, edges=None):
    return {"nodes": nodes or [], "edges": edges or []}


def _add(node_id, node_type="llm", **kw):
    return {"op": "add_node", "id": node_id, "node_type": node_type, **kw}


# --------------------------------------------------------------------------------------
# All-or-nothing
# --------------------------------------------------------------------------------------

def test_the_source_document_is_never_mutated():
    """MUTATION: apply operations in place instead of to a deep copy.

    Then a batch that fails halfway leaves the caller holding a partially edited document it
    believes is untouched — and the caller is what decides whether to write.
    """
    original = _wf([{"id": "a", "type": "llm", "llm_config": {"k": 1}}])
    snapshot = {"nodes": [dict(original["nodes"][0])], "edges": []}
    apply_operations(original, [_add("b"), {"op": "update_node", "id": "a", "config": {"k": 2}}])
    assert original["nodes"][0]["llm_config"] == snapshot["nodes"][0]["llm_config"]
    assert len(original["nodes"]) == 1


def test_a_failure_mid_batch_raises_rather_than_returning_a_partial_document():
    with pytest.raises(EditError) as excinfo:
        apply_operations(_wf(), [_add("a"), {"op": "update_node", "id": "ghost"}])
    assert excinfo.value.index == 1
    assert excinfo.value.node_id == "ghost"


def test_an_unknown_operation_is_an_error_not_a_silent_skip():
    """A silently skipped operation is exactly the bug where the model believes it built something
    it did not."""
    with pytest.raises(EditError):
        apply_operations(_wf(), [{"op": "reticulate_splines"}])


# --------------------------------------------------------------------------------------
# add_node
# --------------------------------------------------------------------------------------

def test_adding_a_node_wires_it_and_records_it():
    schema, summary = apply_operations(
        _wf(), [_add("a", connect_from="__start__"), _add("b", connect_from="a")]
    )
    assert summary["added"] == ["a", "b"]
    assert summary["edges_added"] == 2
    assert {(e["source"], e["target"]) for e in schema["edges"]} == {("__start__", "a"), ("a", "b")}


def test_config_lands_in_the_type_specific_field():
    schema, _ = apply_operations(_wf(), [_add("a", "tool", config={"integration_name": "slack"})])
    assert schema["nodes"][0]["tool_config"] == {"integration_name": "slack"}


def test_a_new_node_starts_at_the_origin_for_layout_to_place():
    schema, _ = apply_operations(_wf(), [_add("a")])
    assert (schema["nodes"][0]["x"], schema["nodes"][0]["y"]) == (0, 0)


def test_a_duplicate_id_is_refused_with_the_alternative_named():
    with pytest.raises(EditError) as excinfo:
        apply_operations(_wf([{"id": "a", "type": "llm"}]), [_add("a")])
    assert "update_node" in excinfo.value.message


def test_the_start_sentinel_cannot_be_taken_as_a_node_id():
    with pytest.raises(EditError):
        apply_operations(_wf(), [_add("__start__")])


def test_connect_to_accepts_a_string_or_a_list():
    schema, _ = apply_operations(
        _wf([{"id": "x", "type": "llm"}, {"id": "y", "type": "llm"}]),
        [_add("a", connect_to="x"), _add("b", connect_to=["x", "y"])],
    )
    pairs = {(e["source"], e["target"]) for e in schema["edges"]}
    assert pairs == {("a", "x"), ("b", "x"), ("b", "y")}


# --------------------------------------------------------------------------------------
# update_node
# --------------------------------------------------------------------------------------

def test_config_merges_by_default():
    """A model editing one setting should not have to resend a config it was never shown in full —
    which, once large fields are references, is the normal case."""
    schema, _ = apply_operations(
        _wf([{"id": "a", "type": "llm", "llm_config": {"model_id": "m", "system_prompt": "long"}}]),
        [{"op": "update_node", "id": "a", "config": {"model_id": "n"}}],
    )
    assert schema["nodes"][0]["llm_config"] == {"model_id": "n", "system_prompt": "long"}


def test_merge_false_replaces_wholesale():
    schema, _ = apply_operations(
        _wf([{"id": "a", "type": "llm", "llm_config": {"model_id": "m", "extra": 1}}]),
        [{"op": "update_node", "id": "a", "config": {"model_id": "n"}, "merge": False}],
    )
    assert schema["nodes"][0]["llm_config"] == {"model_id": "n"}


# --------------------------------------------------------------------------------------
# remove_node
# --------------------------------------------------------------------------------------

def test_removing_a_middle_node_bridges_the_gap():
    """Without this the graph silently loses a path and the failure only shows up at run time."""
    schema, summary = apply_operations(
        _wf(
            [{"id": n, "type": "llm"} for n in ("a", "b", "c")],
            [{"source": "a", "target": "b"}, {"source": "b", "target": "c"}],
        ),
        [{"op": "remove_node", "id": "b"}],
    )
    assert {(e["source"], e["target"]) for e in schema["edges"]} == {("a", "c")}
    assert summary["removed"] == ["b"]


def test_reconnect_false_leaves_the_flow_severed():
    schema, _ = apply_operations(
        _wf(
            [{"id": n, "type": "llm"} for n in ("a", "b", "c")],
            [{"source": "a", "target": "b"}, {"source": "b", "target": "c"}],
        ),
        [{"op": "remove_node", "id": "b", "reconnect": False}],
    )
    assert schema["edges"] == []


def test_removing_a_node_that_does_not_exist_is_an_error():
    with pytest.raises(EditError):
        apply_operations(_wf(), [{"op": "remove_node", "id": "ghost"}])


# --------------------------------------------------------------------------------------
# connect / disconnect
# --------------------------------------------------------------------------------------

def test_connecting_to_a_missing_node_is_refused():
    with pytest.raises(EditError):
        apply_operations(
            _wf([{"id": "a", "type": "llm"}]), [{"op": "connect", "source": "a", "target": "ghost"}]
        )


def test_connecting_from_the_start_sentinel_is_allowed():
    schema, _ = apply_operations(
        _wf([{"id": "a", "type": "llm"}]),
        [{"op": "connect", "source": "__start__", "target": "a"}],
    )
    assert schema["edges"] == [{"source": "__start__", "target": "a"}]


def test_connecting_twice_does_not_duplicate_the_edge():
    schema, summary = apply_operations(
        _wf([{"id": "a", "type": "llm"}, {"id": "b", "type": "llm"}]),
        [
            {"op": "connect", "source": "a", "target": "b"},
            {"op": "connect", "source": "a", "target": "b"},
        ],
    )
    assert len(schema["edges"]) == 1
    assert summary["edges_added"] == 1


def test_disconnecting_an_edge_that_is_not_there_is_an_error():
    """Silently succeeding would let the model believe it removed a connection that still exists."""
    with pytest.raises(EditError):
        apply_operations(_wf(), [{"op": "disconnect", "source": "a", "target": "b"}])


# --------------------------------------------------------------------------------------
# set_node_field — the landing point for patch_node_text
# --------------------------------------------------------------------------------------

def test_setting_a_top_level_field():
    schema, _ = apply_operations(
        _wf([{"id": "a", "type": "llm", "llm_config": {"system_prompt": "old"}}]),
        [{"op": "set_node_field", "id": "a", "field": "system_prompt", "value": "new"}],
    )
    assert schema["nodes"][0]["llm_config"]["system_prompt"] == "new"


def test_setting_a_nested_field():
    schema, _ = apply_operations(
        _wf([{"id": "a", "type": "agent", "agent_config": {"messages": [{"content": "old"}]}}]),
        [{"op": "set_node_field", "id": "a", "field": "messages.0.content", "value": "new"}],
    )
    assert schema["nodes"][0]["agent_config"]["messages"][0]["content"] == "new"


def test_a_bad_field_path_is_an_error_rather_than_creating_junk():
    with pytest.raises(EditError):
        apply_operations(
            _wf([{"id": "a", "type": "agent", "agent_config": {"messages": []}}]),
            [{"op": "set_node_field", "id": "a", "field": "messages.9.content", "value": "x"}],
        )


def test_setting_a_field_on_a_node_with_no_config_yet_creates_the_path():
    schema, _ = apply_operations(
        _wf([{"id": "a", "type": "llm"}]),
        [{"op": "set_node_field", "id": "a", "field": "system_prompt", "value": "hi"}],
    )
    assert schema["nodes"][0]["llm_config"]["system_prompt"] == "hi"
