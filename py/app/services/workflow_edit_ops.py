"""Apply a batch of composer edit operations to a stored workflow document.

Pure: takes a document and a list of operations, returns a new document. No I/O, so the whole
edit vocabulary is testable without a database and a malformed batch can be rejected before
anything is written.

All-or-nothing by construction. The batch is applied to a COPY, the result is compiled, and the
caller writes only if it compiled. Half-applied batches are the failure mode that produces a
workflow the user has to repair by hand, and they are also what made v1's
`apply_workflow_changes(add_nodes)` so confusing: it silently ignored part of its input and still
reported success.
"""
from __future__ import annotations

import copy
from typing import Any, Collection, Dict, List, Optional, Tuple

from app.services.workflow_graph_projection import START_NODE_ID
from app.workflow_config import config_slot

# Every operation the composer can send. Kept explicit — an unknown `op` is an error rather than a
# no-op, because a silently skipped operation is exactly the class of bug where the model believes
# it built something it did not.
SUPPORTED_OPS = frozenset(
    {"add_node", "update_node", "remove_node", "connect", "disconnect", "set_node_field"}
)

# Position assigned to a node at construction. Layout replaces it before anything is persisted or
# broadcast, so the user never sees nodes stacked here — but a layout failure would, which is why
# the layout step logs rather than silently leaving them.
NEW_NODE_POSITION = {"x": 0, "y": 0}


class EditError(Exception):
    """A batch that cannot be applied. Carries the operation index so the composer can point at it."""

    def __init__(self, message: str, index: Optional[int] = None, node_id: Optional[str] = None):
        super().__init__(message)
        self.message = message
        self.index = index
        self.node_id = node_id

    def as_dict(self) -> Dict[str, Any]:
        return {"error": self.message, "operation_index": self.index, "node_id": self.node_id}


def apply_operations(
    schema: Optional[Dict[str, Any]], operations: List[Dict[str, Any]]
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Apply ``operations`` to a copy of ``schema``.

    Returns ``(new_schema, summary)``. Raises :class:`EditError` if an operation cannot be applied
    at all — a reference to a node that does not exist, a duplicate id, an unknown op.
    """
    working = copy.deepcopy(schema or {})
    working.setdefault("nodes", [])
    working.setdefault("edges", [])

    summary = {"added": [], "updated": [], "removed": [], "edges_added": 0, "edges_removed": 0}

    for index, operation in enumerate(operations):
        if not isinstance(operation, dict):
            raise EditError("Each operation must be an object.", index)
        op = operation.get("op")
        if op not in SUPPORTED_OPS:
            raise EditError(
                f"Unknown operation {op!r}. Supported: {', '.join(sorted(SUPPORTED_OPS))}.", index
            )
        _HANDLERS[op](working, operation, index, summary)

    return working, summary


# --------------------------------------------------------------------------------------

def _nodes(schema: Dict[str, Any]) -> List[Dict[str, Any]]:
    return schema["nodes"]


def _find(schema: Dict[str, Any], node_id: str) -> Optional[Dict[str, Any]]:
    for node in _nodes(schema):
        if node.get("id") == node_id:
            return node
    return None


def _require(schema: Dict[str, Any], node_id: str, index: int) -> Dict[str, Any]:
    node = _find(schema, node_id)
    if node is None:
        raise EditError(f"No node {node_id!r} in this workflow.", index, node_id)
    return node


def _add_edge(schema: Dict[str, Any], source: str, target: str, summary: Dict[str, Any]) -> None:
    if not source or not target:
        return
    for edge in schema["edges"]:
        if edge.get("source") == source and edge.get("target") == target:
            return
    schema["edges"].append({"source": source, "target": target})
    summary["edges_added"] += 1


def _config_field(node_type: str) -> str:
    from app.services.workflow_graph_projection import CONFIG_FIELD_BY_TYPE

    return CONFIG_FIELD_BY_TYPE.get(node_type) or "config"


def _sync_prompt(node: Dict[str, Any], settings: Dict[str, Any], changed: Collection[str]) -> None:
    """Synchronize only explicitly edited aliases, including a deliberate clear."""
    if node.get("type") not in ("llm", "agent"):
        return
    if "user_prompt" in changed and "prompt_template" in settings:
        settings["prompt_template"] = settings["user_prompt"]
    elif "prompt_template" in changed:
        settings["user_prompt"] = settings["prompt_template"]


def _apply_placement(node: Dict[str, Any], operation: Dict[str, Any]) -> None:
    """Container membership and port orientation, for both add and update.

    `parent_id` is honoured when the key is PRESENT, not when it is truthy, so an explicit
    ``"parent_id": null`` lifts a node out of its container. Treating null as "leave alone" would
    make removal from a container unexpressible — the model could put a node in and never take it
    out again.
    """
    if "parent_id" in operation:
        parent = operation["parent_id"]
        if parent:
            node["parent_id"] = parent
        else:
            node.pop("parent_id", None)
    orientation = operation.get("port_orientation")
    if orientation in ("horizontal", "vertical"):
        node["port_orientation"] = orientation


def _op_add_node(schema, operation, index, summary):
    node_id = operation.get("id")
    node_type = operation.get("node_type") or operation.get("type")
    if not node_id:
        raise EditError("add_node needs an `id`.", index)
    if not node_type:
        raise EditError("add_node needs a `node_type`.", index, node_id)
    if _find(schema, node_id) is not None:
        raise EditError(
            f"Node {node_id!r} already exists. Use update_node to change it.", index, node_id
        )
    if node_id == START_NODE_ID:
        raise EditError(f"{START_NODE_ID!r} is reserved.", index, node_id)

    node: Dict[str, Any] = {
        "id": node_id,
        "type": node_type,
        "name": operation.get("name") or node_id,
        # Layout assigns the real coordinates before this is persisted or broadcast.
        "x": NEW_NODE_POSITION["x"],
        "y": NEW_NODE_POSITION["y"],
        _config_field(node_type): operation.get("config") or {},
    }
    if operation.get("description"):
        node["description"] = operation["description"]
    _apply_placement(node, operation)
    _nodes(schema).append(node)
    summary["added"].append(node_id)

    connect_from = operation.get("connect_from")
    for source in [connect_from] if isinstance(connect_from, str) else (connect_from or []):
        _add_edge(schema, source, node_id, summary)
    connect_to = operation.get("connect_to")
    for target in [connect_to] if isinstance(connect_to, str) else (connect_to or []):
        _add_edge(schema, node_id, target, summary)


def _op_update_node(schema, operation, index, summary):
    node_id = operation.get("id")
    node = _require(schema, node_id, index)
    if operation.get("name"):
        node["name"] = operation["name"]
    if operation.get("description") is not None:
        node["description"] = operation["description"]
    _apply_placement(node, operation)
    if "config" in operation:
        parent, field = config_slot(node, _config_field(node.get("type") or ""))
        existing = parent.get(field)
        if isinstance(existing, dict) and operation.get("merge") is not False:
            # Merge by default. A model editing one setting should not have to resend a config it
            # was never shown in full — which, with text virtualization, is the normal case.
            changes = operation["config"] or {}
            existing.update(changes)
            _sync_prompt(node, existing, changes)
        else:
            parent[field] = operation["config"] or {}
    if node_id not in summary["updated"]:
        summary["updated"].append(node_id)


def _op_remove_node(schema, operation, index, summary):
    node_id = operation.get("id")
    _require(schema, node_id, index)
    reconnect = operation.get("reconnect", True)

    incoming = [e["source"] for e in schema["edges"] if e.get("target") == node_id]
    outgoing = [e["target"] for e in schema["edges"] if e.get("source") == node_id]

    schema["nodes"] = [n for n in _nodes(schema) if n.get("id") != node_id]

    # Removing a container leaves its members pointing at a node that no longer exists. Compile
    # would report each one as `container.unknown_parent`, so the user would delete one node and
    # be handed several errors about nodes they did not touch. Lifting them out is the only
    # reading of "delete the loop" that leaves a workflow they can still run.
    orphaned = [n for n in _nodes(schema) if n.get("parent_id") == node_id]
    for member in orphaned:
        member.pop("parent_id", None)
        if member["id"] not in summary["updated"]:
            summary["updated"].append(member["id"])
    if orphaned:
        summary["unparented"] = [n["id"] for n in orphaned]

    before = len(schema["edges"])
    schema["edges"] = [
        e for e in schema["edges"] if node_id not in (e.get("source"), e.get("target"))
    ]
    summary["edges_removed"] += before - len(schema["edges"])

    if reconnect:
        # Bridge across the gap so removing a middle node does not sever the flow. Without this the
        # graph silently loses a path and the failure shows up only at run time.
        for source in incoming:
            for target in outgoing:
                _add_edge(schema, source, target, summary)

    summary["removed"].append(node_id)


def _op_connect(schema, operation, index, summary):
    source, target = operation.get("source"), operation.get("target")
    if not source or not target:
        raise EditError("connect needs `source` and `target`.", index)
    if source != START_NODE_ID:
        _require(schema, source, index)
    _require(schema, target, index)
    _add_edge(schema, source, target, summary)


def _op_disconnect(schema, operation, index, summary):
    source, target = operation.get("source"), operation.get("target")
    before = len(schema["edges"])
    schema["edges"] = [
        e
        for e in schema["edges"]
        if not (e.get("source") == source and e.get("target") == target)
    ]
    removed = before - len(schema["edges"])
    if removed == 0:
        raise EditError(f"No edge from {source!r} to {target!r}.", index)
    summary["edges_removed"] += removed


def _op_set_node_field(schema, operation, index, summary):
    """Write one value at a dotted path inside a node's config.

    This is what `patch_node_text` lands on: it lets a large field be edited without the whole
    field travelling back through the model.
    """
    node_id = operation.get("id")
    node = _require(schema, node_id, index)
    path = (operation.get("field") or "").split(".")
    if not path or not path[0]:
        raise EditError("set_node_field needs a `field` path.", index, node_id)

    parent, field = config_slot(node, _config_field(node.get("type") or ""))
    container: Any = parent.get(field) or {}
    parent[field] = container
    for part in path[:-1]:
        if isinstance(container, list):
            try:
                container = container[int(part)]
                continue
            except (ValueError, IndexError):
                raise EditError(f"Bad field path at {part!r}.", index, node_id)
        if not isinstance(container, dict):
            raise EditError(f"Bad field path at {part!r}.", index, node_id)
        container = container.setdefault(part, {})
    last = path[-1]
    if isinstance(container, list):
        try:
            container[int(last)] = operation.get("value")
        except (ValueError, IndexError):
            raise EditError(f"Bad field path at {last!r}.", index, node_id)
    elif isinstance(container, dict):
        container[last] = operation.get("value")
        if len(path) == 1:
            _sync_prompt(node, container, (last,))
    else:
        raise EditError(f"Bad field path at {last!r}.", index, node_id)

    if node_id not in summary["updated"]:
        summary["updated"].append(node_id)


_HANDLERS = {
    "add_node": _op_add_node,
    "update_node": _op_update_node,
    "remove_node": _op_remove_node,
    "connect": _op_connect,
    "disconnect": _op_disconnect,
    "set_node_field": _op_set_node_field,
}
