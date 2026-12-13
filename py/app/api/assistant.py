"""
Assistant API Endpoints (agentic standard chat).

The "assistant" surface is the agentic standard chat. It shares the composer
infrastructure (agent factory, executor, HITL interrupt/resume, OAuth
auto-resume, SSE streaming, first-class message blocks) but runs the
`assistant` agent profile: NO workflow access at all (no build/edit/run tools),
discovery/credential/HITL tools only, plus — in later PRs — direct integration
execution and knowledge search.

Chats live in composer_chats with kind='assistant'. Every service call here is
kind-scoped so the assistant and the workflow-builder composer can't operate on
each other's chats.

Endpoints intentionally OMITTED vs /composer (workflow-only, meaningless here):
save, revert, focus.

Auth: organization_admin_required — the standard chat is for every org
member, not just admins (matches the legacy /workflows/run surface it replaces).
"""
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Query, Request, Response
from fastapi.responses import StreamingResponse
from typing import Dict, Any, Optional
import logging
import json
import uuid
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from ..core.auth import organization_admin_required, AuthResult
from ..core.database import get_db, async_session_maker
from ..services.redis_event_service import get_redis_service
from ..services.run_authorization import assert_run_in_chat
from ..services.composer.composer_service import ComposerService
from ..services.organization_service import OrganizationService
from ..services.usage_gate import consume_sync_exec
from ..services.composer.composer_executor_service import execute_composer_in_background
from ..services.composer.composer_resume_service import (
    ResumeGuardResult,
    check_resume_authorization,
    mark_audit_cancelled,
    resume_composer_in_background,
)
from ..models.composer_events import ComposerResumeRequest
from ..models.composer_interrupt_audit import ComposerInterruptAudit
# Shared form-credential preflight (validates a freshly-added credential before
# the agent resumes). Lives in the composer router module; reused verbatim.
from .composer import _preflight_credential_or_swap

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/assistant", tags=["Assistant"])

_KIND = "assistant"


# ==================== Assistant Chat Endpoints ====================

@router.post("/chat")
async def create_or_continue_assistant_chat(
    request_data: Dict[str, Any],
    background_tasks: BackgroundTasks,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    """
    Create a new assistant chat or continue an existing one.

    **Create New:** `{"message": "list my github repos", "llm": {...}}`
    **Continue:**   `{"chat_id": "uuid", "message": "...", "llm": {...}}`

    `llm` is optional — falls back to the org's saved default composer LLM.
    Returns chat info with run_id; open the SSE stream at `stream_url`.
    """
    chat_id = request_data.get("chat_id") or request_data.get("composer_chat_id")
    message = request_data.get("message")
    llm_config = request_data.get("llm")

    if not message:
        raise HTTPException(status_code=400, detail="Message is required")

    # v1 contract is text-only (no multimodal/messages[] array). Reject non-string
    # payloads explicitly so title generation + agent input stay well-defined.
    if not isinstance(message, str):
        raise HTTPException(
            status_code=400,
            detail="Message must be a string (the assistant chat is text-only in v1)",
        )

    if not llm_config:
        # Reuse the org's saved default composer LLM selection (same org-level
        # setting; the assistant doesn't yet have a separate default).
        llm_config = await OrganizationService.get_composer_llm_default(user.organization_id)

    if not llm_config:
        raise HTTPException(
            status_code=400,
            detail="LLM configuration is required. Provide 'llm' with integration_name, provider_id, and model_id",
        )

    required_llm_fields = ["integration_name", "provider_id", "model_id"]
    missing = [f for f in required_llm_fields if f not in llm_config]
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Missing required LLM fields: {', '.join(missing)}",
        )

    run_id = str(uuid.uuid4())
    organization_uuid = uuid.UUID(user.organization_id)
    user_uuid = uuid.UUID(user.user_id)

    # Continue existing or create new (kind-scoped both ways).
    if chat_id:
        chat_uuid = uuid.UUID(chat_id)
        chat = await ComposerService.get_composer_chat(
            chat_uuid, organization_uuid, db, kind=_KIND
        )
        if not chat:
            raise HTTPException(status_code=404, detail="Assistant chat not found")
    else:
        chat = await ComposerService.create_composer_session(
            organization_id=organization_uuid,
            creator_id=user_uuid,
            workflow_id=None,  # assistant chats are never workflow-bound
            title=str(message)[:50] if isinstance(message, str) else None,
            db=db,
            kind=_KIND,
        )

    # Concurrency guard: a chat paused on a HITL interrupt must be answered via
    # /resume before a new message. Source of truth = Redis pending sentinel.
    redis_service_check = await get_redis_service()
    pending_check = await redis_service_check.get_composer_pending_request(str(chat.id))
    if pending_check is not None:
        raise HTTPException(
            status_code=409,
            detail="This chat has a pending question; answer it first",
        )

    # And reject a new turn while a run is actively in flight (running_id set but
    # NOT paused on an interrupt) — otherwise two runs would interleave appends
    # into one chat's message stream. Staleness-aware (see has_live_run): a
    # running_id orphaned by a crash/restart self-heals after the run timeout
    # (set_running below overwrites it) instead of locking the chat out, and
    # /cancel clears it immediately. The FOR UPDATE row lock makes this check +
    # the set_running claim atomic, so two near-simultaneous turns on the same
    # chat can't both start (lock held until commit; a concurrent POST then sees
    # the live run → 409).
    chat = (await ComposerService.lock_chat_row(chat.id, db)) or chat
    if ComposerService.has_live_run(chat):
        raise HTTPException(
            status_code=409,
            detail="A run is already in progress on this chat; wait for it to finish or cancel it",
        )

    await consume_sync_exec(
        organization_id=user.organization_id, user_id=user.user_id,
        api_key_id=getattr(user, "api_key_id", None),
    )

    await ComposerService.add_message(
        composer_chat_id=chat.id,
        role="human",
        content=message,
        db=db,
    )
    await ComposerService.set_running(chat.id, run_id, db)
    await db.commit()
    await db.refresh(chat)

    background_tasks.add_task(
        execute_composer_in_background,
        composer_chat_id=str(chat.id),
        workflow_id=None,
        message=message,
        run_id=run_id,
        organization_id=user.organization_id,
        user_id=user.user_id,
        db_session_maker=async_session_maker,
        llm_config=llm_config,
        profile=_KIND,
    )
    # Wallet-overage settlement runs AFTER the executor (which never propagates) and AFTER the
    # response — OFF the first-token path (see composer.py for the rationale). Best-effort.

    return {
        "status": "running",
        "chat_id": str(chat.id),
        "run_id": run_id,
        "thread_id": str(chat.id),
        "stream_url": f"/assistant/chat/{chat.id}/listen/{run_id}",
    }


@router.get("/chat/{chat_id}")
async def get_assistant_chat(
    chat_id: str,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
    messages_limit: Optional[int] = Query(
        None,
        ge=1,
        le=100,
        description="When set, return only the latest N messages + a messages_page cursor "
                    "for lazy upward pagination. Omit for the legacy full transcript (cap 100).",
    ),
):
    """Get an assistant chat with its messages (and any pending HITL question).

    `messages_limit` opts into bounded loading: the latest N messages plus a
    `messages_page` cursor; older history is fetched on demand via
    GET /assistant/chat/{id}/messages?before=<cursor>. Omitting it preserves the
    legacy behavior (all messages, capped at 100) so this is backward-compatible.
    """
    chat_uuid = uuid.UUID(chat_id)
    organization_uuid = uuid.UUID(user.organization_id)

    chat = await ComposerService.get_composer_chat(
        chat_uuid, organization_uuid, db, kind=_KIND
    )
    if not chat:
        raise HTTPException(status_code=404, detail="Assistant chat not found")

    if messages_limit is not None:
        messages, has_more, next_before = await ComposerService.get_chat_messages_page(
            chat_uuid, db, limit=messages_limit
        )
    else:
        messages = await ComposerService.get_chat_messages(chat_uuid, db)
        has_more, next_before = False, None

    # Rehydrate a pending HITL question on refresh (same pattern as composer):
    # only an active/paused run can have one, so an idle chat skips Redis/audit.
    pending_user_input_request: Optional[Dict[str, Any]] = None
    if chat.running_id:
        try:
            redis_service = await get_redis_service()
            pending_sentinel = await redis_service.get_composer_pending_request(
                str(chat_uuid)
            )
            if pending_sentinel is not None:
                audit_row = (await db.execute(
                    select(ComposerInterruptAudit).where(
                        ComposerInterruptAudit.request_id == pending_sentinel["request_id"]
                    )
                )).scalar_one_or_none()
                if audit_row is not None and audit_row.outcome == "pending":
                    pending_user_input_request = audit_row.question_payload
        except Exception as exc:  # pragma: no cover — never block chat detail on hydrate failure
            logger.warning(
                "get_assistant_chat: failed to hydrate pending_user_input_request "
                "for chat=%s — %s",
                chat_uuid, exc,
            )

    return {
        "id": str(chat.id),
        "title": chat.title,
        "running_id": chat.running_id,
        "pending_user_input_request": pending_user_input_request,
        "created_at": chat.created_at.isoformat(),
        "updated_at": chat.updated_at.isoformat(),
        "messages": [
            {
                "id": str(msg.id),
                "role": msg.role,
                "content": msg.content,
                "thinking": msg.thinking,
                "run_id": msg.run_id,
                "running_status": msg.running_status,
                "created_at": msg.created_at.isoformat(),
            }
            for msg in messages
        ],
        "messages_page": {"has_more": has_more, "next_before": next_before},
    }


@router.get("/chat/{chat_id}/messages")
async def list_assistant_chat_messages(
    chat_id: str,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
    before: Optional[str] = Query(
        None, description="Opaque cursor (messages_page.next_before) — returns the page just OLDER than it."
    ),
    limit: int = Query(30, ge=1, le=100),
):
    """Lazy upward pagination for a chat's history. Returns the page of messages
    immediately older than `before` (chronological order) plus the next cursor."""
    chat_uuid = uuid.UUID(chat_id)
    organization_uuid = uuid.UUID(user.organization_id)

    # Ownership/kind check before touching messages (same guard as get_assistant_chat).
    chat = await ComposerService.get_composer_chat(
        chat_uuid, organization_uuid, db, kind=_KIND
    )
    if not chat:
        raise HTTPException(status_code=404, detail="Assistant chat not found")

    try:
        messages, has_more, next_before = await ComposerService.get_chat_messages_page(
            chat_uuid, db, limit=limit, before=before
        )
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid 'before' cursor")

    return {
        "messages": [
            {
                "id": str(msg.id),
                "role": msg.role,
                "content": msg.content,
                "thinking": msg.thinking,
                "run_id": msg.run_id,
                "running_status": msg.running_status,
                "created_at": msg.created_at.isoformat(),
            }
            for msg in messages
        ],
        "messages_page": {"has_more": has_more, "next_before": next_before},
    }


@router.get("/chat/{chat_id}/listen/{run_id}")
async def listen_assistant_events(
    chat_id: str,
    run_id: str,
    user: AuthResult = Depends(organization_admin_required),
):
    """SSE stream of assistant events. Same event protocol as composer.

    Event types: metadata, response_chunk, tool_call, tool_result,
    user_input_request, run_resumed, guidance, done, error, cancelled, heartbeat.
    (No workflow_change/workflow_sync — the assistant has no workflow.)
    """
    # Validate access in a short-lived session so the SSE lifetime doesn't pin a
    # pooled connection (the generator needs no DB session).
    chat_uuid = uuid.UUID(chat_id)
    organization_uuid = uuid.UUID(user.organization_id)

    async with async_session_maker() as db:
        chat = await ComposerService.get_composer_chat(
            chat_uuid, organization_uuid, db, kind=_KIND
        )
    if not chat:
        raise HTTPException(status_code=404, detail="Assistant chat not found")

    redis_service = await get_redis_service()

    # IDOR guard (CWE-639): the chat was validated above to belong to the
    # caller's org; now bind run_id to THIS chat (not just any run). Stronger
    # than the prior status-only check, which fell OPEN whenever no Redis
    # status existed — chat.running_id binds the live/interrupted run race-free
    # (committed before the run's background task), and Redis status.thread_id
    # binds a recently-finished run still in the 1h window.
    await assert_run_in_chat(
        run_id,
        chat_id=chat.id,
        running_id=chat.running_id,
        organization_id=chat.organization_id,
        redis_service=redis_service,
    )

    async def event_generator():
        async for event in redis_service.subscribe_to_events(run_id):
            yield f"data: {json.dumps(event)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/chat/{chat_id}/resume")
async def resume_assistant_chat(
    chat_id: str,
    body: ComposerResumeRequest,
    background_tasks: BackgroundTasks,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    """Resume an assistant chat paused on a HITL interrupt (e.g. a credential
    request). Same 3-layer concurrency guard + CAS as composer; the resumed run
    rebuilds the assistant profile (profile is derived from chat.kind in the
    executor, so the resumed agent never regains workflow tools).
    """
    chat_uuid = uuid.UUID(chat_id)
    organization_uuid = uuid.UUID(user.organization_id)

    chat = await ComposerService.get_composer_chat(
        chat_uuid, organization_uuid, db, kind=_KIND
    )
    if not chat:
        raise HTTPException(status_code=404, detail="Assistant chat not found")

    if not body.llm:
        raise HTTPException(
            status_code=400,
            detail=(
                "Resume body must include `llm` (integration_name, provider_id, "
                "model_id) so the executor can rebuild the chat model on resume."
            ),
        )

    redis_service = await get_redis_service()

    # Layers 1 + 2: read-only authorization.
    guard_result = await check_resume_authorization(
        redis_service=redis_service,
        chat_id=chat_id,
        request_id=body.request_id,
        user_id=user.user_id,
    )
    if guard_result == ResumeGuardResult.REQUEST_NOT_FOUND:
        raise HTTPException(
            status_code=410,
            detail="This question has already been answered or cancelled",
        )
    if guard_result == ResumeGuardResult.FORBIDDEN:
        raise HTTPException(
            status_code=403,
            detail="Only the user who asked this question can answer it",
        )

    # Layer 3: atomic CAS-delete of the pending sentinel.
    won_race = await redis_service.clear_composer_pending_request(
        chat_id, expected_request_id=body.request_id
    )
    if not won_race:
        raise HTTPException(
            status_code=410,
            detail="This question has already been answered or cancelled",
        )

    # Form-credential preflight: validate a freshly-added credential before the
    # agent commits to it (OAuth path runs the same check in api/credentials.py).
    resume_value = body.response.model_dump()
    if resume_value.get("kind") == "credential_added":
        resume_value = await _preflight_credential_or_swap(
            resume_value=resume_value,
            db=db,
            organization_id=user.organization_id,
            composer_chat_id=chat_id,
        )

    new_run_id = str(uuid.uuid4())
    background_tasks.add_task(
        resume_composer_in_background,
        composer_chat_id=chat_id,
        new_run_id=new_run_id,
        request_id=body.request_id,
        resume_value=resume_value,
        organization_id=user.organization_id,
        user_id=user.user_id,
        db_session_maker=async_session_maker,
        llm_config=body.llm,
    )

    return {
        "status": "resuming",
        "chat_id": chat_id,
        "run_id": new_run_id,
        "thread_id": chat_id,
        "stream_url": f"/assistant/chat/{chat_id}/listen/{new_run_id}",
    }


@router.get("/chats")
async def list_assistant_chats(
    request: Request,
    response: Response,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
    limit: int = Query(20, ge=1, le=100),
    cursor: Optional[str] = Query(
        None, description="ISO timestamp from the previous page's last item"
    ),
):
    """User-scoped assistant chat list (kind='assistant'). Cursor pagination on updated_at.

    Sends a weak ETag (count + max updated_at over the user's chats). A client that
    echoes it via If-None-Match gets 304 when nothing changed, so a focus/reconnect
    revalidation costs one cheap aggregate instead of the full page.
    """
    organization_uuid = uuid.UUID(user.organization_id)
    creator_uuid = uuid.UUID(user.user_id)

    before_updated_at: Optional[datetime] = None
    if cursor:
        try:
            before_updated_at = datetime.fromisoformat(cursor)
        except ValueError:
            raise HTTPException(status_code=400, detail="cursor must be an ISO timestamp")

    # Conditional revalidation — only the first page carries a meaningful list-wide
    # validator (subsequent cursor pages are immutable slices, so skip it there).
    etag: Optional[str] = None
    if cursor is None:
        version = await ComposerService.get_user_chats_version(
            organization_uuid, creator_uuid, db, kind=_KIND
        )
        etag = f'W/"{version}"'
        if request.headers.get("if-none-match") == etag:
            return Response(
                status_code=304,
                headers={"ETag": etag, "Cache-Control": "private, no-cache"},
            )

    chats = await ComposerService.list_user_chats(
        organization_id=organization_uuid,
        creator_id=creator_uuid,
        db=db,
        limit=limit,
        before_updated_at=before_updated_at,
        kind=_KIND,
    )

    next_cursor = (
        chats[-1].updated_at.isoformat()
        if len(chats) == limit and chats
        else None
    )

    if etag is not None:
        response.headers["ETag"] = etag
        response.headers["Cache-Control"] = "private, no-cache"

    return {
        "items": [
            {
                "id": str(chat.id),
                "title": chat.title,
                "created_at": chat.created_at.isoformat(),
                "updated_at": chat.updated_at.isoformat(),
                "is_running": chat.running_id is not None,
            }
            for chat in chats
        ],
        "next_cursor": next_cursor,
    }


@router.delete("/chat/{chat_id}")
async def delete_assistant_chat(
    chat_id: str,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
    permanent: bool = Query(False, description="Permanently delete instead of soft delete"),
):
    """Delete an assistant chat (kind-scoped)."""
    chat_uuid = uuid.UUID(chat_id)
    organization_uuid = uuid.UUID(user.organization_id)

    deleted = await ComposerService.delete_composer_chat(
        chat_uuid, organization_uuid, db, hard_delete=permanent, kind=_KIND
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="Assistant chat not found")

    await db.commit()
    return {"status": "deleted", "chat_id": chat_id, "permanent": permanent}


@router.get("/chat/{chat_id}/status")
async def get_assistant_status(
    chat_id: str,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    """Current status of an assistant chat (running / awaiting_input / idle)."""
    chat_uuid = uuid.UUID(chat_id)
    organization_uuid = uuid.UUID(user.organization_id)

    chat = await ComposerService.get_composer_chat(
        chat_uuid, organization_uuid, db, kind=_KIND
    )
    if not chat:
        raise HTTPException(status_code=404, detail="Assistant chat not found")

    status_data = None
    awaiting_input = False
    pending_request_id = None
    if chat.running_id:
        redis_service = await get_redis_service()
        status_data = await redis_service.get_status(chat.running_id)
        if status_data and status_data.get("status") == "interrupted":
            awaiting_input = True
            pending = await redis_service.get_composer_pending_request(str(chat.id))
            if pending is not None:
                pending_request_id = pending.get("request_id")

    is_running = chat.running_id is not None and not awaiting_input

    return {
        "chat_id": str(chat.id),
        "is_running": is_running,
        "awaiting_input": awaiting_input,
        "pending_request_id": pending_request_id,
        "running_id": chat.running_id,
        "run_status": status_data,
    }


@router.post("/chat/{chat_id}/cancel")
async def cancel_assistant_execution(
    chat_id: str,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    """Cancel a running assistant execution (and clear any pending HITL question)."""
    chat_uuid = uuid.UUID(chat_id)
    organization_uuid = uuid.UUID(user.organization_id)

    chat = await ComposerService.get_composer_chat(
        chat_uuid, organization_uuid, db, kind=_KIND
    )
    if not chat:
        raise HTTPException(status_code=404, detail="Assistant chat not found")
    if not chat.running_id:
        raise HTTPException(status_code=400, detail="No active execution to cancel")

    run_id = chat.running_id
    redis_service = await get_redis_service()
    await redis_service.set_cancel_flag(run_id, "User requested cancellation")
    await redis_service.publish_event(run_id, {
        "type": "cancelled",
        "reason": "User requested cancellation",
    })
    await redis_service.set_status(
        run_id=run_id,
        status="cancelled",
        thread_id=str(chat.id),
        organization_id=user.organization_id,
    )

    # If paused on a HITL interrupt, clear the sentinel + flip the audit row so
    # GET /chat doesn't re-present the question forever.
    pending = await redis_service.get_composer_pending_request(str(chat.id))
    if pending is not None:
        pending_request_id = pending.get("request_id")
        if pending_request_id:
            await redis_service.clear_composer_pending_request(
                str(chat.id), expected_request_id=pending_request_id
            )
            await mark_audit_cancelled(db, pending_request_id)

    # Compare-and-clear: only if this run still owns the chat, so cancelling
    # run A can't wipe a run B already started on it.
    await ComposerService.clear_running(chat.id, db, expected_run_id=run_id)
    await db.commit()

    return {"status": "cancelled", "chat_id": str(chat.id), "run_id": run_id}
