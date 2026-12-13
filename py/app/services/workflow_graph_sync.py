"""Keep the normalized graph rows in step with ``workflows.workflow_schema``.

The rows are a derived read-model, so this is a *reconcile*, not a dual-write. Callers do not have
to know whether the projection is current; they call :func:`ensure_graph_rows` and get rows that
match the document they passed in.

Why reconcile-on-read rather than write-through: ``workflow_schema`` is assigned from 16 call sites
across 6 modules with no choke point, and ``workflows.edit_version`` is incremented by exactly one
of them. Any write-through design therefore depends on 16 places (and every future 17th) remembering
to participate. Comparing a content hash depends on nobody remembering anything — a write that
forgets to reconcile is indistinguishable from one that never happened, and the next read fixes it.
"""
from __future__ import annotations

import hashlib
import logging
from typing import Any, Dict, Optional, Tuple

from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.workflow_graph import WorkflowEdge, WorkflowGraphSync, WorkflowNode
from app.services.workflow_graph_projection import canonical_hash, project_schema

logger = logging.getLogger(__name__)

# Namespace so this lock cannot collide with the fixed-integer advisory locks the startup
# migrations use (e.g. 991008 for the conditional-split migration).
_LOCK_NAMESPACE = "workflow_graph_sync"


def _advisory_lock_key(workflow_id: Any) -> int:
    """A stable signed 64-bit advisory-lock key for one workflow."""
    digest = hashlib.sha1(f"{_LOCK_NAMESPACE}:{workflow_id}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


async def ensure_graph_rows(
    db: AsyncSession,
    workflow_id: Any,
    schema: Optional[Dict[str, Any]],
    *,
    force: bool = False,
) -> Tuple[bool, int, int]:
    """Reconcile the normalized rows for ``workflow_id`` with ``schema``.

    Returns ``(rebuilt, node_count, edge_count)``.

    Writes into the caller's session and does NOT commit — the caller owns the transaction
    boundary, so a reconcile triggered from a read path can be committed alongside whatever else
    that request is doing (or rolled back with it).

    Concurrency: two requests observing the same stale hash would otherwise both delete-then-insert
    the same rows and can deadlock against each other. A transaction-scoped advisory lock keyed on
    the workflow serialises them; the loser re-reads the sync row, finds the hash current, and
    returns without touching anything.
    """
    source_hash = canonical_hash(schema)

    existing = (
        await db.execute(
            select(WorkflowGraphSync.source_hash).where(
                WorkflowGraphSync.workflow_id == workflow_id
            )
        )
    ).scalar_one_or_none()
    if existing == source_hash and not force:
        return False, 0, 0

    # Serialise concurrent rebuilds of the SAME workflow. Transaction-scoped, so it is released by
    # commit or rollback and cannot leak. The key is derived in Python rather than with PostgreSQL's
    # hashtext()/hashtextextended(), which are undocumented internals.
    await db.execute(
        text("SELECT pg_advisory_xact_lock(:key)"),
        {"key": _advisory_lock_key(workflow_id)},
    )

    # Re-read under the lock: another request may have rebuilt while we waited.
    existing = (
        await db.execute(
            select(WorkflowGraphSync.source_hash).where(
                WorkflowGraphSync.workflow_id == workflow_id
            )
        )
    ).scalar_one_or_none()
    if existing == source_hash and not force:
        return False, 0, 0

    node_rows, edge_rows = project_schema(schema or {})

    # Full replace rather than a diff. The rows are derived, so a diff would buy nothing but a
    # class of partial-update bugs; and edge ids are content-derived, so an unchanged edge keeps
    # its id across the replace and phase 6's realtime layer will not see churn.
    await db.execute(delete(WorkflowEdge).where(WorkflowEdge.workflow_id == workflow_id))
    await db.execute(delete(WorkflowNode).where(WorkflowNode.workflow_id == workflow_id))

    if node_rows:
        await db.execute(
            WorkflowNode.__table__.insert(),
            [{"workflow_id": workflow_id, **row} for row in node_rows],
        )
    if edge_rows:
        await db.execute(
            WorkflowEdge.__table__.insert(),
            [{"workflow_id": workflow_id, **row} for row in edge_rows],
        )

    await db.execute(
        pg_insert(WorkflowGraphSync.__table__)
        .values(
            workflow_id=workflow_id,
            source_hash=source_hash,
            node_count=len(node_rows),
            edge_count=len(edge_rows),
        )
        .on_conflict_do_update(
            index_elements=[WorkflowGraphSync.__table__.c.workflow_id],
            set_={
                "source_hash": source_hash,
                "node_count": len(node_rows),
                "edge_count": len(edge_rows),
                "synced_at": text("now()"),
            },
        )
    )

    logger.debug(
        "workflow_graph_sync rebuilt workflow=%s nodes=%d edges=%d",
        workflow_id,
        len(node_rows),
        len(edge_rows),
    )
    return True, len(node_rows), len(edge_rows)
