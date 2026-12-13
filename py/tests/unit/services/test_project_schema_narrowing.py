"""The published input contract must not advertise node-output channels.

ModuleX state channels serve double duty: some are request parameters, and one
per node holds that node's output. derive_workflow_input_schema maps ALL of them
to properties, and the schema is additionalProperties:false — so anything listed
is something a caller may send. For MCP that is bounded (callers are the org's
own service principals); a Project endpoint is called by the customer's arbitrary
end-users, so a caller could pre-seed a node's result before the node ran.
"""

from __future__ import annotations

import pytest

from app.services.projects.runtime import narrow_to_input_parameters

pytestmark = pytest.mark.unit

_WORKFLOW = {
    "nodes": [{"id": "llm_1", "type": "llm"}, {"id": "http_2", "type": "http"}],
    "edges": [],
}

_DERIVED = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "properties": {
        "question": {"type": "string"},
        "locale": {"type": "string", "default": "en"},
        "llm_1": {"type": "object"},   # node output channel
        "http_2": {"type": "object"},  # node output channel
    },
    "required": ["question", "llm_1"],
    "additionalProperties": False,
}


def test_node_output_channels_are_removed():
    narrowed = narrow_to_input_parameters(_DERIVED, _WORKFLOW)
    assert set(narrowed["properties"]) == {"question", "locale"}


def test_real_input_parameters_survive_with_their_defaults():
    narrowed = narrow_to_input_parameters(_DERIVED, _WORKFLOW)
    assert narrowed["properties"]["locale"]["default"] == "en"
    assert narrowed["additionalProperties"] is False


def test_required_is_pruned_of_removed_channels():
    """A node id left in `required` would make every call fail validation."""
    narrowed = narrow_to_input_parameters(_DERIVED, _WORKFLOW)
    assert narrowed["required"] == ["question"]


def test_required_disappears_when_nothing_required_survives():
    schema = {
        "type": "object",
        "properties": {"llm_1": {"type": "object"}},
        "required": ["llm_1"],
        "additionalProperties": False,
    }
    narrowed = narrow_to_input_parameters(schema, _WORKFLOW)
    assert narrowed["properties"] == {}
    assert "required" not in narrowed


def test_the_original_schema_is_not_mutated():
    """derive_workflow_input_schema's output is hashed into schema_sha256 for
    published MCP tools; narrowing must be a copy, never in place."""
    before = {k: dict(v) for k, v in _DERIVED["properties"].items()}
    narrow_to_input_parameters(_DERIVED, _WORKFLOW)
    assert {k: dict(v) for k, v in _DERIVED["properties"].items()} == before
    assert _DERIVED["required"] == ["question", "llm_1"]


def test_a_workflow_with_no_nodes_is_left_alone():
    schema = {"type": "object", "properties": {"a": {"type": "string"}}}
    assert narrow_to_input_parameters(schema, {"nodes": []}) is schema


def test_none_schema_is_passed_through():
    assert narrow_to_input_parameters(None, _WORKFLOW) is None


# --- end-to-end: derive -> narrow, the pipeline the API actually serves -------
# The isolated tests above pin narrowing. These pin the CHAIN, which is what a
# consumer sees, so "required went missing" can be attributed to the right half.


def _derived_then_narrowed(fields: dict, deployment_input: dict, nodes=()):
    from app.services.mcp.publication import derive_workflow_input_schema

    workflow = {
        "metadata": {"name": "W"},
        "nodes": list(nodes),
        "edges": [],
        "state_schema": {"fields": fields},
    }
    return narrow_to_input_parameters(
        derive_workflow_input_schema(workflow, deployment_input), workflow
    )


def test_a_mandatory_parameter_survives_the_whole_pipeline():
    """A field marked required with no default anywhere must reach the caller as
    required — including when a node-output channel is stripped alongside it."""
    served = _derived_then_narrowed(
        {
            "research_topic": {"type": "string", "required": True},
            "llm_1": {"type": "object"},
        },
        {},
        nodes=[{"id": "llm_1"}],
    )
    assert served["required"] == ["research_topic"]
    assert set(served["properties"]) == {"research_topic"}


def test_a_deployment_supplied_value_makes_a_parameter_optional_and_shows_it():
    """A field the deployment already carries a value for is genuinely optional
    for the caller — and the served property exposes that value, so a consumer
    can say WHY it is optional rather than just that it is."""
    served = _derived_then_narrowed(
        {"language": {"type": "string", "required": True}},
        {"language": {"type": "string", "value": "Turkish"}},
    )
    assert "required" not in served
    assert served["properties"]["language"]["default"] == "Turkish"


def test_a_field_level_default_also_makes_it_optional():
    served = _derived_then_narrowed(
        {"language": {"type": "string", "required": True, "default": "English"}}, {}
    )
    assert "required" not in served
    assert served["properties"]["language"]["default"] == "English"
