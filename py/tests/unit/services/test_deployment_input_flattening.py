"""A published default must equal the value execution actually injects.

Workflow input is persisted nested — {"language": {"type": "string", "value":
"Turkish"}} — while the engine writes state channels from flat values. Schema
publication has always flattened (`_flatten_input_default`), so the contract
advertised `"Turkish"`. The MCP gateway and the Project runtime did not, so a
parameter the caller OMITTED arrived as the envelope dict: the workflow received
{"type": "string", "value": "Turkish"} where its own schema promised a string.

The defect only fires on omission — a supplied argument overrides the stored
default and looks correct — which is why it survived both surfaces unnoticed.
These tests pin the two halves against each other rather than testing either in
isolation, because each half was self-consistent while the pair disagreed.
"""

from __future__ import annotations

import pytest

from app.services.mcp.publication import derive_workflow_input_schema
from app.services.workflow_executor_service import flatten_deployment_input

pytestmark = pytest.mark.unit

_WORKFLOW_SCHEMA = {
    "nodes": [{"id": "llm_1", "type": "llm"}],
    "state_schema": {
        "fields": {
            "language": {"type": "string", "required": True},
            "research_topic": {"type": "string", "required": True},
            "max_items": {"type": "integer"},
            "llm_1": {"type": "string"},
        }
    },
}

# Exactly how the workflow editor persists deployment input.
_STORED_INPUT = {
    "language": {"type": "string", "value": "Turkish"},
    "research_topic": {"type": "string", "value": ""},
    "max_items": {"type": "integer", "value": 0},
}


# ------------------------------------------------- the contract/runtime pair


@pytest.mark.parametrize("field", ["language", "research_topic", "max_items"])
def test_advertised_default_equals_injected_value(field):
    """The regression itself: publication and execution must agree.

    Before the fix the left side was "Turkish" and the right side was
    {"type": "string", "value": "Turkish"}.
    """
    advertised = derive_workflow_input_schema(_WORKFLOW_SCHEMA, _STORED_INPUT)
    injected = flatten_deployment_input(_STORED_INPUT)

    assert advertised["properties"][field]["default"] == injected[field]


def test_injected_default_validates_against_its_own_published_schema():
    """An omitted parameter must satisfy the contract shown to the caller.

    Stronger than equality: it proves the merged body the engine receives could
    itself have been sent by a caller, which is what additionalProperties:false
    plus per-property typing actually promises.
    """
    from jsonschema import Draft202012Validator

    advertised = derive_workflow_input_schema(_WORKFLOW_SCHEMA, _STORED_INPUT)
    # The caller omits every parameter, so the body IS the stored defaults.
    body = {**flatten_deployment_input(_STORED_INPUT)}

    errors = list(Draft202012Validator(advertised).iter_errors(body))
    assert errors == [], [e.message for e in errors]


def test_caller_supplied_value_still_wins_over_the_flattened_default():
    """Flattening must not disturb precedence at the merge site."""
    defaults = flatten_deployment_input(_STORED_INPUT)
    merged = {**defaults, **{"language": "English"}}

    assert merged["language"] == "English"
    assert merged["research_topic"] == ""


# ----------------------------------------------------------- helper contract


def test_flatten_is_idempotent():
    once = flatten_deployment_input(_STORED_INPUT)
    assert flatten_deployment_input(once) == once


def test_already_flat_values_pass_through_untouched():
    flat = {"language": "Turkish", "max_items": 5, "tags": ["a"]}
    assert flatten_deployment_input(flat) == flat


@pytest.mark.parametrize(
    "value",
    [
        {"type": "string"},                    # no "value"
        {"value": "x"},                        # no "type"
        {"type": "string", "value": "x", "n": 1},  # extra keys -> still an envelope
    ],
)
def test_only_both_keys_present_is_treated_as_an_envelope(value):
    result = flatten_deployment_input({"field": value})["field"]
    if "type" in value and "value" in value:
        assert result == value["value"]
    else:
        assert result == value


def test_a_legitimate_object_parameter_is_the_known_cost():
    """Documents the one lossy case, shared with normalize_workflow_input.

    A workflow whose parameter genuinely holds an object carrying both keys is
    unwrapped. This is not new: the platform path and schema publication already
    behave this way, so the fix makes all three consistent rather than adding a
    hazard. Pinned so the trade-off is visible if it ever needs revisiting.
    """
    stored = {"payload": {"type": "invoice", "value": 42}}
    assert flatten_deployment_input(stored)["payload"] == 42


@pytest.mark.parametrize("empty", [None, {}, [], "not-a-dict"])
def test_missing_or_malformed_input_yields_an_empty_mapping(empty):
    assert flatten_deployment_input(empty) == {}
