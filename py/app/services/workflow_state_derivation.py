"""Derive a workflow's state field map from its graph instead of reading it from storage.

Architecture v2 phase 2. Today ``workflow_schema.state_schema.fields`` is stored, drifts from the
graph, and needs ``cleanup_workflow_schema`` to repair it. Most of it is not information: measured
across all 211 production workflows, of 875 stored fields **614 are node ids** and **261 are input
parameters** — and **0 are anything else**.

What is *not* derivable, and why this module does not simply compute everything
--------------------------------------------------------------------------------
Two things in that stored map carry authored meaning:

1. **Reducers.** 10 node fields declare ``array`` + ``add`` (accumulate on write) instead of the
   default replace. They are not derivable from node type — production has ``agent`` nodes both
   ways (51 replace, 10 accumulate), and the same split exists for ``llm`` and ``interrupt``. They
   are also not derivable from loop membership: none of the 10 is inside a loop body and none of
   their workflows even contains a loop. Deriving them away would silently turn an accumulating
   list into a last-value-wins field.
2. **Input parameter declarations** (type/description/default/required). Genuinely authored via
   ``set_workflow_input_parameters``; the value bag on ``workflows.input`` holds values, not types.

Everything else is a repeated default. So this module derives the default and keeps only the
deviation — the stored surface shrinks from 614 node fields to the 10 that actually say something.

Why the declared *type* is not preserved for replace-semantics fields
---------------------------------------------------------------------
``create_state_class_from_schema`` turns these entries into annotations on a ``dict`` subclass.
LangGraph reads annotations to discover state keys and reducers; it does not enforce the type at
runtime. With no reducer, ``str`` and ``Any`` therefore produce identical behaviour — which is why
a node absent from the stored map already gets a bare ``Any`` today and works. The reducer is the
only load-bearing part, and it is the part this module preserves.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, Optional, Set

# Reducer that means "replace on write" — the default for a node's output field.
REDUCER_REPLACE = "none"

# Field entry a node output gets unless something says otherwise. `object` rather than `string`
# because a node's output is more often structured than not; with no reducer the annotation is
# not enforced either way, so this is documentation for a reader, not behaviour.
_DEFAULT_NODE_FIELD = {"type": "object", "reducer": REDUCER_REPLACE}


def stored_state_fields(schema: Dict[str, Any]) -> Dict[str, Any]:
    """The ``state_schema.fields`` map as stored, or ``{}``."""
    return ((schema or {}).get("state_schema") or {}).get("fields") or {}


def extract_state_overrides(
    schema: Dict[str, Any],
    node_ids: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    """The subset of the stored map that says something a derivation could not.

    That is: node fields whose reducer is not the default. Everything else in the stored map is
    either a node id repeating the default or an input parameter, both of which are reconstructed
    from their own sources.

    This is the migration read-path — it lets a stored document be reduced to its authored
    remainder without losing behaviour, so the 598 redundant entries can stop being written.
    """
    fields = stored_state_fields(schema)
    ids: Set[str] = set(node_ids) if node_ids is not None else {
        n.get("id") for n in (schema or {}).get("nodes") or [] if isinstance(n, dict)
    }
    overrides: Dict[str, Any] = {}
    for name, field in fields.items():
        if name not in ids or not isinstance(field, dict):
            continue
        reducer = field.get("reducer") or REDUCER_REPLACE
        if reducer != REDUCER_REPLACE:
            overrides[name] = {
                "type": field.get("type") or "array",
                "reducer": reducer,
            }
    return overrides


def derive_state_fields(
    *,
    node_ids: Iterable[str],
    input_parameters: Optional[Dict[str, Any]] = None,
    state_overrides: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Build the state field map the graph builder needs.

    ``node_ids``       every node in the graph gets an output field.
    ``input_parameters`` declared runtime inputs, kept verbatim (authored: type/default/required).
    ``state_overrides``  per-node deviations from replace semantics, applied last so an
                         accumulate declaration always wins over the derived default.

    Loop fields (``{loop_id}_item`` and friends) are deliberately NOT produced here: the graph
    builder already derives them from the loop configs with their own reducers, and duplicating
    that would create two places to change.
    """
    fields: Dict[str, Any] = {}

    for name, declaration in (input_parameters or {}).items():
        fields[name] = declaration

    for node_id in node_ids:
        if node_id and node_id not in fields:
            fields[node_id] = dict(_DEFAULT_NODE_FIELD)

    for name, override in (state_overrides or {}).items():
        fields[name] = dict(override)

    return fields


def effective_annotation(field: Dict[str, Any]) -> str:
    """Reduce a field entry to what actually reaches LangGraph: its reducer.

    Used to compare a derived map against a stored one without being distracted by the declared
    type, which is inert whenever the reducer is the default (see the module docstring).
    """
    if not isinstance(field, dict):
        return REDUCER_REPLACE
    reducer = field.get("reducer") or REDUCER_REPLACE
    if reducer == REDUCER_REPLACE:
        return REDUCER_REPLACE
    # For a real reducer the declared type selects which smart reducer is built, so it is part of
    # the behaviour and has to be compared.
    return f"{field.get('type')}/{reducer}"
