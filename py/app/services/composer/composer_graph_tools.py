"""The composer's workflow graph tools.

Built beside v1, which is untouched: a flag flip rolls back to it instantly.

The shape is set by two measurements. First, the 12 `add_*_node` tools cost 6,187 tokens of bound
schema; a fully-typed discriminated union measured **worse** at 7,598 because the complete Pydantic
configs dominate; a loose batch tool measures **164**. Second, the outline read costs ~25 tokens a
node against 3,030 (average) or 13,794 (largest) for the raw document.

So: one loose batch tool for authoring, `get_node_type_schema` as the on-demand schema channel, and
an outline as the default read. Loose is not a compromise here — it is the matching design for a
store that is deliberately loose and validates at compile time.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


def create_workflow_read_tools(
    *,
    workflow_id: Optional[str],
    load_graph,
) -> List[Any]:
    """Read tools. Bound in both tiers — inspecting is never restricted.

    ``load_graph`` is an async callable returning ``(nodes, edges)`` normalized rows for the
    focused workflow. Injected rather than imported so these stay unit-testable without a database
    and so the caller owns the session.
    """
    from app.services.workflow_composer_view import (
        build_composer_view,
        build_outline,
        patch_text as _patch_text,
        read_text as _read_text,
        search_text as _search_text,
    )

    def _need_focus() -> Optional[Dict[str, Any]]:
        if not workflow_id:
            return {
                "error": "No workflow is focused. Ask the user to focus one before reading it."
            }
        return None

    async def get_workflow_outline() -> Dict[str, Any]:
        """List every node in the focused workflow with its type, name and connections.

        Start here. This is the cheap, whole-graph view — it deliberately carries NO node
        configuration, so reading it costs about 25 tokens per node instead of the several
        thousand a full document costs. Once you know which nodes matter, fetch just those with
        `get_nodes`.
        """
        blocked = _need_focus()
        if blocked:
            return blocked
        nodes, edges = await load_graph()
        return build_outline(nodes, edges)

    async def get_nodes(node_ids: List[str]) -> Dict[str, Any]:
        """Read the full configuration of specific nodes, by id.

        Ask for the nodes you actually need — every extra node's configuration stays in your
        context for the rest of the turn. Any text field longer than a couple of sentences comes
        back as a reference (`$text` with a hash, size and first line) rather than its contents;
        use `read_node_text` if you need to see it, and simply leave it alone if you do not — an
        untouched field costs you nothing.
        """
        blocked = _need_focus()
        if blocked:
            return blocked
        nodes, edges = await load_graph()
        return build_composer_view(nodes, edges, node_ids=node_ids)

    async def read_node_text(
        node_id: str,
        field: str,
        offset: Optional[int] = None,
        limit: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Read the full text behind a `$text` reference.

        Args:
            node_id: the node holding the field.
            field: dotted path within the node's config, e.g. "system_prompt" or
                "messages.0.content".
            offset: 1-based first line to return. Omit to read from the start.
            limit: how many lines to return. Omit to read to the end.
        """
        blocked = _need_focus()
        if blocked:
            return blocked
        node = await _find_node(load_graph, node_id)
        if node is None:
            return {"error": f"No node {node_id!r} in this workflow."}
        return _read_text(node.get("config") or {}, field, offset, limit)

    async def search_node_text(node_id: str, field: str, pattern: str) -> Dict[str, Any]:
        """Find a regular expression inside a large text field without reading all of it.

        Returns matching lines with their line numbers, which you can pass straight to
        `read_node_text(offset=...)`.
        """
        blocked = _need_focus()
        if blocked:
            return blocked
        node = await _find_node(load_graph, node_id)
        if node is None:
            return {"error": f"No node {node_id!r} in this workflow."}
        return _search_text(node.get("config") or {}, field, pattern)

    return [
        get_workflow_outline,
        get_nodes,
        read_node_text,
        search_node_text,
    ]


def create_workflow_author_tools(
    *,
    workflow_id: Optional[str],
    load_graph,
    apply_operations,
) -> List[Any]:
    """Authoring tools. Bound only after `enter_build_mode`.

    ``apply_operations`` is an async callable taking the operation list and returning a compact
    summary. Injected for the same reasons as ``load_graph``.
    """
    from app.services.workflow_composer_view import patch_text as _patch_text

    async def apply_workflow_edit(operations: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Apply a batch of changes to the focused workflow in ONE call.

        Pass every change you intend to make together. Nodes are positioned for you, edges are
        derived from `connect_to`, and the whole batch is validated before anything is written —
        on failure nothing is applied and you get field-level errors back.

        Each operation is an object with an `op` key:

            {"op": "add_node", "id": "...", "node_type": "llm", "name": "...",
             "config": {...}, "connect_from": "<id or __start__>", "connect_to": ["<id>"]}
            {"op": "update_node", "id": "...", "config": {...}}
            {"op": "remove_node", "id": "...", "reconnect": true}
            {"op": "connect", "source": "...", "target": "..."}
            {"op": "disconnect", "source": "...", "target": "..."}

        Call `get_node_type_schema(node_type)` first if you have not already seen that type's
        configuration shape in this conversation.

        Returns a summary of what changed — not the resulting workflow. Read it back with
        `get_workflow_outline` if you need to.
        """
        if not workflow_id:
            return {"error": "No workflow is focused. Ask the user to focus one before editing."}
        if not operations:
            return {"error": "No operations supplied."}
        return await apply_operations(operations)

    async def patch_node_text(node_id: str, field: str, old: str, new: str) -> Dict[str, Any]:
        """Replace an exact piece of text inside a large field, without rewriting the whole field.

        Use this to edit a long prompt you have not read in full. `old` must appear exactly once —
        if it appears more than once the edit is refused, because neither of us can tell which
        occurrence was meant. Include enough surrounding text to make it unique.
        """
        if not workflow_id:
            return {"error": "No workflow is focused."}
        node = await _find_node(load_graph, node_id)
        if node is None:
            return {"error": f"No node {node_id!r} in this workflow."}
        outcome = _patch_text(node.get("config") or {}, field, old, new)
        if "error" in outcome:
            return outcome
        return await apply_operations(
            [{"op": "set_node_field", "id": node_id, "field": field, "value": outcome["text"]}]
        )

    return [apply_workflow_edit, patch_node_text]


async def _find_node(load_graph, node_id: str) -> Optional[Dict[str, Any]]:
    nodes, _edges = await load_graph()
    for node in nodes:
        if node["id"] == node_id:
            return node
    return None


# Names the tier middleware withholds until the agent asks to build. Kept next to the factories so
# a renamed tool is renamed here in the same edit — a stale entry would silently stop withholding
# it, which degrades to v1 rather than breaking, but also silently loses the saving.
AUTHORING_TOOL_NAMES = frozenset(
    {
        "apply_workflow_edit",
        "patch_node_text",
    }
)
