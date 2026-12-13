"""Composer Resume Service (Phase 0).

Pure helpers for the POST /composer/chat/{id}/resume endpoint. The 3-layer
concurrency guard described in master plan §6.4 + briefing §11.5.17 lives
here so the endpoint stays thin and the logic stays testable.

Refs:
  - MODULEX_COMPOSER_INTERRUPT_PLAN.md v2.1 §6.4, §9.2.
  - briefing §11.5.17 (Redis sentinel — no upstream substitute).
  - Skill: langgraph-persistence (Command(resume=...) over same thread_id
    rehydrates the agent from the checkpointer; no manual update_state).
  - Skill: langgraph-human-in-the-loop (Command(resume=...) is the only
    Command pattern intended as `astream*()` input).
Phase 5c verdict: simplified by upgrade (Phase 0.5 only).
"""
from __future__ import annotations

import enum
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.models.composer_chat_message import ComposerChatMessage
from app.models.composer_interrupt_audit import ComposerInterruptAudit

logger = logging.getLogger(__name__)


class ResumeGuardResult(str, enum.Enum):
    """Outcome of the read-only portion of the 3-layer resume guard.

    Layer 1 (request_id match) and Layer 2 (user_id match) live here.
    Layer 3 (atomic CAS-delete) is the caller's responsibility via
    `redis_service.clear_composer_pending_request(chat_id, expected_request_id=...)`.
    """

    AUTHORIZED = "authorized"
    REQUEST_NOT_FOUND = "request_not_found"  # -> HTTP 410
    FORBIDDEN = "forbidden"                  # -> HTTP 403


async def check_resume_authorization(
    redis_service,
    chat_id: str,
    request_id: str,
    user_id: str,
) -> ResumeGuardResult:
    """Layer 1+2 of the 3-layer resume guard (read-only check).

    Layer 3 (atomic delete) is done by the caller via
    `redis_service.clear_composer_pending_request(...)` AFTER this returns
    AUTHORIZED. Splitting read-check from atomic-delete keeps the read
    cheap and the delete a single Redis round-trip.
    """
    pending = await redis_service.get_composer_pending_request(chat_id)
    if pending is None:
        return ResumeGuardResult.REQUEST_NOT_FOUND
    if pending.get("request_id") != request_id:
        return ResumeGuardResult.REQUEST_NOT_FOUND
    if pending.get("triggered_by_user_id") != user_id:
        return ResumeGuardResult.FORBIDDEN
    return ResumeGuardResult.AUTHORIZED


async def mark_audit_resumed(
    db: AsyncSession,
    request_id: str,
    answered_by_user_id: str,
    response_payload: dict,
) -> Optional[int]:
    """Update the audit row for `request_id` to outcome='resumed'.

    Returns latency_ms (interrupt creation -> resume) for convenience, or
    None if no audit row was found (should not happen in normal flow).

    Caller commits the session.
    """
    # Fetch the row first to compute latency
    result = await db.execute(
        select(ComposerInterruptAudit).where(
            ComposerInterruptAudit.request_id == request_id
        )
    )
    row = result.scalar_one_or_none()
    if row is None:
        logger.warning(
            "mark_audit_resumed: no audit row for request_id=%s", request_id
        )
        return None

    now = datetime.now(timezone.utc)
    created_at = row.created_at
    latency_ms = int((now - created_at).total_seconds() * 1000)

    await db.execute(
        update(ComposerInterruptAudit)
        .where(ComposerInterruptAudit.request_id == request_id)
        .values(
            outcome="resumed",
            response_payload=response_payload,
            answered_by_user_id=uuid.UUID(answered_by_user_id),
            resolved_at=now,
            latency_ms=latency_ms,
        )
    )

    # Phase 0 follow-up: mutate the interrupted AI message's content JSONB
    # to close the Q/A pair in chat-history. The audit row's `run_id`
    # points at the interrupted run; that run produced exactly one AI
    # message carrying the HITL tool's bare tool_call + the
    # `user_input_request` block written at interrupt-fire time (executor
    # `__interrupt__` chunk handler). Here we flip that request block to
    # `answered=True` and append a sibling `user_input_response` block
    # carrying the user's selection. FE renderer + types already in place
    # (composer-message.tsx + lib/types/composer.ts) — zero FE diff.
    msg_result = await db.execute(
        select(ComposerChatMessage)
        .where(
            ComposerChatMessage.run_id == row.run_id,
            ComposerChatMessage.role == "ai",
            ComposerChatMessage.deleted_at.is_(None),
        )
        .order_by(ComposerChatMessage.created_at.desc())
        .limit(1)
    )
    msg = msg_result.scalar_one_or_none()
    if msg is not None and isinstance(msg.content, list):
        new_content = []
        flipped = False
        for block in msg.content:
            if (
                isinstance(block, dict)
                and block.get("type") == "user_input_request"
                and block.get("request", {}).get("request_id") == request_id
                and not block.get("answered", False)
            ):
                new_content.append({**block, "answered": True})
                flipped = True
            else:
                new_content.append(block)
        new_content.append({
            "type": "user_input_response",
            "response": response_payload,
            "request_id": request_id,
        })
        if not flipped:
            # Earlier chats predate the executor's interrupt-block write,
            # so the request block won't exist for legacy data. We still
            # append the response block so history is not strictly lossier
            # than before; the FE renderer falls back gracefully when the
            # back-reference lookup misses.
            logger.info(
                "mark_audit_resumed: no matching request block found for "
                "request_id=%s in run_id=%s message — appending response "
                "block only (legacy chat, pre-interrupt-block-write)",
                request_id, row.run_id,
            )
        msg.content = new_content
        flag_modified(msg, "content")
    else:
        logger.warning(
            "mark_audit_resumed: no AI message found for run_id=%s "
            "(audit row exists but message lookup missed) — skipping "
            "content block mutation",
            row.run_id,
        )

    return latency_ms


async def mark_audit_cancelled(
    db: AsyncSession,
    request_id: str,
) -> bool:
    """Flip a still-pending audit row to outcome='cancelled' (resolved_at=now).

    Used when a chat is cancelled while paused on an interrupt: the question
    will never be answered, so the audit must not stay 'pending'. The caller
    must ALSO clear the Redis pending sentinel — GET /chat re-presents a
    question only when BOTH the sentinel exists AND the audit is 'pending',
    so leaving either set would re-ask the question on every load.

    Returns True if a pending row was updated. Caller commits.
    """
    now = datetime.now(timezone.utc)
    result = await db.execute(
        update(ComposerInterruptAudit)
        .where(
            ComposerInterruptAudit.request_id == request_id,
            ComposerInterruptAudit.outcome == "pending",
        )
        .values(outcome="cancelled", resolved_at=now)
    )
    return (result.rowcount or 0) > 0


async def resume_composer_in_background(
    composer_chat_id: str,
    new_run_id: str,
    request_id: str,
    resume_value: dict,
    organization_id: str,
    user_id: str,
    db_session_maker: Any,
    llm_config: Dict[str, Any],
) -> None:
    """Background task entry point invoked by POST /resume endpoint.

    Steps:
      1. Mark the audit row outcome='resumed' (latency_ms recorded).
      2. Hand off to `execute_composer_resume(...)` which re-enters the
         LangGraph thread with `Command(resume=resume_value)` and runs the
         same `_execute_composer_core` loop with the resume-aware branch
         (no fresh human message, Command input, skip pre-loop compaction).

    The Redis pending key was already atomically cleared by the HTTP
    endpoint (Layer 3 of the resume guard) before this task was scheduled.

    `request_id`: validated by the HTTP endpoint against the Redis pending
    key (Layer 1 of the guard). The audit row keyed on request_id is the
    persisted record of "the user answered this question"; updating it
    here closes the resume loop.

    `resume_value`: inner UserInputResponse dict from the HTTP body. This
    is what `interrupt(envelope)` returns inside the tool when the agent
    re-enters.

    `llm_config`: required to rebuild the chat_model on resume. Passed
    through from the HTTP body (see briefing §11.5.4 + ComposerResumeRequest
    docstring on why this lives in the wire schema rather than persisted
    on the chat record).
    """
    # Late import to avoid circular dependency:
    #   composer_resume_service depends on composer_executor_service, which
    #   depends on composer_service / composer_agent (langchain heavy).
    from app.services.composer.composer_executor_service import (
        execute_composer_resume,
    )

    # Mark audit row resumed BEFORE the actual resume runs, so that if the
    # resume crashes mid-flight the audit still records "we attempted
    # resume". The audit row's `outcome='resumed'` is the persisted answer;
    # the executor's run status (Redis) tracks the in-flight state
    # separately.
    async with db_session_maker() as db:
        latency_ms = await mark_audit_resumed(
            db,
            request_id=request_id,
            answered_by_user_id=user_id,
            response_payload=resume_value,
        )
        # Point running_id at the NEW resumed run so GET /status reflects the
        # live run, not the now-finished interrupted run. Without this, a
        # refresh during resume reads the OLD run's 'interrupted' Redis status
        # and wrongly reports awaiting_input (the FE would not reconnect to the
        # live resumed stream). Both manual and OAuth resume funnel through
        # here; the OAuth path (api/credentials.py) already read the OLD
        # running_id before scheduling this task, so updating it now is safe.
        from app.services.composer.composer_service import ComposerService
        await ComposerService.set_running(
            uuid.UUID(composer_chat_id), new_run_id, db
        )
        await db.commit()
        if latency_ms is not None:
            logger.info(
                "Audit row resumed: request_id=%s latency_ms=%d",
                request_id, latency_ms,
            )

    await execute_composer_resume(
        composer_chat_id=composer_chat_id,
        run_id=new_run_id,
        resume_value=resume_value,
        organization_id=organization_id,
        user_id=user_id,
        db_session_maker=db_session_maker,
        llm_config=llm_config,
    )
