"""Deriving the state field map instead of storing it (v2 phase 2).

The thing being protected here is a negative result. Most of the stored map is a repeated default
and can be derived — but a small authored remainder cannot, and deriving it away would silently
turn an accumulating list into a last-value-wins field with nothing failing. Every test below
either pins that remainder or pins the default it must survive.

Equivalence was proven against all 110 production workflows that have state: 875 stored fields
reproduce as 875 derived fields with **0 behaviour differences**, and only **10** of them need to
be stored at all.
"""
import pytest

from app.services.workflow_state_derivation import (
    REDUCER_REPLACE,
    derive_state_fields,
    effective_annotation,
    extract_state_overrides,
    stored_state_fields,
)


# --------------------------------------------------------------------------------------
# Derivation
# --------------------------------------------------------------------------------------

def test_every_node_gets_an_output_field():
    fields = derive_state_fields(node_ids=["n1", "n2"])
    assert set(fields) == {"n1", "n2"}
    assert all(f["reducer"] == REDUCER_REPLACE for f in fields.values())


def test_input_parameter_declarations_are_kept_verbatim():
    """Authored, not derivable: the value bag on `workflows.input` holds values, not types."""
    declared = {"topic": {"type": "string", "description": "What to research", "required": True}}
    fields = derive_state_fields(node_ids=["n1"], input_parameters=declared)
    assert fields["topic"] == declared["topic"]


def test_an_override_beats_the_derived_default():
    """MUTATION: apply overrides BEFORE the node defaults.

    Then the default would overwrite the accumulate declaration and 10 production fields would
    quietly start replacing instead of accumulating — with no error anywhere.
    """
    fields = derive_state_fields(
        node_ids=["n1"], state_overrides={"n1": {"type": "array", "reducer": "add"}}
    )
    assert fields["n1"] == {"type": "array", "reducer": "add"}


def test_a_node_id_never_overwrites_an_input_parameter_of_the_same_name():
    """Input parameters and node outputs share one flat namespace, so a collision is possible.
    The authored declaration has to win — the derived default carries no information."""
    declared = {"n1": {"type": "string", "required": True}}
    fields = derive_state_fields(node_ids=["n1"], input_parameters=declared)
    assert fields["n1"] == declared["n1"]


# --------------------------------------------------------------------------------------
# Extracting the authored remainder from a stored document
# --------------------------------------------------------------------------------------

def _schema(nodes, fields):
    return {"nodes": nodes, "state_schema": {"fields": fields}}


def test_only_non_default_reducers_on_node_ids_are_kept():
    schema = _schema(
        [{"id": "a"}, {"id": "b"}],
        {
            "a": {"type": "string", "reducer": "none"},      # the repeated default
            "b": {"type": "array", "reducer": "add"},        # authored
            "topic": {"type": "string"},                     # an input parameter, not a node
        },
    )
    assert extract_state_overrides(schema) == {"b": {"type": "array", "reducer": "add"}}


def test_the_real_production_shape_round_trips():
    """The exact shape found in production: an `agent` node declaring an accumulating list, in a
    workflow with no loop at all — which is why loop membership cannot be used to derive it."""
    schema = _schema(
        [{"id": "xuxje1tAGM", "type": "agent"}, {"id": "other", "type": "agent"}],
        {
            "xuxje1tAGM": {"type": "array", "reducer": "add"},
            "other": {"type": "string", "reducer": "none"},
        },
    )
    overrides = extract_state_overrides(schema)
    fields = derive_state_fields(node_ids=["xuxje1tAGM", "other"], state_overrides=overrides)
    assert effective_annotation(fields["xuxje1tAGM"]) == "array/add"
    assert effective_annotation(fields["other"]) == REDUCER_REPLACE


def test_a_missing_reducer_key_reads_as_the_default():
    schema = _schema([{"id": "a"}], {"a": {"type": "string"}})
    assert extract_state_overrides(schema) == {}


def test_stored_fields_of_an_empty_document_is_empty_not_an_error():
    assert stored_state_fields({}) == {}
    assert stored_state_fields({"state_schema": None}) == {}


# --------------------------------------------------------------------------------------
# What "behaviourally equivalent" means
# --------------------------------------------------------------------------------------

@pytest.mark.parametrize("declared_type", ["string", "object", "array", "integer"])
def test_declared_type_is_inert_while_the_reducer_is_the_default(declared_type):
    """LangGraph reads annotations to find state keys and reducers; it does not enforce the type
    at runtime. That is why a node absent from the stored map already gets a bare `Any` today and
    works, and it is what makes dropping 598 declared types a no-op."""
    assert effective_annotation({"type": declared_type, "reducer": "none"}) == REDUCER_REPLACE


def test_declared_type_is_load_bearing_once_a_reducer_exists():
    """With a real reducer the type selects which smart reducer gets built, so it stops being
    decoration and has to be compared."""
    assert effective_annotation({"type": "array", "reducer": "add"}) != effective_annotation(
        {"type": "object", "reducer": "add"}
    )
