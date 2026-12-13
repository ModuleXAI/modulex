"""Locate graph settings without mutating a stored node or copying its prompt text."""

from typing import Any


def config_slot(node: dict[str, Any], field: str) -> tuple[dict[str, Any], str]:
    """Return the parent and key for a typed node's settings, including imported graphs.

    The live editor writes config.<type>_config. An old root-level copy may remain
    on an imported node. An empty object in the current slot is an intentional edit.
    """
    inner = node.get("config")
    if isinstance(inner, dict) and inner.get(field) is not None:
        return inner, field
    if node.get(field) is not None:
        return node, field
    if isinstance(inner, dict) and inner and field not in inner:
        return node, "config"
    return node, field


def nest_config(node: dict[str, Any], field: str) -> None:
    """Store the active settings once in Canvas format, retaining sibling metadata."""
    parent, key = config_slot(node, field)
    if parent is not node or not isinstance(node.get(key), dict):
        return
    inner = node.get("config")
    siblings = inner if key != "config" and isinstance(inner, dict) else {}
    node["config"] = {**siblings, field: node[key]}
