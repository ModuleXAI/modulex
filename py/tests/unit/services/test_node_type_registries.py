"""Every place a node type must be listed, checked from ONE source of truth.

Adding a node type means touching six independent registries, and **missing any one fails
differently and quietly** — none of them raise:

  * `NodeType` missing            → the payload is rejected with a Pydantic enum error
  * `NODE_TYPE_TO_CONFIG_FIELD`   → config silently lands nowhere and the node runs unconfigured
  * a `NodeDefinition` field slot → same, from the other direction
  * `CONFIG_FIELD_BY_TYPE`        → the projection reads an empty config, so the canvas and the
                                    composer see a node with no settings at all
  * `static_knowledge.json`       → the model is told "Unknown node type" when it asks for the shape
  * the palette in `api/workflows.py` → the type cannot be dragged onto a canvas
  * the `get_node_type_schema` Literal → the model cannot even ask about it

The per-type version of this test (`test_composer_files_node_authoring.py`) was written after a
Files node reached production authorable in some registries and not others. This is the general
form: it enumerates from `NodeType` so a type added to the enum and nowhere else cannot pass, which
is the direction the omission actually happens in.

Types that are deliberately absent from a given registry are listed as explicit exemptions with a
reason. An exemption is a decision; silence is a bug.
"""
from __future__ import annotations

import json
import pathlib
import re

import pytest

from app.models.workflow_schemas import (
    LEGACY_CONDITIONAL_NODE_TYPE,
    NODE_TYPE_TO_CONFIG_FIELD,
    NodeDefinition,
    NodeType,
)

_PY_ROOT = pathlib.Path(__file__).resolve().parents[3]


def _live_types() -> set[str]:
    """Every node type a user can author today, minus the deprecated alias.

    `conditional` is excluded everywhere: it is rewritten to one of the three replacement types by
    NodeDefinition's read-time normalizer, so nothing downstream of validation ever observes it.
    """
    return {member.value for member in NodeType} - {LEGACY_CONDITIONAL_NODE_TYPE}


def _static_knowledge() -> dict:
    path = _PY_ROOT / "data/ai_knowledge/static_knowledge.json"
    return json.loads(path.read_text())


def _palette_types() -> set[str]:
    from app.api.workflows import NODE_DEFAULT_SCHEMAS

    return set(NODE_DEFAULT_SCHEMAS)


def _schema_tool_literal() -> set[str]:
    """The `node_type` Literal on `get_node_type_schema`, read off the live annotation.

    Read from the function rather than from source text: the tool is built inside a closure, so a
    text scan would pin the wrong thing the moment it moves.
    """
    import typing

    from app.services.composer import composer_tools

    source = (_PY_ROOT / "app/services/composer/composer_tools.py").read_text()
    match = re.search(
        r"def get_node_type_schema\(\s*node_type: Literal\[(.*?)\]\s*\)", source, re.S
    )
    assert match, "get_node_type_schema's Literal could not be located"
    return set(re.findall(r'"([a-z_]+)"', match.group(1)))


# --------------------------------------------------------------------------- config plumbing

def test_every_type_declares_where_its_config_lives():
    missing = _live_types() - set(NODE_TYPE_TO_CONFIG_FIELD)
    assert not missing, f"NODE_TYPE_TO_CONFIG_FIELD is missing: {sorted(missing)}"


def test_every_config_field_has_a_slot_on_the_node():
    """Without the field, a validated NodeDefinition drops the config silently — the node saves
    clean and fails only when a graph is built from it."""
    slots = set(NodeDefinition.model_fields)
    missing = {
        node_type: field
        for node_type, field in NODE_TYPE_TO_CONFIG_FIELD.items()
        if field not in slots
    }
    assert not missing, f"NodeDefinition has no field for: {missing}"


def test_the_read_path_strips_every_types_root_level_config():
    """`_sanitize_node_configs` normalises a node whose config landed at the root instead of
    nested. It was a hand-written list of thirteen keys, so a fourteenth type was served in the
    shape the function exists to remove — and nothing failed, because both shapes parse.

    Pinned as a derivation rather than a comparison: the list must never be independently editable
    again.
    """
    from app.services.composer.composer_tools import _CONFIG_KEYS_TO_STRIP

    assert _CONFIG_KEYS_TO_STRIP == set(NODE_TYPE_TO_CONFIG_FIELD.values())


def test_the_projection_agrees_about_config_fields():
    """Duplicated on purpose — a tolerant projection must not import a strict validator — which is
    only safe while something checks it."""
    from app.services.workflow_graph_projection import CONFIG_FIELD_BY_TYPE

    assert CONFIG_FIELD_BY_TYPE == NODE_TYPE_TO_CONFIG_FIELD


# --------------------------------------------------------------------------- model-facing

# A node type is exempt from the model-facing registries only when the model must never author it.
_KNOWLEDGE_EXEMPT: dict[str, str] = {}


def test_the_model_can_learn_every_types_shape():
    """`static_knowledge.json` is what `get_node_type_schema` answers from. A type absent here is
    reported to the model as 'Unknown node type' even when everything else is wired."""
    described = {entry["type"] for entry in _static_knowledge()["workflow_schema"]["node_types"]}
    missing = _live_types() - described - set(_KNOWLEDGE_EXEMPT)
    assert not missing, f"static_knowledge.json does not describe: {sorted(missing)}"


def test_the_model_can_ask_about_every_type_it_is_taught():
    """The Literal gates the question, the knowledge file gates the answer. A type in one and not
    the other is a dead end in whichever direction is missing."""
    described = {entry["type"] for entry in _static_knowledge()["workflow_schema"]["node_types"]}
    literal = _schema_tool_literal()

    assert not (described - literal), f"described but unaskable: {sorted(described - literal)}"
    assert not (literal - described), f"askable but undescribed: {sorted(literal - described)}"


def test_no_described_type_points_at_a_config_key_that_does_not_exist():
    for entry in _static_knowledge()["workflow_schema"]["node_types"]:
        node_type, config_key = entry["type"], entry.get("config_key")
        if node_type not in NODE_TYPE_TO_CONFIG_FIELD:
            continue
        assert config_key == NODE_TYPE_TO_CONFIG_FIELD[node_type], (
            f"{node_type}: knowledge says {config_key!r}, "
            f"registry says {NODE_TYPE_TO_CONFIG_FIELD[node_type]!r}"
        )


# --------------------------------------------------------------------------- canvas-facing

# Empty, and it should stay that way: every authorable type now has a builder entry. An addition
# here means a type users can save but cannot drag, so it needs a reason as explicit as the ones in
# _NON_EXECUTING.
_PALETTE_EXEMPT: dict[str, str] = {}


def test_every_type_can_be_dragged_onto_a_canvas():
    missing = _live_types() - _palette_types() - set(_PALETTE_EXEMPT)
    assert not missing, f"the builder palette is missing: {sorted(missing)}"


def test_the_palette_offers_nothing_that_cannot_be_authored():
    """The reverse direction, which is how a renamed type leaves a ghost behind: the palette still
    offers it, and dropping it produces a node the validator rejects."""
    stale = _palette_types() - _live_types() - {LEGACY_CONDITIONAL_NODE_TYPE}
    assert not stale, f"the palette offers non-existent types: {sorted(stale)}"


# --------------------------------------------------------------------------- executability

# Types that legitimately never reach the node factory, each for a stated reason.
_NON_EXECUTING = {
    "loop": "a graph-build directive; build_workflow substitutes the controller before the factory",
    "note": "an annotation; build_workflow filters it out of enabled_nodes before the factory runs",
    "manual_trigger": "an entry point; the fired trigger collapses into __start__ and the rest are pruned",
    "schedule_trigger": "an entry point; same collapse-or-prune as every trigger",
    "webhook_trigger": "an entry point; same collapse-or-prune as every trigger",
    "api_trigger": "an entry point; same collapse-or-prune as every trigger",
}


def test_every_executable_type_is_dispatched_by_the_node_factory():
    """The factory ends in `raise ValueError(f"Unsupported node type: ...")`, so a type missing from
    the dispatch chain fails at RUN time on a workflow that saved and validated cleanly."""
    source = (_PY_ROOT / "app/services/workflow_engine.py").read_text()
    dispatched = set(re.findall(r"node_def\.type == NodeType\.([A-Z_]+)", source))

    expected = {
        member.name
        for member in NodeType
        if member.value in _live_types() and member.value not in _NON_EXECUTING
    }
    missing = expected - dispatched
    assert not missing, f"create_node_function does not handle: {sorted(missing)}"


# --------------------------------------------------------------------------- triggers

def test_the_trigger_category_is_derived_from_the_naming_rule():
    """The `_trigger` suffix IS the membership test, so a type cannot be added to the enum and
    forgotten in the category. It also keeps the inbound `api_trigger` from colliding with the
    outbound `api` node while meaning the opposite direction."""
    from app.models.workflow_schemas import TRIGGER_NODE_TYPES

    assert TRIGGER_NODE_TYPES == {t for t in _live_types() if t.endswith("_trigger")}
    assert TRIGGER_NODE_TYPES


def test_every_trigger_is_marked_as_an_entry_point_in_the_palette():
    """A canvas has to group them and offer them differently — they are the only nodes with no
    input. Read off the palette so a fifth trigger cannot be added as an ordinary node."""
    from app.models.workflow_schemas import TRIGGER_NODE_TYPES
    from app.api.workflows import NODE_DEFAULT_SCHEMAS

    for node_type in sorted(TRIGGER_NODE_TYPES):
        entry = NODE_DEFAULT_SCHEMAS[node_type]
        assert entry.get("is_entry_point") is True, node_type
        assert entry.get("category") == "trigger", node_type


def test_no_ordinary_node_claims_to_be_an_entry_point():
    from app.models.workflow_schemas import TRIGGER_NODE_TYPES
    from app.api.workflows import NODE_DEFAULT_SCHEMAS

    claiming = {
        name for name, entry in NODE_DEFAULT_SCHEMAS.items() if entry.get("is_entry_point")
    }
    assert claiming == TRIGGER_NODE_TYPES


@pytest.mark.parametrize("node_type,reason", sorted(_NON_EXECUTING.items()))
def test_a_non_executing_type_states_why(node_type, reason):
    """Keeps the exemption list honest: each entry carries the reason it is exempt, so a type added
    here to silence a failure has to justify itself in writing."""
    assert node_type in _live_types()
    assert len(reason) > 30


# --------------------------------------------------------------------------- renderability

# A palette entry can be complete by every structural check above and still describe a node nobody
# can configure. Both cases below reached a frontend before anyone noticed, and neither failed
# anywhere: the builder simply rendered a control with nothing in it.

def _field_specs(node_type: str) -> dict:
    from app.api.workflows import NODE_DEFAULT_SCHEMAS

    return NODE_DEFAULT_SCHEMAS[node_type].get("field_specs") or {}


def _described_fields(entry: dict) -> set[str]:
    """Every field the palette describes for one node type, under either key it uses.

    The palette carries two conventions for the same thing: containers describe themselves with
    `config_fields`, everything newer with `field_specs`. Worth knowing about — one renderer has to
    read both — but not worth failing over here, so this check accepts either.
    """
    return set(entry.get("field_specs") or {}) | set(entry.get("config_fields") or {})


def test_no_select_ships_without_the_values_it_accepts():
    """A select with no options can only offer whatever the node already holds, so a webhook could
    never be switched to unsigned and a schedule could never be changed to a cron."""
    from app.api.workflows import NODE_DEFAULT_SCHEMAS

    empty = [
        f"{node_type}.{field}"
        for node_type, entry in NODE_DEFAULT_SCHEMAS.items()
        for field, spec in (entry.get("field_specs") or {}).items()
        if spec.get("input") in {"select", "multi_select"} and not spec.get("options")
    ]
    assert not empty, f"unrenderable selects: {sorted(empty)}"


@pytest.mark.parametrize(
    "node_type,field,config_model_name",
    [
        # One of each shape the deriver has to cope with: an Enum subclass and a bare Literal.
        ("memory", "operation", "MemoryNodeConfig"),
        ("guardrails", "on_failure", "GuardrailsNodeConfig"),
        ("webhook_trigger", "verification", "WebhookTriggerConfig"),
        ("schedule_trigger", "schedule_type", "ScheduleTriggerConfig"),
    ],
)
def test_a_selects_options_are_the_values_the_validator_accepts(
    node_type, field, config_model_name
):
    """Derived rather than listed, because a hand-written copy drifts silently in the worse
    direction: the builder offers a value the API rejects, or hides one it accepts."""
    from app.api.workflows import _choices
    from app import models

    model = getattr(models.workflow_schemas, config_model_name)
    served = _field_specs(node_type)[field]["options"]

    assert served == _choices(model, field)
    assert served, f"{node_type}.{field} derived an empty option list"


def test_every_required_config_field_can_be_filled_in_from_the_palette():
    """A required field with no spec makes a node authorable and unconfigurable at once: it drops
    onto the canvas, saves clean, and fails at run time on the value nobody could enter.

    Exemptions are for fields a bespoke panel owns, and each says which.
    """
    from app.api.workflows import NODE_DEFAULT_SCHEMAS
    from app.models.workflow_schemas import NODE_TYPE_TO_CONFIG_FIELD

    bespoke = {
        "llm.llm": "model picker, driven by the injected provider list",
        "llm.user_prompt": "prompt editor with the reference picker",
        "agent.user_prompt": "prompt editor with the reference picker",
        "agent.llm": "model picker, driven by the injected provider list",
        "agent.system_prompt": "prompt editor with the reference picker",
        "agent.tools": "tool picker, driven by the injected integration catalog",
        "llm_router.llm": "model picker, driven by the injected provider list",
        "llm_router.routes": "route table, drawn from the canvas edges",
        "tool.tool": "tool picker, driven by the injected integration catalog",
        "function.function_name": "function picker, driven by the injected function list",
        "transformer.source": "reference picker",
        "transformer.operations": "operation builder, driven by the injected operation list",
        "if_else.expression_branches": "condition builder, drawn against the canvas edges",
        "interrupt.message": "prompt editor with the reference picker",
        "files.operation": "file panel",
        "knowledge.provider_type": "knowledge panel",
        "loop.mode": "container panel",
        "parallel.mode": "container panel",
    }

    missing = []
    for node_type, config_key in NODE_TYPE_TO_CONFIG_FIELD.items():
        # The deprecated alias is rewritten to one of its three replacements before anything sees
        # it, so nobody ever configures one.
        if node_type == LEGACY_CONDITIONAL_NODE_TYPE:
            continue
        entry = NODE_DEFAULT_SCHEMAS.get(node_type)
        if not entry:
            continue
        model = _config_model(config_key)
        if model is None:
            continue
        specs = _described_fields(entry)
        for field, info in model.model_fields.items():
            if not info.is_required() or field in specs:
                continue
            if f"{node_type}.{field}" in bespoke:
                continue
            missing.append(f"{node_type}.{field}")

    assert not missing, f"required but unfillable from the palette: {sorted(missing)}"


def _config_model(config_key: str):
    """The Pydantic model behind a node's config field, or None if it is not a model.

    Resolved through `get_type_hints` rather than read off `model_fields`: these annotations are
    strings, so the raw field carries an unresolved `ForwardRef` and every `hasattr(...,
    "model_fields")` test against it answers False. The first version of this helper did exactly
    that and silently skipped EVERY node type — the check passed by inspecting nothing, which is
    the same failure it was written to catch.
    """
    import typing

    from app.models.workflow_schemas import NodeDefinition

    annotation = typing.get_type_hints(NodeDefinition).get(config_key)
    if typing.get_origin(annotation) is typing.Union:
        annotation = next(
            (a for a in typing.get_args(annotation) if a is not type(None)), None
        )
    return annotation if hasattr(annotation, "model_fields") else None


def test_no_palette_default_writes_a_field_the_validator_drops():
    """A fresh node is created from `default_schema`, so a key that is not a real config field
    disappears on the first save — the canvas shows a value, the stored document does not have it,
    and neither side reports anything. Currently clean; this keeps it that way."""
    from app.api.workflows import NODE_DEFAULT_SCHEMAS
    from app.models.workflow_schemas import NODE_TYPE_TO_CONFIG_FIELD

    unknown = []
    for node_type, config_key in NODE_TYPE_TO_CONFIG_FIELD.items():
        entry = NODE_DEFAULT_SCHEMAS.get(node_type)
        model = _config_model(config_key)
        if not entry or model is None:
            continue
        default = (entry.get("default_schema") or {}).get(config_key) or {}
        unknown += [
            f"{node_type}.{field}" for field in default if field not in model.model_fields
        ]

    assert not unknown, f"palette defaults the validator will drop: {sorted(unknown)}"


def test_every_palette_default_declares_its_own_type():
    """The canvas reads `nodeType` off the default to know what it just created, so a copied entry
    with a stale marker produces a node of the wrong type from the right palette button."""
    from app.api.workflows import NODE_DEFAULT_SCHEMAS

    wrong = {
        node_type: (entry.get("default_schema") or {}).get("nodeType")
        for node_type, entry in NODE_DEFAULT_SCHEMAS.items()
        if (entry.get("default_schema") or {}).get("nodeType") != node_type
    }
    assert not wrong, f"palette entries mislabel themselves: {wrong}"
