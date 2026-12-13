"""Project a stored ``workflow_schema`` document into normalized graph rows.

Pure functions only — no I/O, no ORM. ``workflow_graph_sync`` owns the persistence side so this
module stays trivially testable and so the projection can be reasoned about (and unit-tested)
without a database.

The projection is deliberately TOLERANT. Its input is a stored document that may predate any given
schema version, and refusing to project a workflow the engine can still load would make the
read-model less available than the thing it mirrors. Anything unrecognised is carried through as
data rather than rejected.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Optional, Set, Tuple

# Reserved virtual entry point. It is an edge SOURCE without a node row of its own — phase 12
# replaces it with a real `manual_trigger` node, at which point this special case disappears.
START_NODE_ID = "__start__"

DEFAULT_SOURCE_PORT = "out"
DEFAULT_TARGET_PORT = "in"
DEFAULT_PORT_ORIENTATION = "horizontal"

# Which NodeDefinition field holds a given type's configuration. Duplicated from
# workflow_schemas.NODE_TYPE_TO_CONFIG_FIELD on purpose: importing the Pydantic module here would
# couple a tolerant projection to a strict validator, which is the coupling this whole phase is
# trying to remove. A registry test asserts the two stay in agreement.
CONFIG_FIELD_BY_TYPE = {
    "tool": "tool_config",
    "llm": "llm_config",
    "agent": "agent_config",
    "interrupt": "interrupt_config",
    "function": "function_config",
    "if_else": "if_else_config",
    "llm_router": "llm_router_config",
    "loop": "loop_config",
    "transformer": "transformer_config",
    "guardrails": "guardrails_config",
    "knowledge": "knowledge_config",
    "files": "files_config",
    "note": "note_config",
    "evaluator": "evaluator_config",
    "wait": "wait_config",
    "memory": "memory_config",
    "workflow": "sub_workflow_config",
    "manual_trigger": "manual_trigger_config",
    "schedule_trigger": "schedule_trigger_config",
    "webhook_trigger": "webhook_trigger_config",
    "api_trigger": "api_trigger_config",
    "response": "response_config",
    "conditional": "conditional_config",  # deprecated, still present in stored rows
}

# Types that own a body of member nodes. Duplicated from workflow_containers.CONTAINER_TYPES for
# the same reason CONFIG_FIELD_BY_TYPE is duplicated above — this module must not import the
# container logic, which reads `node_config` from here and would close an import cycle. A registry
# test asserts the two sets stay equal.
CONTAINER_NODE_TYPES = frozenset({"loop"})


def canonical_hash(schema: Any) -> str:
    """Content hash of a stored schema document.

    ``sort_keys`` makes the hash independent of key ordering, so a round-trip through a client
    that reorders JSON does not look like an edit and force a pointless rebuild.
    """
    payload = json.dumps(schema or {}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def node_config(node: Dict[str, Any]) -> Dict[str, Any]:
    """The node's type-specific configuration, wherever the stored document happens to keep it.

    Three shapes exist in production because the frontend has written all three over time:
    root-level ``{"llm_config": {...}}``, nested ``{"config": {"llm_config": {...}}}``, and flat
    ``{"config": {...}}``. Handling them here rather than rejecting two of them is the point.
    """
    field = CONFIG_FIELD_BY_TYPE.get(node.get("type") or "")
    if field and isinstance(node.get(field), dict):
        return node[field]
    inner = node.get("config")
    if isinstance(inner, dict):
        if field and isinstance(inner.get(field), dict):
            return inner[field]
        return inner
    return {}


def derive_source_port(
    node: Dict[str, Any], target_id: str, members: Optional[Set[str]] = None
) -> str:
    """Which named port of ``node`` leads to ``target_id``.

    Routing stays declared inside the routing node's own config — one place to read, one place to
    write, which is the right shape for a model. This function is how the canvas and the layout
    engine get handle identity anyway, WITHOUT a second source of truth: the server derives the
    port, nothing upstream authors it.

    ``members`` is the set of nodes that declare this node as their ``parent_id``. When it is
    supplied, a container's ports come from membership — an edge into the body is ``body``,
    anything else is ``exit`` — which is a lookup rather than the config comparison the legacy
    shape needs. Both paths are kept because a document being edited mid-rollout can hold a
    migrated container and an unmigrated one at the same time.
    """
    ntype = node.get("type") or ""
    cfg = node_config(node)

    if ntype == "if_else":
        for index, branch in enumerate(cfg.get("expression_branches") or []):
            if isinstance(branch, dict) and branch.get("target") == target_id:
                return f"branch-{index}"
        # Legacy expression form: the expression's result is looked up in `routes`.
        #
        # In production that map holds BOTH meanings. Some rows store node ids as the values and
        # resolve correctly; others store semantic labels — `{"true": "returning_visitor"}` — that
        # name no node at all. Falling through to "out" for the second kind is not a gap, it is
        # agreement with the engine: `resolve_route_target` returns the raw value as a target id,
        # the graph builder cannot resolve it, and drops it (that drop is why an unwired branch
        # target no longer kills the whole compile). Nothing branches there at run time, so
        # labelling those edges as branch ports would make the canvas show routing the run does
        # not perform. Verified against 211 production workflows: 24 edges take this path.
        for key, value in (cfg.get("routes") or {}).items():
            if value == target_id:
                return f"branch:{key}"
        if cfg.get("default_target") == target_id:
            return "default"

    elif ntype == "llm_router":
        for key, value in (cfg.get("routes") or {}).items():
            if value == target_id:
                return f"route:{key}"
        if cfg.get("default_target") == target_id:
            return "default"

    elif ntype in CONTAINER_NODE_TYPES:
        if members:
            # Membership decides it. Note this is the ONLY branch that can be right for a body
            # whose first node was reordered: `body_target` names one specific id, membership
            # names the set, and the set does not go stale when the author rewires inside it.
            return "body" if target_id in members else "exit"
        # `body_end` is the body's LAST node pointing back at the loop — an incoming edge, so it
        # is not a port of this node.
        if cfg.get("body_target") == target_id:
            return "body"
        if cfg.get("exit_target") == target_id:
            return "exit"

    return DEFAULT_SOURCE_PORT


def edge_identity(source: str, port: str, target: str) -> str:
    """Deterministic id for an edge.

    Stored edges carry no identity of their own (``EdgeDefinition`` is just source/target), but the
    rows need a stable primary key that survives a rebuild — otherwise every reprojection would
    look like "every edge deleted and recreated" to the realtime layer in phase 6. An edge IS its
    endpoints plus its port, so deriving the id from exactly those three is both stable and
    correct: change any of them and it is genuinely a different edge.
    """
    digest = hashlib.sha1(f"{source}|{port}|{target}".encode("utf-8")).hexdigest()
    return f"e_{digest[:20]}"


def project_schema(schema: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Split a stored document into ``(node_rows, edge_rows)`` as plain dicts.

    Node rows carry only what the normalized table declares; everything type-specific stays inside
    ``config`` untouched and unvalidated.
    """
    schema = schema or {}
    nodes_in = schema.get("nodes") or []
    edges_in = schema.get("edges") or []

    node_rows: List[Dict[str, Any]] = []
    by_id: Dict[str, Dict[str, Any]] = {}
    # `{container_id: {member ids}}`, built from the same read that fills the row's parent_id so
    # the two can never disagree.
    members_by_parent: Dict[str, Set[str]] = {}
    for node in nodes_in:
        if not isinstance(node, dict):
            continue
        node_id = node.get("id")
        if not node_id:
            continue
        by_id[node_id] = node
        parent_id = node.get("parent_id")
        if not isinstance(parent_id, str) or not parent_id:
            parent_id = None
        else:
            members_by_parent.setdefault(parent_id, set()).add(node_id)
        node_rows.append(
            {
                "id": node_id,
                "type": node.get("type") or "",
                "name": node.get("name"),
                "description": node.get("description"),
                "position_x": _as_int(node.get("x")),
                "position_y": _as_int(node.get("y")),
                "port_orientation": _orientation(node),
                "enabled": node.get("enabled") is not False,
                "parent_id": parent_id,
                "render_height": _as_int(node.get("render_height")),
                "config": node_config(node),
                "retry_config": node.get("retry_config"),
            }
        )

    edge_rows: List[Dict[str, Any]] = []
    seen: set = set()
    for edge in edges_in:
        if not isinstance(edge, dict):
            continue
        source = edge.get("source")
        target = edge.get("target")
        if not source or not target:
            # An edge with no target is a real stored shape (a cascade-delete leaves one behind).
            # It cannot be projected as a graph edge and dropping it here matches what the engine
            # does with it.
            continue
        port = derive_source_port(
            by_id.get(source, {"type": ""}), target, members_by_parent.get(source)
        )
        edge_id = edge_identity(source, port, target)
        if edge_id in seen:
            # Two stored edges that resolve to the same (source, port, target) are the same edge.
            continue
        seen.add(edge_id)
        edge_rows.append(
            {
                "id": edge_id,
                "source_node_id": source,
                "target_node_id": target,
                "source_port": port,
                "target_port": DEFAULT_TARGET_PORT,
            }
        )

    return node_rows, edge_rows


def _orientation(node: Dict[str, Any]) -> str:
    """Which edges of the node its ports sit on.

    Per-node rather than per-workflow: a canvas mixes a left-to-right main line with a container
    whose body reads top-to-bottom, and forcing one direction on the whole document is what makes
    a loop body look like it escaped the loop. Anything unrecognised falls back to horizontal so a
    typo cannot produce a node with no ports at all.
    """
    value = node.get("port_orientation")
    return value if value in ("horizontal", "vertical") else DEFAULT_PORT_ORIENTATION


def _as_int(value: Any) -> Any:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
