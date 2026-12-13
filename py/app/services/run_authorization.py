"""Centralised run-ownership authorization for the SSE "listen" endpoints.

Three endpoints stream live workflow / agent run events by ``run_id`` over SSE:

  - ``GET /workflows/listen/{run_id}``
  - ``GET /composer/chat/{chat_id}/listen/{run_id}``
  - ``GET /assistant/chat/{chat_id}/listen/{run_id}``

Each depends on org MEMBERSHIP (the caller is an authenticated member of *some*
org), but membership alone never ties the ``run_id`` to the caller's org/chat.
Without the guards below, any authenticated member of any org could subscribe
to any ``run_id`` (and replay its buffered history) and read another tenant's
live node outputs / interrupts / final results — a cross-tenant IDOR
(CWE-639). This module is the single place that decision lives so all three
endpoints (and any future one) share one implementation.

Two ownership topologies, hence two helpers:

* **Workflow runs** (``/workflows/listen``) are persisted in the org-scoped
  ``workflow_runs`` table, so the DB row is authoritative
  (:func:`assert_run_in_org`). The Redis status key
  (``workflow:run:{run_id}:status``) also records ``organization_id`` and is
  the ephemeral fallback for the brief window *before* the post-response
  background executor has persisted the row (it writes both the row and the
  status key only after the HTTP response returns — see
  ``api/workflows.py`` ``/run`` → ``execute_workflow_in_background``). To
  absorb that just-started race we bounded-retry, but we only ever ALLOW on a
  positive org match, so the retry cannot open a hole.

* **Composer / assistant runs** are *agent* runs (no ``workflow_runs`` row in
  v1 — ``composer_chat_id`` is reserved/unwritten). Their binding is:
  (a) the chat is org-scoped — the caller MUST already have validated this via
  ``ComposerService.get_composer_chat(chat_id, org, kind=...)`` — and (b) the
  run must belong to *that* chat (:func:`assert_run_in_chat`). The chat's
  ``running_id`` is committed synchronously *before* the run's background task
  is scheduled (``composer.py`` / ``assistant.py`` start endpoints commit
  ``set_running`` then ``add_task``), so it binds the live/interrupted run
  race-free; the Redis status ``thread_id`` binds a recently-finished run still
  inside the 1h status window (``running_id`` is cleared to ``None`` on
  completion).

Deny policy (both helpers): on a cross-tenant / cross-chat / unknown / unproven
``run_id`` we raise **404** (never 403) so we do not confirm the run's
existence to a caller who does not own it, and we keep the response identical
across all three endpoints. We **never default-allow**: if no source can
confirm ownership, we deny.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from fastapi import HTTPException

from ..core.database import async_session_maker
from .workflow_run_service import get_run_by_run_id, run_exists_for_thread

logger = logging.getLogger(__name__)

# Bounded retry for the just-started workflow-run race: the DB row AND the
# Redis status key are both written by the background executor that FastAPI
# only runs AFTER the /run response is sent, so a fast FE that opens /listen
# immediately can momentarily find neither. ~1.4s ceiling (7 gaps * 0.2s);
# only ever ALLOWS on a positive org match, so retrying cannot open a hole.
RUN_OWNERSHIP_RETRY_ATTEMPTS = 8
RUN_OWNERSHIP_RETRY_DELAY_SECONDS = 0.2

# Identical 404 across all three endpoints — do not leak run existence.
_RUN_NOT_FOUND_DETAIL = "Run not found"


def _norm(value: Any) -> Optional[str]:
    """Stringify for comparison; ``None`` stays ``None`` (never matches)."""
    return str(value) if value is not None else None


async def _run_owned_in_db(run_id: str, organization_id: Any) -> bool:
    """True iff an org-scoped ``workflow_runs`` row exists for ``run_id``.

    ``get_run_by_run_id`` filters by ``organization_id`` itself, so a row
    means the run belongs to ``organization_id``; ``None`` means either
    not-yet-persisted OR a different org (indistinguishable here — both
    resolve to "cannot confirm ownership", which the caller treats as
    keep-retrying / deny, never allow).
    """
    try:
        async with async_session_maker() as db:
            row = await get_run_by_run_id(
                db, organization_id=organization_id, run_id=run_id
            )
        return row is not None
    except Exception as exc:  # pragma: no cover - defensive; never default-allow
        logger.warning(
            "[run_authz] workflow_runs lookup failed for run_id=%s: %s",
            run_id, exc,
        )
        return False


async def assert_run_in_org(
    run_id: str,
    organization_id: Any,
    redis_service: Any,
) -> None:
    """Authorize that ``run_id`` belongs to ``organization_id``, else raise 404.

    DB-authoritative (``workflow_runs``, org-scoped) with the Redis status key
    as the ephemeral fallback, plus a bounded retry to absorb the just-started
    race. Used by ``/workflows/listen`` and ``/workflows/cancel``. Never
    default-allows.
    """
    caller_org = _norm(organization_id)
    if not caller_org:
        # Caller is not acting within an org → cannot own any run.
        raise HTTPException(status_code=404, detail=_RUN_NOT_FOUND_DETAIL)

    for attempt in range(RUN_OWNERSHIP_RETRY_ATTEMPTS):
        # 1) DB authoritative.
        if await _run_owned_in_db(run_id, organization_id):
            return

        # 2) Redis status fallback (ephemeral / not-yet-persisted runs).
        status = await redis_service.get_status(run_id)
        if status is not None:
            run_org = _norm(status.get("organization_id"))
            if run_org is not None:
                if run_org == caller_org:
                    return
                # Known foreign owner — deny now, retrying cannot change this.
                logger.warning(
                    "[run_authz] cross-tenant run listen/cancel denied: "
                    "caller_org=%s run_org=%s run_id=%s",
                    caller_org, run_org, run_id,
                )
                raise HTTPException(
                    status_code=404, detail=_RUN_NOT_FOUND_DETAIL
                )
            # status present but no org recorded → unknown; keep retrying.

        # 3) Neither source can confirm yet → wait out the just-started race.
        if attempt < RUN_OWNERSHIP_RETRY_ATTEMPTS - 1:
            await asyncio.sleep(RUN_OWNERSHIP_RETRY_DELAY_SECONDS)

    # Budget exhausted with no positive ownership match → deny.
    logger.info(
        "[run_authz] run listen/cancel denied (ownership unconfirmed): "
        "caller_org=%s run_id=%s",
        caller_org, run_id,
    )
    raise HTTPException(status_code=404, detail=_RUN_NOT_FOUND_DETAIL)


async def _thread_owned_in_db(thread_id: str, organization_id: Any) -> bool:
    try:
        async with async_session_maker() as db:
            return await run_exists_for_thread(
                db, organization_id=organization_id, thread_id=thread_id
            )
    except Exception as exc:  # pragma: no cover - defensive; never default-allow
        logger.warning(
            "[run_authz] workflow_runs thread lookup failed for thread_id=%s: %s",
            thread_id, exc,
        )
        return False


async def assert_thread_in_org(thread_id: str, organization_id: Any) -> None:
    """Authorize that a LangGraph ``thread_id`` belongs to ``organization_id``.

    Used by ``/workflows/state/{thread_id}`` and ``/workflows/resume/{thread_id}``,
    which read / mutate a checkpoint keyed only by ``thread_id`` (the LangGraph
    checkpoint table has no tenant column). Ownership is bound via the
    org-scoped ``workflow_runs.thread_id`` (every run persists one); the bounded
    retry absorbs the just-started race. Raises 404 on a foreign / unknown
    thread — never default-allows.
    """
    caller_org = _norm(organization_id)
    if not caller_org:
        raise HTTPException(status_code=404, detail="Workflow state not found")

    for attempt in range(RUN_OWNERSHIP_RETRY_ATTEMPTS):
        if await _thread_owned_in_db(thread_id, organization_id):
            return
        if attempt < RUN_OWNERSHIP_RETRY_ATTEMPTS - 1:
            await asyncio.sleep(RUN_OWNERSHIP_RETRY_DELAY_SECONDS)

    logger.info(
        "[run_authz] thread state/resume denied (ownership unconfirmed): "
        "caller_org=%s thread_id=%s",
        caller_org, thread_id,
    )
    raise HTTPException(status_code=404, detail="Workflow state not found")


async def assert_run_in_chat(
    run_id: str,
    *,
    chat_id: Any,
    running_id: Any,
    organization_id: Any,
    redis_service: Any,
) -> None:
    """Authorize that ``run_id`` belongs to the given composer/assistant chat.

    PRECONDITION: the caller MUST already have validated that the chat belongs
    to the caller's org (e.g. ``ComposerService.get_composer_chat(chat_id, org,
    kind=...)`` returned non-None). This helper only binds ``run_id`` to *that*
    specific chat:

      1. ``running_id == run_id`` → the chat's live/interrupted run. Committed
         synchronously at start (race-free), so the just-started case needs no
         retry here.
      2. Redis ``status.thread_id == chat_id`` → a recently-finished run still
         in the 1h status window (``running_id`` is cleared on completion).

    Anything else (a foreign run, another chat's run in the same or another
    org, or an expired/unknown run) → 404. Binds run→chat, and since chat→org
    was already validated, this also enforces run→org.
    """
    rid = _norm(run_id)

    # 1) The chat's current (live or interrupted) run — race-free binding.
    if running_id is not None and _norm(running_id) == rid:
        return

    # 2) Recently-finished run still in the Redis status window.
    status = await redis_service.get_status(run_id)
    if status is not None:
        thread = _norm(status.get("thread_id"))
        run_org = _norm(status.get("organization_id"))
        if thread is not None and thread == _norm(chat_id) and (
            run_org is None or run_org == _norm(organization_id)
        ):
            return

    logger.warning(
        "[run_authz] chat-scoped run listen denied: run_id=%s not bound to "
        "chat_id=%s", run_id, chat_id,
    )
    raise HTTPException(status_code=404, detail=_RUN_NOT_FOUND_DETAIL)
