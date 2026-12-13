"""Durable workflow-run persistence (composer Track C).

Best-effort mirror of the run lifecycle into the ``workflow_runs`` table
(the durable system-of-record introduced in PR-1). The live SSE stream,
replay buffer and node-level event firehose stay in Redis (~1h TTL); only
the run-level *summary* is persisted here.

Write path (PR-2):
- ``persist_run_start``  — called at the executor entry (execute/resume
  background). Upserts the row to ``running``; on a resume it flips an
  existing ``interrupted`` row back to ``running`` (NOT a no-op).
- ``persist_run_terminal`` — called alongside the terminal ``set_status``
  sites. Maps the executor/Redis status to the durable status and stamps
  ``completed_at`` / ``duration_seconds`` / ``error_message`` /
  ``output_summary`` for truly-final states.
All run-path helpers are best-effort (log-don't-raise) so a mirror
failure can never break a live run; a trusted synchronous caller opts into
fail-closed with ``strict=True``.
"""
import json
import logging
import uuid as _uuid
from typing import Any, Optional

from sqlalchemy import func, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from ..models.workflow_run import WorkflowRun

logger = logging.getLogger(__name__)

# Hard cap on persisted JSONB payloads so a runaway output cannot bloat
# the row (the unbounded node firehose lives in Redis, never here).
_SIZE_CAP_BYTES = 64 * 1024

# Executor / Redis status -> durable workflow_runs.status.
# The executor writes Redis status "completed"; the durable enum uses
# "succeeded" (matching WorkflowScheduleRun's CHECK).
_DURABLE_STATUS = {
    "pending": "pending",
    "running": "running",
    "completed": "succeeded",
    "succeeded": "succeeded",
    "failed": "failed",
    "cancelled": "cancelled",
    "interrupted": "interrupted",
    "skipped": "skipped",
}

# Statuses that finalize a run (set completed_at + duration).
# `interrupted` is a durable TRANSIENT — it does not finalize the row.
_FINAL_STATUSES = {"succeeded", "failed", "cancelled", "skipped"}


def _uid(val: Any) -> Optional[_uuid.UUID]:
    """Coerce a str/UUID into uuid.UUID for the UUID columns (None-safe)."""
    if val is None:
        return None
    return val if isinstance(val, _uuid.UUID) else _uuid.UUID(str(val))


def _cap(payload: Optional[Any]) -> Optional[Any]:
    """Bound a JSONB payload to ``_SIZE_CAP_BYTES``.

    Over-cap payloads are replaced by a small marker recording the
    original size and (for dicts) the top-level keys that were dropped.
    """
    if payload is None:
        return None
    try:
        size = len(json.dumps(payload, default=str).encode("utf-8"))
    except (TypeError, ValueError):
        return {"truncated": True, "reason": "unserializable"}
    if size <= _SIZE_CAP_BYTES:
        return payload
    return {
        "truncated": True,
        "original_size": size,
        "kept_keys": list(payload.keys())[:20] if isinstance(payload, dict) else None,
    }


async def persist_run_start(
    db_session_maker: Any,
    *,
    run_id: str,
    organization_id: Any,
    trigger_type: str = "manual",
    is_ad_hoc: bool = False,
    workflow_id: Any = None,
    user_id: Any = None,
    api_key_id: Any = None,
    schedule_id: Any = None,
    composer_chat_id: Any = None,
    thread_id: Optional[str] = None,
    chat_id: Any = None,
    deployment_id: Any = None,
    mcp_invocation_id: Any = None,
    mcp_server_id: Any = None,
    mcp_service_principal_id: Any = None,
    mcp_tool_id: Any = None,
    mcp_key_id: Any = None,
    mcp_oauth_grant_id: Any = None,
    correlation_id: Any = None,
    project_request_log_id: Any = None,
    project_id: Any = None,
    project_endpoint_id: Any = None,
    project_external_user_id: Any = None,
    project_correlation_id: Any = None,
    input_snapshot: Optional[Any] = None,
    trigger_node_id: Optional[str] = None,
    strict: bool = False,
) -> None:
    """Upsert a run row at START (status=running).

    Idempotent on ``run_id``: a fresh run inserts; a resume flips the
    existing ``interrupted`` row back to ``running`` while preserving the
    original ``started_at``. Existing background callers remain best-effort;
    trusted synchronous callers may fail closed with ``strict=True``.

    ``trigger_node_id`` is written on INSERT only — deliberately absent from the
    conflict clause below. A resume re-enters this function without one, and
    including it would let the second write erase which trigger actually started
    the run, which is the one fact the row exists to preserve.
    """
    try:
        async with db_session_maker() as db:
            stmt = (
                pg_insert(WorkflowRun)
                .values(
                    run_id=run_id,
                    organization_id=_uid(organization_id),
                    trigger_type=trigger_type,
                    is_ad_hoc=is_ad_hoc,
                    workflow_id=_uid(workflow_id),
                    user_id=_uid(user_id),
                    api_key_id=_uid(api_key_id),
                    schedule_id=_uid(schedule_id),
                    composer_chat_id=_uid(composer_chat_id),
                    thread_id=thread_id,
                    chat_id=_uid(chat_id),
                    deployment_id=_uid(deployment_id),
                    mcp_invocation_id=_uid(mcp_invocation_id),
                    mcp_server_id=_uid(mcp_server_id),
                    mcp_service_principal_id=_uid(mcp_service_principal_id),
                    mcp_tool_id=_uid(mcp_tool_id),
                    mcp_key_id=_uid(mcp_key_id),
                    mcp_oauth_grant_id=_uid(mcp_oauth_grant_id),
                    correlation_id=_uid(correlation_id),
                    project_request_log_id=_uid(project_request_log_id),
                    project_id=_uid(project_id),
                    project_endpoint_id=_uid(project_endpoint_id),
                    project_external_user_id=_uid(project_external_user_id),
                    project_correlation_id=_uid(project_correlation_id),
                    input_snapshot=_cap(input_snapshot),
                    trigger_node_id=trigger_node_id,
                    status="running",
                    started_at=func.now(),
                )
                .on_conflict_do_update(
                    index_elements=["run_id"],
                    set_={
                        "status": "running",
                        "started_at": func.coalesce(WorkflowRun.started_at, func.now()),
                        "updated_at": func.now(),
                    },
                )
            )
            await db.execute(stmt)
            await db.commit()
    except Exception as e:
        logger.warning("[workflow_runs] persist_run_start failed for %s: %s", run_id, e)
        if strict:
            raise


async def persist_run_terminal(
    db_session_maker: Any,
    *,
    run_id: str,
    status: str,
    organization_id: Any = None,
    error: Optional[str] = None,
    output_summary: Optional[Any] = None,
    strict: bool = False,
) -> None:
    """Upsert terminal/transition state for a run.

    ``status`` is the executor/Redis status (e.g. "completed", "failed",
    "cancelled", "interrupted"); it is mapped to the durable enum. The
    INSERT branch (terminal without a prior START row) needs
    ``organization_id`` to satisfy NOT NULL — when absent and no row
    exists, the write fails safe (logged, run unaffected).
    """
    durable = _DURABLE_STATUS.get(status, status)
    is_final = durable in _FINAL_STATUSES
    capped_output = _cap(output_summary)
    try:
        async with db_session_maker() as db:
            values = {
                "run_id": run_id,
                "status": durable,
                "error_message": error,
                "output_summary": capped_output,
            }
            if organization_id is not None:
                values["organization_id"] = _uid(organization_id)
            if is_final:
                values["completed_at"] = func.now()

            update_set = {
                "status": durable,
                "error_message": error,
                "output_summary": capped_output,
                "updated_at": func.now(),
            }
            if is_final:
                update_set["completed_at"] = func.now()
                update_set["duration_seconds"] = func.extract(
                    "epoch", func.now() - func.coalesce(WorkflowRun.started_at, func.now())
                )

            stmt = pg_insert(WorkflowRun).values(**values).on_conflict_do_update(
                index_elements=["run_id"],
                set_=update_set,
            )
            await db.execute(stmt)
            await db.commit()
    except Exception as e:
        logger.warning("[workflow_runs] persist_run_terminal failed for %s: %s", run_id, e)
        if strict:
            raise


# Reconciliation bounds. A run whose terminal write was lost (e.g. the
# known prod stale-pool asyncpg "connection is closed" bug) would otherwise
# sit forever as running/interrupted with no Redis TTL to clean it.
_RUNNING_STALE_SQL = """
UPDATE workflow_runs
SET status = 'failed',
    error_message = COALESCE(error_message, 'reconciled: no terminal write'),
    completed_at = COALESCE(completed_at, now()),
    duration_seconds = COALESCE(duration_seconds,
                                EXTRACT(EPOCH FROM (now() - started_at))),
    updated_at = now()
WHERE (status IN ('running', 'pending') AND updated_at < now() - INTERVAL '2 hours')
   OR (status = 'interrupted'           AND updated_at < now() - INTERVAL '7 days')
"""


async def reconcile_stale_runs() -> int:
    """Fail runs that never received a terminal write. Best-effort.

    - running/pending older than 2h (> the 1h default workflow timeout + margin)
    - interrupted older than 7d (matches the HITL pending-sentinel expiry)

    Intended to be invoked from the startup recurring-migration block.
    Returns the number of rows reconciled.
    """
    from ..core.database import AsyncSessionLocal
    try:
        async with AsyncSessionLocal() as db:
            result = await db.execute(text(_RUNNING_STALE_SQL))
            await db.commit()
            n = result.rowcount or 0
            if n:
                logger.info("[workflow_runs] reconciled %s stale run(s) to failed", n)
            return n
    except Exception as e:
        logger.warning("[workflow_runs] reconcile_stale_runs failed: %s", e)
        return 0


# ==================== Reads (FE preview + detail) ====================
# Org-scoping is the ONLY tenant guard (no RLS) — every read pins
# organization_id. The list is preview-optimized: it selects light columns
# only (never the heavy input_snapshot/output_summary JSONB) so the query
# is served by the (workflow_id|organization_id, created_at) indexes.

# List column set — NOT input_snapshot/output_summary (kept light; the
# `has_output` boolean tells the FE whether a detail fetch will have output).
_LIST_COLS = (
    "id, run_id, workflow_id, trigger_type, is_ad_hoc, status, started_at, completed_at, "
    "duration_seconds, error_message, created_at, (output_summary IS NOT NULL) AS has_output"
)


async def list_runs(
    db: Any,
    *,
    organization_id: Any,
    workflow_id: Any = None,
    status: Optional[str] = None,
    trigger_type: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple:
    """Org-scoped run-history list (newest first). Returns (rows, has_more).

    ``workflow_id`` set → per-workflow history; absent → org-wide. Filters
    are bound params; the interpolated clause is column predicates only.

    No ``COUNT(*)``: that is a Seq Scan over the whole filtered set
    (O(history size) — the measured latency hotspot), whereas the LIMIT'd
    list is an O(page) ordered index scan. We fetch ``limit + 1`` rows and
    derive ``has_more`` instead; the next page is ``offset + limit``.
    """
    conds = ["organization_id = :org"]
    params: dict = {"org": _uid(organization_id), "limit": limit + 1, "offset": offset}
    if workflow_id is not None:
        conds.append("workflow_id = :wf")
        params["wf"] = _uid(workflow_id)
    if status is not None:
        conds.append("status = :st")
        params["st"] = status
    if trigger_type is not None:
        conds.append("trigger_type = :tt")
        params["tt"] = trigger_type
    where = " AND ".join(conds)

    rows = (await db.execute(
        text(f"SELECT {_LIST_COLS} FROM workflow_runs WHERE {where} "
             f"ORDER BY created_at DESC LIMIT :limit OFFSET :offset"),
        params,
    )).mappings().all()
    has_more = len(rows) > limit
    return [dict(r) for r in rows[:limit]], has_more


async def get_run(db: Any, *, organization_id: Any, run_pk: Any) -> Optional[dict]:
    """Single run by PK, org-scoped (returns None cross-tenant → caller 404s)."""
    row = (await db.execute(
        text("SELECT * FROM workflow_runs WHERE id = :id AND organization_id = :org"),
        {"id": _uid(run_pk), "org": _uid(organization_id)},
    )).mappings().first()
    return dict(row) if row else None


async def get_run_by_run_id(db: Any, *, organization_id: Any, run_id: str) -> Optional[dict]:
    """Single run by the executor's run_id (str), org-scoped.

    Used by the composer test-run tool to read back the outcome of a run it
    just fired (it minted the run_id; the table PK id is unknown to it).
    """
    row = (await db.execute(
        text("SELECT * FROM workflow_runs WHERE run_id = :rid AND organization_id = :org"),
        {"rid": run_id, "org": _uid(organization_id)},
    )).mappings().first()
    return dict(row) if row else None


async def run_exists_for_thread(
    db: Any, *, organization_id: Any, thread_id: str
) -> bool:
    """True iff the org owns at least one run on this LangGraph ``thread_id``.

    Every workflow execution (ad-hoc / manual / api / scheduled, ephemeral or
    chat-backed) persists a ``workflow_runs`` row carrying both ``thread_id``
    and ``organization_id`` via :func:`persist_run_start`, so this org-scoped
    existence check binds a ``thread_id`` to its owning org. The
    ``/workflows/state/{thread_id}`` and ``/workflows/resume/{thread_id}``
    endpoints need it because the LangGraph checkpoint table they read/mutate
    has NO tenant column of its own.
    """
    row = (await db.execute(
        text("SELECT 1 FROM workflow_runs WHERE thread_id = :tid "
             "AND organization_id = :org LIMIT 1"),
        {"tid": thread_id, "org": _uid(organization_id)},
    )).first()
    return row is not None
