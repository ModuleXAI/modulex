"""The composer's ability to AUTHOR the three types that replaced `conditional`.

Ported from the per-tool era. The original hazard is unchanged: a node type is authorable only if
several independent registries all list it, and every one of them fails silently when it does not.
What changed is which registries exist. There is no longer an `add_<type>_node` tool per type — the
batch editor takes a `node_type` and the model fetches the shape from `get_node_type_schema` — so
the "is there a tool for it" check is replaced by "does the schema lookup know it".

The operator-vocabulary check survives intact, and it is the one that earned this file: the palette
once advertised operators `ExpressionBranch` rejected, so choosing one returned HTTP 500 on save.
The schema `Literal` is the only authority; `static_knowledge.json` is a copy that cannot derive
itself and therefore has to be checked. (The system prompt used to be a third copy. It no longer
lists operators at all — the model is told to fetch the schema instead — which removes that copy
rather than guarding it.)
"""
from __future__ import annotations

import json
import pathlib
import typing

import pytest

from app.models.workflow_schemas import (
    NODE_TYPE_TO_CONFIG_FIELD,
    ROUTING_NODE_TYPES,
    ComparisonOperator,
)
from app.services.composer.composer_tools import _CONFIG_KEYS_TO_STRIP, routing_node_targets
from app.services.workflow_edit_ops import apply_operations

_ROUTING_TYPES = sorted(ROUTING_NODE_TYPES)
_OPERATORS = list(typing.get_args(ComparisonOperator))


def _static_knowledge() -> dict:
    path = pathlib.Path(__file__).resolve().parents[3] / "data/ai_knowledge/static_knowledge.json"
    return json.loads(path.read_text())


# ------------------------------------------------------------------ registries

@pytest.mark.parametrize("node_type", _ROUTING_TYPES)
def test_the_type_has_a_configuration_field(node_type):
    assert node_type in NODE_TYPE_TO_CONFIG_FIELD


@pytest.mark.parametrize("node_type", _ROUTING_TYPES)
def test_the_batch_editor_can_author_the_type(node_type):
    """Replaces "the builder has a tool to add the node". One tool now takes every type, so
    authorability means the batch editor routes the config into the right field."""
    schema, summary = apply_operations(
        {"nodes": [], "edges": []},
        [{"op": "add_node", "id": "n1", "node_type": node_type, "config": {"k": 1}}],
    )
    assert summary["added"] == ["n1"]
    assert schema["nodes"][0][NODE_TYPE_TO_CONFIG_FIELD[node_type]] == {"k": 1}


def test_the_deprecated_type_is_no_longer_offered():
    """`conditional` still resolves for reading stored rows, but nothing should author it."""
    assert "conditional" not in _ROUTING_TYPES


@pytest.mark.parametrize("node_type", _ROUTING_TYPES)
def test_the_static_knowledge_describes_the_type(node_type):
    entries = {e["type"] for e in _static_knowledge()["workflow_schema"]["node_types"]}
    assert node_type in entries


@pytest.mark.parametrize("node_type", _ROUTING_TYPES)
def test_the_root_level_config_key_is_stripped(node_type):
    assert NODE_TYPE_TO_CONFIG_FIELD[node_type] in _CONFIG_KEYS_TO_STRIP


# ------------------------------------------------------------------ operator vocabulary

def test_the_static_knowledge_offers_exactly_the_operators_the_schema_accepts():
    """The check this file exists for. `static_knowledge.json` is a hand-maintained copy of a
    vocabulary the schema `Literal` owns; drift between them is what produced a palette offering
    operators that returned HTTP 500 on save."""
    entry = next(
        e for e in _static_knowledge()["workflow_schema"]["node_types"] if e["type"] == "if_else"
    )
    allowed = entry["config_schema"]["expression_branches"]["item_schema"]["operator"]
    assert set(allowed["allowed_values"]) == set(_OPERATORS)


def test_the_prompt_no_longer_carries_a_third_copy_of_the_vocabulary():
    """Not a guard against drift — a guard against the copy coming BACK. The prompt used to
    restate every operator in prose, which is a copy nothing can derive and nothing was checking
    until the 500s appeared."""
    from app.services.composer.composer_graph_prompts import AUTHOR

    assert sum(op in AUTHOR for op in _OPERATORS) <= 1


# ------------------------------------------------------------------ target derivation

def test_if_else_targets_cover_both_the_branch_and_the_legacy_route_forms():
    targets = routing_node_targets(
        "if_else",
        {
            "expression_branches": [{"target": "a"}, {"target": "b"}],
            "routes": {"x": "c"},
            "default_target": "d",
        },
    )
    assert targets == ["a", "b", "c", "d"]


def test_a_target_named_twice_becomes_one_edge():
    """Two branches sharing a destination is ordinary. A duplicated edge is not."""
    targets = routing_node_targets(
        "if_else", {"expression_branches": [{"target": "a"}, {"target": "a"}]}
    )
    assert targets == ["a"]


def test_the_loop_body_end_is_not_an_outgoing_target():
    """`body_end` points BACK at the loop — an incoming edge, not one of its ports."""
    targets = routing_node_targets(
        "loop", {"body_target": "b1", "body_end": "b9", "exit_target": "after"}
    )
    assert "b9" not in targets


def test_a_non_routing_node_declares_no_targets():
    assert routing_node_targets("llm", {"target": "somewhere"}) == []
