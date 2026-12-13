"""Graph read and write for the composer's workflow tools.

This is where the pieces built across phases 1-5 finally meet a caller: the projection produces the
rows the tools read, the compile boundary decides whether a batch may be written, the layout engine
positions what the batch added, and the sync keeps the normalized tables current.

One write path, one shape:

    load current document
      -> apply the batch to a COPY
      -> compile: errors mean nothing is written
      -> incremental layout for what the batch disturbed
      -> persist
      -> reconcile the normalized rows
      -> return a compact SUMMARY, never the resulting workflow

The last line is deliberate. A workflow-shaped result is the second path by which a 50,000-token
prompt reaches the model — the first being a full read — and it is the easier of the two to close.
"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


def create_graph_access(
    *,
    workflow_id: Optional[str],
    db_session_maker: Any,
) -> Tuple[Callable, Callable]:
    """Build the ``(load_graph, apply_operations)`` pair the workflow tools are injected with.

    Injected rather than imported by the tools so the tool layer stays unit-testable without a
    database and so this module owns the transaction boundary.
    """

    async def _read_schema(db) -> Tuple[Any, Dict[str, Any]]:
        from sqlalchemy import select

        from app.models.workflow import Workflow

        row = (
            await db.execute(select(Workflow).where(Workflow.id == uuid.UUID(str(workflow_id))))
        ).scalar_one_or_none()
        if row is None:
            return None, {}
        return row, row.workflow_schema or {}

    async def load_graph() -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Normalized nodes and edges for the focused workflow.

        Projected in memory rather than selected from ``workflow_nodes``. During the transition the
        document is still authoritative, so reading the rows would mean either reconciling on every
        read — a write on a read path — or risking a stale answer. The rows are kept current by the
        WRITE path instead, which is both rarer and the only thing that can invalidate them.
        """
        from app.services.workflow_graph_projection import project_schema

        if not workflow_id:
            return [], []
        async with db_session_maker() as db:
            _row, schema = await _read_schema(db)
        return project_schema(schema)

    async def apply_operations(operations: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Apply a batch. Writes nothing unless the whole batch compiles."""
        from app.services.composer.composer_tools import _get_write_lock, _sanitize_node_configs
        from app.services.workflow_compile import compile_workflow
        from app.services.workflow_edit_ops import EditError, apply_operations as _apply
        from app.services.workflow_graph_sync import ensure_graph_rows

        if not workflow_id:
            return {"error": "No workflow is focused."}

        # Serialise composer writes to one workflow. The model can only emit one tool call at a
        # time, but a resumed run and a live run can overlap.
        async with _get_write_lock(str(workflow_id)):
            async with db_session_maker() as db:
                row, schema = await _read_schema(db)
                if row is None:
                    return {"error": f"Workflow {workflow_id} not found."}

                try:
                    candidate, summary = _apply(schema, operations)
                except EditError as exc:
                    return exc.as_dict()

                _sanitize_node_configs(candidate)
                compiled = compile_workflow(candidate)
                if not compiled.ok:
                    # Nothing is written. The diagnostics name nodes and fields, so the composer can
                    # fix the batch instead of guessing at a positional Pydantic path.
                    return {
                        "error": "The batch was not applied because it does not compile.",
                        "problems": [d.as_dict() for d in compiled.errors],
                    }

                _position(schema, candidate)

                row.workflow_schema = candidate
                row.updated_at = datetime.now(timezone.utc)
                row.edit_version = (row.edit_version or 0) + 1
                # Read it here, not after the block: once the session closes the instance is
                # detached and touching an attribute would trigger a refresh with no session.
                edit_version = row.edit_version
                workflow_pk = row.id

                try:
                    await ensure_graph_rows(db, workflow_pk, candidate)
                except Exception:
                    # The rows are a derived read-model and self-heal on the next reconcile, so a
                    # failure here must never lose the edit the user actually made.
                    logger.warning(
                        "Graph row reconcile failed for workflow %s; rows will rebuild on the "
                        "next read",
                        workflow_id,
                        exc_info=True,
                    )

                await db.commit()

        # Tell any open canvas that the document it is showing has changed. This writes the
        # CANONICAL workflow row, not a pending snapshot, so without this the canvas keeps
        # rendering a version that no longer exists — the nodes are already saved and simply
        # invisible until something else makes the page re-read.
        #
        # After the commit and outside the lock, deliberately: a subscriber reacts by re-reading
        # or re-rendering, and publishing any earlier would race it against the state the edit was
        # meant to replace. Best-effort — a notification that fails must never undo an edit the
        # user actually made.
        await _announce(
            workflow_id, edit_version, candidate, summary.get("applied", len(operations))
        )

        summary["warnings"] = [d.as_dict() for d in compiled.warnings]
        summary["applied"] = len(operations)
        summary["edit_version"] = edit_version
        return summary

    return load_graph, apply_operations


async def _announce(
    workflow_id: Any, version: int, schema: Dict[str, Any], applied: int
) -> None:
    """Publish an accepted batch on both channels a listener might be on.

    There are two, because two independent mechanisms grew for the same event and each has a real
    consumer:

      * ``workflow:updated`` is what reaches the CANVAS. The collaboration server subscribes to it,
        looks up the room for `workflow_id`, and re-emits it to every client in that room. It is a
        single global channel, not one per workflow — routing happens on the payload.
      * ``workflow:{id}:changes`` is what the REST update path has always published, and an SSE
        endpoint relays it verbatim to anything subscribed there.

    The canvas one carries the WHOLE document, deliberately. Its client only re-renders when the
    message contains `workflow`, because the alternative — a bare version number that triggers a
    refetch — turns one edit into a request per client per keystroke of the model's output.

    `version`, not `edit_version`: the relay reads `data.version` and defaults it to 0, so the
    wrong key would arrive as version 0 and be discarded as older than what the client already has.
    """
    payload = {
        "workflow_id": str(workflow_id),
        "version": version,
        "source": "composer",
        "workflow": {
            "nodes": schema.get("nodes") or [],
            "edges": schema.get("edges") or [],
            "metadata": schema.get("metadata") or {},
            "state_schema": schema.get("state_schema") or {},
        },
        "changes_made": applied,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    try:
        from app.services.redis_event_service import get_redis_service

        redis = (await get_redis_service())._redis
        await redis.publish("workflow:updated", json.dumps(payload, default=str))
        await redis.publish(
            f"workflow:{workflow_id}:changes",
            json.dumps({**payload, "type": "workflow_updated"}, default=str),
        )
    except Exception:
        logger.warning(
            "Failed to publish composer edit for workflow %s; the edit is saved but open canvases "
            "will not see it until they reload",
            workflow_id,
            exc_info=True,
        )


def _position(before: Dict[str, Any], after: Dict[str, Any]) -> None:
    """Give the batch's new nodes real coordinates, in place, before anything is persisted.

    Incremental rather than full: a relayout after every composer edit would destroy a canvas the
    user arranged, and would leave no meaningful delta for the frontend to animate.

    A layout failure is logged and swallowed. The edit is what the user asked for; coordinates are
    a presentation detail, and a node briefly at the origin is a far better outcome than losing the
    node.
    """
    from app.services.workflow_graph_projection import project_schema
    from app.services.workflow_layout import layout_impact, layout_incremental

    try:
        before_nodes, before_edges = project_schema(before)
        after_nodes, after_edges = project_schema(after)
        impact = layout_impact(before_nodes, before_edges, after_nodes, after_edges)
        positions = layout_incremental(after_nodes, after_edges, impact)
        if not positions:
            return
        for node in after.get("nodes") or []:
            placed = positions.get(node.get("id"))
            if placed:
                node["x"], node["y"] = placed["x"], placed["y"]
    except Exception:
        logger.warning("Layout failed; new nodes keep their construction position", exc_info=True)
