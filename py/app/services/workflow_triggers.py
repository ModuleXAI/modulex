"""Resolve which trigger started a run, and reduce the document to the graph that run executes.

Pure functions. The whole category rests on one idea: **a trigger is an adapter, not a schema.** It
maps its event onto the workflow's already-declared input parameters and then gets out of the way,
so `set_workflow_input_parameters` remains the single contract that Projects, the MCP server,
deployments and the sub-workflow node all read.

Why the fired trigger COLLAPSES into `__start__`
------------------------------------------------
Rather than teaching the engine a second notion of "where a run begins", the fired trigger's
outgoing edges are re-sourced to the virtual `__start__` that has always existed. Everything
downstream — the START mapping in the graph builder, the predecessor map's special-casing, every
stored `__start__` edge — keeps working untouched, and there is exactly one entry concept at run
time instead of two.

Why the others are PRUNED rather than left unreachable
-----------------------------------------------------
The intuition is that a trigger with no path from the entry simply never runs, and that our
existing unreachable handling already covers it. It does not, and the failure is severe.

Two triggers pointing at the same first node give that node TWO predecessors. The graph builder
wraps a multi-predecessor node in a fan-in guard that waits for ALL of them, and the second
predecessor can never execute — so the workflow does not "skip the unused trigger", it **hangs on
its first step**. Pruning the non-fired triggers together with their edges is what keeps the
predecessor map honest.
"""
from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional, Tuple

from app.models.workflow_schemas import TRIGGER_EVENT_NAMESPACE, TRIGGER_NODE_TYPES
from app.services.workflow_graph_projection import START_NODE_ID, node_config


def is_trigger(node: Dict[str, Any]) -> bool:
    return (node.get("type") or "") in TRIGGER_NODE_TYPES


def trigger_nodes(schema: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Every trigger in the document, in authoring order."""
    return [
        node
        for node in ((schema or {}).get("nodes") or [])
        if isinstance(node, dict) and is_trigger(node)
    ]


def enabled_triggers(schema: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The triggers a run may actually enter through."""
    return [t for t in trigger_nodes(schema) if node_config(t).get("enabled") is not False]


def select_trigger(
    schema: Optional[Dict[str, Any]], fired_trigger_id: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """Which trigger this run entered through.

    An explicit id wins. Otherwise the single trigger is taken when there is exactly one, because a
    workflow with one entry point should not require the caller to name it. With several and no id,
    the answer is None: guessing would silently pick an entry point, and a run that started
    somewhere the author did not intend is worse than one that refuses to start.
    """
    triggers = enabled_triggers(schema)
    if fired_trigger_id:
        return next((t for t in triggers if t.get("id") == fired_trigger_id), None)
    return triggers[0] if len(triggers) == 1 else None


def explain_entry_failure(
    schema: Optional[Dict[str, Any]], fired_trigger_id: Optional[str] = None
) -> Tuple[str, str, Optional[str]]:
    """Why no entry could be resolved, as ``(code, message, node_id)``.

    Four ways to fail arrive at the same `select_trigger` -> None, and they need different answers:
    a caller naming a trigger that does not exist has made a different mistake from an author who
    turned off the only way in, and telling either of them "the run did not say which one fired"
    sends them looking in the wrong place. This exists because the single message that used to
    cover all of them was actively wrong for three of the four.
    """
    declared = trigger_nodes(schema)
    enabled = enabled_triggers(schema)
    by_id = {t.get("id"): t for t in declared}

    if fired_trigger_id:
        if fired_trigger_id not in by_id:
            choices = ", ".join(sorted(str(t.get("id")) for t in declared)) or "none"
            return (
                "trigger.unknown_entry",
                f"The run entered through '{fired_trigger_id}', which is not a trigger in this "
                f"workflow (it has: {choices}).",
                None,
            )
        return (
            "trigger.disabled_entry",
            f"The run entered through '{fired_trigger_id}', which is turned off.",
            fired_trigger_id,
        )

    if declared and not enabled:
        only = declared[0].get("id") if len(declared) == 1 else None
        return (
            "trigger.disabled_entry",
            "Every way into this workflow is turned off, so there is nowhere for a run to start.",
            only,
        )

    choices = ", ".join(sorted(str(t.get("id")) for t in enabled))
    return (
        "trigger.ambiguous_entry",
        f"This workflow has {len(enabled)} ways in ({choices}) and the run did not say which one "
        f"fired.",
        None,
    )


def resolve_entry(
    schema: Optional[Dict[str, Any]], fired_trigger_id: Optional[str] = None
) -> Tuple[Dict[str, Any], Optional[str]]:
    """Reduce the document to the graph a run actually executes.

    Returns ``(schema, fired_trigger_id)``. A document with no triggers comes back untouched, which
    is what makes this safe to put in front of every existing workflow: the virtual `__start__` is
    still the entry and nothing about the graph changes.
    """
    triggers = trigger_nodes(schema)
    if not triggers:
        return schema or {}, None

    fired = select_trigger(schema, fired_trigger_id)
    if fired is None:
        # Leave the document alone rather than guessing. The compile boundary reports it as an
        # error naming the choices, which is more useful than a run that began somewhere arbitrary.
        return schema or {}, None

    fired_id = fired.get("id")
    pruned = {t.get("id") for t in triggers if t.get("id") != fired_id}

    reduced = copy.deepcopy(schema or {})
    reduced["nodes"] = [
        node for node in (reduced.get("nodes") or [])
        if not (isinstance(node, dict) and node.get("id") in pruned or node.get("id") == fired_id)
    ]

    edges: List[Dict[str, Any]] = []
    for edge in reduced.get("edges") or []:
        if not isinstance(edge, dict):
            continue
        source, target = edge.get("source"), edge.get("target")
        if source in pruned or target in pruned or target == fired_id:
            # An edge INTO a trigger is not a path a run takes; dropping it keeps a stray
            # connection from making the entry look like an ordinary node.
            continue
        if source == fired_id:
            edge = {**edge, "source": START_NODE_ID}
        edges.append(edge)
    reduced["edges"] = edges

    return reduced, fired_id


def build_event_state(
    schema: Optional[Dict[str, Any]],
    fired_trigger_id: Optional[str],
    event: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Turn a trigger's event into the input values the workflow declared.

    Only the mapping is applied — an unmapped field of the event never reaches state. That is the
    point of the adapter: the workflow's inputs stay exactly what it declared, whichever way the
    run arrived, so a caller cannot inject a state key by adding a field to their payload.
    """
    if not fired_trigger_id or event is None:
        return {}

    fired = next(
        (n for n in trigger_nodes(schema) if n.get("id") == fired_trigger_id), None
    )
    if fired is None:
        return {}

    mapping = node_config(fired).get("input_mapping") or {}
    if not mapping:
        return {}

    from app.services.workflow_engine import resolve_reference

    namespace = {TRIGGER_EVENT_NAMESPACE: event}
    resolved: Dict[str, Any] = {}
    for target_key, reference in mapping.items():
        if isinstance(reference, str) and "{{" in reference:
            resolved[target_key] = resolve_reference(namespace, reference)
        else:
            resolved[target_key] = reference
    return resolved


def apply_trigger_mapping(
    schema: Optional[Dict[str, Any]],
    fired_trigger_id: Optional[str],
    event: Optional[Dict[str, Any]],
    base_input: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Layer a trigger's mapped event over the input a run already had.

    For a webhook the event IS the input, so that path calls `build_event_state` directly and gets
    only the mapped keys. Every other entry point already has input of its own — a schedule's
    configured values, a caller's request body — and the mapping supplements it with facts only the
    firing knows: which schedule fired, who pressed the button, what a third party posted.

    The mapping wins on a collision because it is the more run-specific of the two: a configured
    default describes every firing, and the event describes this one.

    An empty mapping returns the input untouched, by identity. That is what makes this safe to put
    in front of the paths every existing workflow uses — none of them has a trigger at all.
    """
    mapped = build_event_state(schema, fired_trigger_id, event)
    if not mapped:
        return base_input or {}
    return {**(base_input or {}), **mapped}
