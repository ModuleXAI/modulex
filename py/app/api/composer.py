"""
Composer API Endpoints

AI-powered workflow builder assistant using LangChain DeepAgents.
Provides a conversational interface for creating and modifying workflows.
"""
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks, Query, Request, Response
from fastapi.responses import StreamingResponse
from typing import Dict, Any, Optional, List
import logging
import json
import uuid
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_

from ..core.auth import organization_admin_required, AuthResult
from ..core.database import get_db, async_session_maker
from ..models.workflow import Workflow
from ..models.composer_chat import ComposerChat
from ..models.composer_chat_message import ComposerChatMessage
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

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/composer", tags=["Composer"])


# ==================== Composer Chat Endpoints ====================

@router.post("/chat")
async def create_or_continue_composer_chat(
    request_data: Dict[str, Any],
    background_tasks: BackgroundTasks,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """
    Create new composer chat or continue existing one.

    **Create New Session:**
    ```json
    {
        "workflow_id": "uuid",
        "message": "Help me add a new LLM node"
    }
    ```

    **Continue Existing:**
    ```json
    {
        "composer_chat_id": "uuid",
        "message": "Now connect it to the output"
    }
    ```

    Returns:
        Composer chat info with run_id for SSE streaming
    """
    workflow_id = request_data.get("workflow_id")
    composer_chat_id = request_data.get("composer_chat_id")
    message = request_data.get("message")
    llm_config = request_data.get("llm")

    if not message:
        raise HTTPException(status_code=400, detail="Message is required")

    if not llm_config:
        # Fall back to the org's saved default composer LLM (set via
        # PUT /organizations/settings/composer-llm). Lets the FE omit `llm`
        # and reuse the remembered selection instead of a client-side cookie.
        llm_config = await OrganizationService.get_composer_llm_default(user.organization_id)

    if not llm_config:
        raise HTTPException(
            status_code=400,
            detail="LLM configuration is required. Provide 'llm' with integration_name, provider_id, and model_id"
        )

    required_llm_fields = ["integration_name", "provider_id", "model_id"]
    missing = [f for f in required_llm_fields if f not in llm_config]
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Missing required LLM fields: {', '.join(missing)}"
        )

    run_id = str(uuid.uuid4())
    organization_uuid = uuid.UUID(user.organization_id)
    user_uuid = uuid.UUID(user.user_id)

    composer_chat = None

    # Continue existing session
    if composer_chat_id:
        chat_uuid = uuid.UUID(composer_chat_id)

        composer_chat = await ComposerService.get_composer_chat(
            chat_uuid, organization_uuid, db, kind="composer"
        )

        if not composer_chat:
            raise HTTPException(status_code=404, detail="Composer chat not found")

        # Track B: chat may be unfocused (workflow_id NULL). If focused,
        # refresh the per-(chat, workflow) snapshot before this turn so
        # the agent reads the latest schema. Unfocused chats just pass
        # workflow_id=None to the executor.
        if composer_chat.workflow_id:
            workflow_id = str(composer_chat.workflow_id)
            workflow_stmt = select(Workflow).where(
                Workflow.id == composer_chat.workflow_id
            )
            workflow_result = await db.execute(workflow_stmt)
            workflow = workflow_result.scalar_one_or_none()
            if workflow:
                await ComposerService.touch_workflow(
                    chat_id=composer_chat.id,
                    workflow_id=composer_chat.workflow_id,
                    snapshot=workflow.workflow_schema,
                    db=db,
                )
        else:
            workflow_id = None

    # Create new session
    else:
        workflow_uuid: Optional[uuid.UUID] = None
        if workflow_id:
            workflow_uuid = uuid.UUID(workflow_id)

            stmt = select(Workflow).where(
                and_(
                    Workflow.id == workflow_uuid,
                    Workflow.organization_id == organization_uuid,
                )
            )
            result = await db.execute(stmt)
            workflow = result.scalar_one_or_none()

            if not workflow:
                raise HTTPException(status_code=404, detail="Workflow not found")
        # Track B: workflow_id may be None — composer session starts unfocused.
        composer_chat = await ComposerService.create_composer_session(
            organization_id=organization_uuid,
            creator_id=user_uuid,
            workflow_id=workflow_uuid,
            db=db,
            kind="composer",
        )

    # Phase 0: concurrency guard — if this chat has a pending interrupt,
    # reject new messages with 409. The frontend must answer the open
    # question via POST /chat/{id}/resume before /message can resume.
    # Source of truth: Redis pending key (briefing §11.5.17).
    redis_service_check = await get_redis_service()
    pending_check = await redis_service_check.get_composer_pending_request(
        str(composer_chat.id)
    )
    if pending_check is not None:
        raise HTTPException(
            status_code=409,
            detail="This chat has a pending question; answer it first",
        )

    # Concurrency guard: one in-flight turn per chat. The agent keys its LangGraph
    # checkpointer on thread_id = chat.id and every turn appends to ONE message
    # stream, so two concurrent runs on the SAME chat would corrupt each other's
    # state. (Per-chat only — different chats / users / org members run freely.)
    # Staleness-aware ON PURPOSE (see has_live_run): a running_id orphaned by a
    # crash/restart self-heals after the run timeout (set_running below overwrites
    # it) instead of locking the user out — and /cancel clears it immediately.
    # The FOR UPDATE row lock makes this check + the set_running claim atomic, so
    # two near-simultaneous turns on the same chat can't both start: the lock is
    # held until this request commits, so a concurrent POST blocks then sees the
    # live run → 409.
    composer_chat = (
        await ComposerService.lock_chat_row(composer_chat.id, db)
    ) or composer_chat
    if ComposerService.has_live_run(composer_chat):
        raise HTTPException(
            status_code=409,
            detail="A run is already in progress on this chat; wait for it to finish or cancel it",
        )

    await consume_sync_exec(
        organization_id=user.organization_id, user_id=user.user_id,
        api_key_id=getattr(user, "api_key_id", None),
    )

    await ComposerService.add_message(
        composer_chat_id=composer_chat.id,
        role="human",
        content=message,
        db=db
    )

    # Note: AI message is created in executor when execution starts
    # This ensures human and AI messages have different timestamps

    # Update running state
    await ComposerService.set_running(composer_chat.id, run_id, db)

    await db.commit()
    await db.refresh(composer_chat)

    background_tasks.add_task(
        execute_composer_in_background,
        composer_chat_id=str(composer_chat.id),
        workflow_id=workflow_id,
        message=message,
        run_id=run_id,
        organization_id=user.organization_id,
        user_id=user.user_id,
        db_session_maker=async_session_maker,
        llm_config=llm_config
    )
    # Wallet-overage settlement runs AFTER the executor (which never propagates) and AFTER the
    # response — OFF the first-token path. A wallet-funded run now starts streaming as fast as a
    # plan-funded one; the debit still lands shortly after via this background task (and LLM/tool
    # usage is also reconciled during execution by record_credit_usage). Best-effort + convergent.

    return {
        "status": "running",
        "composer_chat_id": str(composer_chat.id),
        "workflow_id": workflow_id,  # focused workflow (may be null)
        "run_id": run_id,
        "thread_id": str(composer_chat.id),
        "stream_url": f"/composer/chat/{composer_chat.id}/listen/{run_id}"
    }


@router.get("/chat/{composer_chat_id}")
async def get_composer_chat(
    composer_chat_id: str,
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
    """Get composer chat with its messages.

    `messages_limit` opts into bounded loading (latest N + a `messages_page`
    cursor); older history loads on demand via
    GET /composer/chat/{id}/messages?before=<cursor>. Omitting it preserves the
    legacy full-transcript behavior (backward-compatible)."""
    chat_uuid = uuid.UUID(composer_chat_id)
    organization_uuid = uuid.UUID(user.organization_id)

    composer_chat = await ComposerService.get_composer_chat(
        chat_uuid, organization_uuid, db, kind="composer"
    )

    if not composer_chat:
        raise HTTPException(status_code=404, detail="Composer chat not found")

    # Load messages (latest page when paginated, else legacy full transcript)
    if messages_limit is not None:
        messages, has_more, next_before = await ComposerService.get_chat_messages_page(
            chat_uuid, db, limit=messages_limit
        )
    else:
        messages = await ComposerService.get_chat_messages(chat_uuid, db)
        has_more, next_before = False, None

    # Phase 0 HITL: rehydrate pending user_input_request on chat detail so a
    # page refresh while a question is open re-renders the widget instead of
    # silently dropping it. Source of truth: Redis pending sentinel (7-day
    # TTL) + Postgres audit row's question_payload (the full UserInputRequest
    # discriminated-union payload). The Redis sentinel alone only carries
    # {request_id, triggered_by_user_id, kind, created_at} — not the question
    # body — so we join against the audit row.
    pending_user_input_request: Optional[Dict[str, Any]] = None
    # Only an active/paused run can have a pending HITL question, and a run
    # paused on an interrupt keeps running_id set (see get_composer_status —
    # the OAuth auto-resume path relies on it). So an idle chat — the common
    # builder-open case — skips the Redis sentinel + audit query entirely and
    # makes zero Redis/audit round-trips on open.
    if composer_chat.running_id:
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
                    # question_payload is already the inner UserInputRequest dict
                    # (kind + fields). FE expects the SSE-envelope-stripped
                    # version, matching what comes through the
                    # `user_input_request` SSE event's `data` field.
                    pending_user_input_request = audit_row.question_payload
        except Exception as exc:  # pragma: no cover — never block chat detail on hydrate failure
            logger.warning(
                "get_composer_chat: failed to hydrate pending_user_input_request "
                "for chat=%s — %s",
                chat_uuid, exc,
            )

    touched_workflow_ids = await ComposerService.list_chat_touched_workflows(
        composer_chat.id, db
    )

    return {
        "id": str(composer_chat.id),
        "workflow_id": (
            str(composer_chat.workflow_id)
            if composer_chat.workflow_id else None
        ),
        "touched_workflow_ids": [str(wid) for wid in touched_workflow_ids],
        "title": composer_chat.title,
        "running_id": composer_chat.running_id,
        "has_pending_changes": composer_chat.has_pending_changes,
        "pending_user_input_request": pending_user_input_request,
        "created_at": composer_chat.created_at.isoformat(),
        "updated_at": composer_chat.updated_at.isoformat(),
        "messages": [
            {
                "id": str(msg.id),
                "role": msg.role,
                "content": msg.content,
                "thinking": msg.thinking,
                "workflow_changes": msg.workflow_changes,
                "run_id": msg.run_id,
                "running_status": msg.running_status,
                "created_at": msg.created_at.isoformat()
            }
            for msg in messages
        ],
        "messages_page": {"has_more": has_more, "next_before": next_before},
    }


@router.get("/chat/{composer_chat_id}/messages")
async def list_composer_chat_messages(
    composer_chat_id: str,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
    before: Optional[str] = Query(
        None, description="Opaque cursor (messages_page.next_before) — returns the page just OLDER than it."
    ),
    limit: int = Query(30, ge=1, le=100),
):
    """Lazy upward pagination for a composer chat's history. Returns the page of
    messages immediately older than `before` (chronological) plus the next cursor."""
    chat_uuid = uuid.UUID(composer_chat_id)
    organization_uuid = uuid.UUID(user.organization_id)

    composer_chat = await ComposerService.get_composer_chat(
        chat_uuid, organization_uuid, db, kind="composer"
    )
    if not composer_chat:
        raise HTTPException(status_code=404, detail="Composer chat not found")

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
                "workflow_changes": msg.workflow_changes,
                "run_id": msg.run_id,
                "running_status": msg.running_status,
                "created_at": msg.created_at.isoformat(),
            }
            for msg in messages
        ],
        "messages_page": {"has_more": has_more, "next_before": next_before},
    }


@router.get("/chat/{composer_chat_id}/listen/{run_id}")
async def listen_composer_events(
    composer_chat_id: str,
    run_id: str,
    user: AuthResult = Depends(organization_admin_required),
):
    """
    SSE stream for real-time composer events.

    Event Types:
    - metadata: Run metadata
    - tool_call: Tool being called
    - tool_result: Tool execution result
    - workflow_change: Change made to workflow
    - response_chunk: AI response text (streamed)
    - subagent_start: Subagent delegation
    - interrupt: Human approval needed
    - done: Execution complete
    - error: Error occurred
    """
    # Validate access in a SHORT-LIVED session. A Depends(get_db) session would
    # stay checked out for the ENTIRE SSE lifetime — FastAPI tears down
    # yield-dependencies only after the StreamingResponse completes — pinning one
    # pooled connection per open stream and exhausting the pool at scale. The
    # generator below needs no DB session, so scope validation to its own.
    chat_uuid = uuid.UUID(composer_chat_id)
    organization_uuid = uuid.UUID(user.organization_id)

    async with async_session_maker() as db:
        composer_chat = await ComposerService.get_composer_chat(
            chat_uuid, organization_uuid, db, kind="composer"
        )

    if not composer_chat:
        raise HTTPException(status_code=404, detail="Composer chat not found")

    redis_service = await get_redis_service()

    # IDOR guard (CWE-639): the chat was validated above to belong to the
    # caller's org; now bind run_id to THIS chat (not just any run) before
    # streaming — gates both the history replay and the live subscription.
    await assert_run_in_chat(
        run_id,
        chat_id=composer_chat.id,
        running_id=composer_chat.running_id,
        organization_id=composer_chat.organization_id,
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
            "X-Accel-Buffering": "no"
        }
    )


async def _preflight_credential_or_swap(
    *,
    resume_value: Dict[str, Any],
    db: AsyncSession,
    organization_id: str,
    composer_chat_id: str,
) -> Dict[str, Any]:
    """If the FE-supplied resume payload is `CredentialAddedResponse`,
    validate the credential via `CredentialService.test_credential`
    BEFORE the agent re-enters. If the test rejects (or raises), swap
    the payload to `CredentialFailedResponse(error_code=
    "invalid_credentials")` so the agent receives a structured
    failure signal instead of committing to a broken credential.

    Symmetric with the OAuth callback's preflight in
    `api/credentials.py:oauth2_callback` success branch — both
    auth_type families now get the same is_valid check before the
    composer resumes.

    Integrations without a configured test_endpoint return
    `is_valid=True` with `test_method="basic"` (see
    credential_service.test_credential), so this guard is a no-op for
    them and doesn't lose functionality.

    Returns the (possibly swapped) resume payload as a dict.
    """
    cred_id = resume_value.get("credential_id")
    if not cred_id:
        # Malformed payload — let the existing executor-side
        # validation handle it; we only run when there's a real id
        # to test.
        return resume_value

    try:
        from app.services.credential_service import CredentialService
        cred_service = CredentialService(db)
        test_result = await cred_service.test_credential(
            credential_id=uuid.UUID(str(cred_id)),
            organization_id=organization_id,
        )
    except Exception as test_exc:
        logger.warning(
            "[composer /resume] test_credential raised for "
            "chat=%s credential_id=%s: %s",
            composer_chat_id, cred_id, test_exc,
        )
        return {
            "kind": "credential_failed",
            "integration_name": resume_value.get(
                "integration_name", "unknown"
            ),
            "auth_type": resume_value.get("auth_type", "unknown"),
            "error_code": "invalid_credentials",
            "error_message": f"Credential test failed: {test_exc}",
            "retryable": True,
            "provider_details": None,
        }

    if test_result.get("is_valid", True):
        return resume_value

    logger.warning(
        "[composer /resume] test_credential rejected form-based "
        "credential: chat=%s credential_id=%s message=%s",
        composer_chat_id, cred_id, test_result.get("message"),
    )
    return {
        "kind": "credential_failed",
        "integration_name": resume_value.get(
            "integration_name", "unknown"
        ),
        "auth_type": resume_value.get("auth_type", "unknown"),
        "error_code": "invalid_credentials",
        "error_message": (
            test_result.get("message")
            or "Credential validation failed"
        ),
        "retryable": True,
        "provider_details": None,
    }


@router.post("/chat/{composer_chat_id}/resume")
async def resume_composer_chat(
    composer_chat_id: str,
    body: ComposerResumeRequest,
    background_tasks: BackgroundTasks,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    """Resume a composer chat that is currently paused on an interrupt.

    Phase 0 HITL resume entry point. Validates the 3-layer concurrency
    guard described in master plan §6.4 + briefing §11.5.17, then spawns
    a background task that re-enters the LangGraph thread with
    `Command(resume=<response>)`. The agent's `interrupt()` call inside
    the tool returns the response value and execution continues from there
    (langgraph-human-in-the-loop skill).

    3-layer guard:
      1. `request_id` must match the Redis pending key (else 410).
      2. Caller `user_id` must equal `triggered_by_user_id` from pending
         (else 403). The user who triggered the interrupt is the only one
         who can answer it — locked decision §11.
      3. Atomic CAS-delete of the pending key (else 410 — already
         consumed by another in-flight resume). This is the race-safe
         winner-takes-all primitive.

    The `llm` field on the body is forwarded to `resume_composer_in_background`
    so the executor can rebuild the chat_model on resume (LangGraph
    checkpoints persist graph state, not the in-process model instance —
    langgraph-persistence skill).
    """
    chat_uuid = uuid.UUID(composer_chat_id)
    organization_uuid = uuid.UUID(user.organization_id)

    composer_chat = await ComposerService.get_composer_chat(
        chat_uuid, organization_uuid, db, kind="composer"
    )
    if not composer_chat:
        raise HTTPException(status_code=404, detail="Composer chat not found")

    if not body.llm:
        # Resume requires llm config to rebuild the chat_model. Frontend
        # already holds it from the original /chat call; the validation is
        # here to prevent a silent failure later in the executor.
        raise HTTPException(
            status_code=400,
            detail=(
                "Resume body must include `llm` (integration_name, "
                "provider_id, model_id) so the executor can rebuild the "
                "chat model on resume."
            ),
        )

    redis_service = await get_redis_service()

    # Layers 1 + 2: read-only authorization check.
    guard_result = await check_resume_authorization(
        redis_service=redis_service,
        chat_id=composer_chat_id,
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

    # Layer 3: atomic CAS-delete via WATCH/MULTI/EXEC.
    # Race winner takes the lock; loser sees no pending key and returns 410.
    won_race = await redis_service.clear_composer_pending_request(
        composer_chat_id,
        expected_request_id=body.request_id,
    )
    if not won_race:
        raise HTTPException(
            status_code=410,
            detail="This question has already been answered or cancelled",
        )

    # All guards passed — but before scheduling, run a credential
    # preflight when the response is a CredentialAddedResponse.
    #
    # Why: form-based credential flows (api_key, bearer_token, etc.)
    # have the FE persist the credential first and then fire /resume
    # with a CredentialAddedResponse. The FE doesn't probe the
    # integration with the new credential — so a wrong/mistyped key
    # would land here as "added" and the agent would build a workflow
    # on top of a broken credential. The OAuth callback path already
    # runs the same `test_credential` preflight
    # (api/credentials.py:_try_composer_auto_resume success branch);
    # this guard gives the form-based path the same is_valid check.
    # Test endpoint absence on the integration is treated as "ok"
    # (test_credential returns is_valid=True with test_method="basic"),
    # so no integration loses functionality.
    resume_value = body.response.model_dump()
    if resume_value.get("kind") == "credential_added":
        resume_value = await _preflight_credential_or_swap(
            resume_value=resume_value,
            db=db,
            organization_id=user.organization_id,
            composer_chat_id=composer_chat_id,
        )

    # All guards passed — spawn the background resume task. The frontend
    # listens on the new run_id's SSE channel
    # (workflow:run:{new_run_id}:events).
    new_run_id = str(uuid.uuid4())
    background_tasks.add_task(
        resume_composer_in_background,
        composer_chat_id=composer_chat_id,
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
        "composer_chat_id": composer_chat_id,
        "run_id": new_run_id,
        "thread_id": composer_chat_id,
        "stream_url": f"/composer/chat/{composer_chat_id}/listen/{new_run_id}",
    }


@router.post("/chat/{composer_chat_id}/save")
async def save_composer_changes(
    composer_chat_id: str,
    request_data: Optional[Dict[str, Any]] = None,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """
    Save workflow changes made in composer session.

    Track B: `workflow_id` MAY be provided in the request body to
    target a specific touched workflow. If omitted, the chat's
    focused workflow is used. Returns 400 when neither is set.

    Returns workflow data for real-time canvas sync.
    """
    chat_uuid = uuid.UUID(composer_chat_id)
    organization_uuid = uuid.UUID(user.organization_id)

    body_workflow_id = (request_data or {}).get("workflow_id")
    if body_workflow_id:
        target_workflow_uuid = uuid.UUID(body_workflow_id)
    else:
        chat_obj = await ComposerService.get_composer_chat(
            chat_uuid, organization_uuid, db, kind="composer"
        )
        if not chat_obj or not chat_obj.workflow_id:
            raise HTTPException(
                status_code=400,
                detail="workflow_id required (chat has no focused workflow)",
            )
        target_workflow_uuid = chat_obj.workflow_id

    try:
        result = await ComposerService.save_workflow_changes(
            chat_uuid, organization_uuid, target_workflow_uuid, db
        )
        await db.commit()

        # Fetch updated workflow for sync
        workflow_stmt = select(Workflow).where(Workflow.id == uuid.UUID(result["workflow_id"]))
        workflow_result = await db.execute(workflow_stmt)
        workflow = workflow_result.scalar_one_or_none()

        workflow_sync_data = None
        if workflow and workflow.workflow_schema:
            schema = workflow.workflow_schema
            workflow_sync_data = {
                "workflow_id": result["workflow_id"],
                "edit_version": workflow.edit_version,
                "workflow": {
                    "nodes": schema.get("nodes", []),
                    "edges": schema.get("edges", []),
                    "metadata": schema.get("metadata", {}),
                    "state_schema": schema.get("state_schema", {}),
                },
                # Include the workflows.input column so the frontend
                # save handler can repopulate the Start Node form
                # without falling back to empty / refreshing the page.
                # Mirrors the SSE workflow_sync payload shape.
                "input": workflow.input or {},
            }

        return {
            "status": "saved",
            "workflow_id": result["workflow_id"],
            "workflow_name": result["workflow_name"],
            "message": "Workflow changes saved successfully",
            "workflow_sync": workflow_sync_data,
        }
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/chat/{composer_chat_id}/revert")
async def revert_composer_changes(
    composer_chat_id: str,
    request_data: Optional[Dict[str, Any]] = None,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """
    Revert workflow to its stored snapshot.

    Track B: `workflow_id` MAY be provided in the request body to
    target a specific touched workflow. If omitted, the chat's
    focused workflow is used. Returns 400 when neither is set.
    """
    chat_uuid = uuid.UUID(composer_chat_id)
    organization_uuid = uuid.UUID(user.organization_id)

    body_workflow_id = (request_data or {}).get("workflow_id")
    if body_workflow_id:
        target_workflow_uuid = uuid.UUID(body_workflow_id)
    else:
        chat_obj = await ComposerService.get_composer_chat(
            chat_uuid, organization_uuid, db, kind="composer"
        )
        if not chat_obj or not chat_obj.workflow_id:
            raise HTTPException(
                status_code=400,
                detail="workflow_id required (chat has no focused workflow)",
            )
        target_workflow_uuid = chat_obj.workflow_id

    try:
        result = await ComposerService.revert_workflow_changes(
            chat_uuid, organization_uuid, target_workflow_uuid, db
        )
        await db.commit()

        # Fetch reverted workflow for sync
        workflow_stmt = select(Workflow).where(
            Workflow.id == uuid.UUID(result["workflow_id"])
        )
        workflow_result = await db.execute(workflow_stmt)
        workflow = workflow_result.scalar_one_or_none()

        workflow_sync_data = None
        if workflow and workflow.workflow_schema:
            schema = workflow.workflow_schema
            workflow_sync_data = {
                "workflow_id": result["workflow_id"],
                "edit_version": workflow.edit_version,
                "workflow": {
                    "nodes": schema.get("nodes", []),
                    "edges": schema.get("edges", []),
                    "metadata": schema.get("metadata", {}),
                    "state_schema": schema.get(
                        "state_schema", {}
                    ),
                },
                # Include the workflows.input column so the frontend
                # revert handler restores the Start Node form to its
                # snapshot-time values without refreshing.
                "input": workflow.input or {},
            }

        return {
            "status": "reverted",
            "workflow_id": result["workflow_id"],
            "workflow_name": result["workflow_name"],
            "message": "Workflow reverted to previous state",
            "workflow_sync": workflow_sync_data,
        }
    except ValueError as e:
        raise HTTPException(status_code=400 if "snapshot" in str(e) else 404, detail=str(e))


# NOTE: the deprecated workflow-scoped GET /chat/workflow/{id}/history endpoint
# was removed in B6 (Track B cleanup) — composer chats are user-scoped now; use
# GET /composer/chats. FE confirmed zero callers (brief 2026-05-30).


# ==================== Track B: Independence endpoints ====================


@router.patch("/chat/{composer_chat_id}/focus")
async def set_composer_chat_focus(
    composer_chat_id: str,
    request_data: Dict[str, Any],
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    """
    Set or clear the focused workflow on a composer chat.

    Body: `{"workflow_id": "UUID" | null}` — pass null to unfocus.

    Track B: this is the ONLY way to change focus. User messages may
    reference other workflows (Track C), but those references do not
    change focus.
    """
    chat_uuid = uuid.UUID(composer_chat_id)
    organization_uuid = uuid.UUID(user.organization_id)

    if "workflow_id" not in request_data:
        raise HTTPException(
            status_code=400,
            detail="workflow_id is required (use null to unfocus)",
        )

    raw_workflow_id = request_data["workflow_id"]
    target_workflow_uuid: Optional[uuid.UUID] = None
    if raw_workflow_id is not None:
        try:
            target_workflow_uuid = uuid.UUID(raw_workflow_id)
        except (ValueError, AttributeError, TypeError):
            raise HTTPException(
                status_code=400,
                detail="workflow_id must be a UUID or null",
            )

    try:
        chat = await ComposerService.set_chat_focus(
            composer_chat_id=chat_uuid,
            organization_id=organization_uuid,
            workflow_id=target_workflow_uuid,
            db=db,
        )
        await db.commit()
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    return {
        "composer_chat_id": str(chat.id),
        "workflow_id": str(chat.workflow_id) if chat.workflow_id else None,
        "updated_at": chat.updated_at.isoformat(),
    }


@router.get("/chats")
async def list_composer_chats(
    request: Request,
    response: Response,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
    limit: int = Query(20, ge=1, le=100),
    cursor: Optional[str] = Query(
        None,
        description="ISO timestamp from the previous page's last item",
    ),
):
    """
    User-scoped composer chat list (Track B).

    Returns every composer chat the requester created in this
    organization, regardless of focus state. Cursor pagination via
    `updated_at` timestamps. Carries a weak ETag (count + max updated_at) so a
    client echoing If-None-Match gets 304 when nothing changed.
    """
    organization_uuid = uuid.UUID(user.organization_id)
    creator_uuid = uuid.UUID(user.user_id)

    before_updated_at: Optional[datetime] = None
    if cursor:
        try:
            before_updated_at = datetime.fromisoformat(cursor)
        except ValueError:
            raise HTTPException(
                status_code=400, detail="cursor must be an ISO timestamp"
            )

    # Conditional revalidation on the first page only (cursor pages are immutable slices).
    etag: Optional[str] = None
    if cursor is None:
        version = await ComposerService.get_user_chats_version(
            organization_uuid, creator_uuid, db, kind="composer"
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
        kind="composer",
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
                "workflow_id": (
                    str(chat.workflow_id) if chat.workflow_id else None
                ),
                "title": chat.title,
                "created_at": chat.created_at.isoformat(),
                "updated_at": chat.updated_at.isoformat(),
                "is_running": chat.running_id is not None,
            }
            for chat in chats
        ],
        "next_cursor": next_cursor,
    }


@router.delete("/chat/{composer_chat_id}")
async def delete_composer_chat(
    composer_chat_id: str,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
    permanent: bool = Query(False, description="Permanently delete instead of soft delete")
):
    """Delete a composer chat."""
    chat_uuid = uuid.UUID(composer_chat_id)
    organization_uuid = uuid.UUID(user.organization_id)

    deleted = await ComposerService.delete_composer_chat(
        chat_uuid, organization_uuid, db, kind="composer", hard_delete=permanent
    )

    if not deleted:
        raise HTTPException(status_code=404, detail="Composer chat not found")

    await db.commit()

    return {
        "status": "deleted",
        "composer_chat_id": composer_chat_id,
        "permanent": permanent
    }


@router.get("/chat/{composer_chat_id}/status")
async def get_composer_status(
    composer_chat_id: str,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """Get current status of a composer chat."""
    chat_uuid = uuid.UUID(composer_chat_id)
    organization_uuid = uuid.UUID(user.organization_id)

    composer_chat = await ComposerService.get_composer_chat(
        chat_uuid, organization_uuid, db, kind="composer"
    )

    if not composer_chat:
        raise HTTPException(status_code=404, detail="Composer chat not found")

    # Get Redis status if there is a (possibly paused) run.
    status_data = None
    awaiting_input = False
    pending_request_id = None
    if composer_chat.running_id:
        redis_service = await get_redis_service()
        status_data = await redis_service.get_status(composer_chat.running_id)
        if status_data and status_data.get("status") == "interrupted":
            # A run paused on a HITL interrupt keeps `running_id` set (the
            # OAuth auto-resume path in api/credentials.py reads it), but it
            # is NOT actively streaming. Report awaiting_input so the FE does
            # not reconnect an SSE to the paused run's channel — which would
            # replay the run's full history and hang with no live producer.
            awaiting_input = True
            pending = await redis_service.get_composer_pending_request(
                str(composer_chat.id)
            )
            if pending is not None:
                pending_request_id = pending.get("request_id")

    # running_id set + Redis status not 'interrupted' (running, or not written
    # yet because the run just started) => actively running.
    is_running = composer_chat.running_id is not None and not awaiting_input

    return {
        "composer_chat_id": str(composer_chat.id),
        # Track B: workflow_id is nullable (unfocused chat) — don't stringify None.
        "workflow_id": (
            str(composer_chat.workflow_id) if composer_chat.workflow_id else None
        ),
        "is_running": is_running,
        "awaiting_input": awaiting_input,
        "pending_request_id": pending_request_id,
        "running_id": composer_chat.running_id,
        "has_pending_changes": composer_chat.has_pending_changes,
        "run_status": status_data,
    }


@router.post("/chat/{composer_chat_id}/cancel")
async def cancel_composer_execution(
    composer_chat_id: str,
    user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """Cancel a running composer execution."""
    chat_uuid = uuid.UUID(composer_chat_id)
    organization_uuid = uuid.UUID(user.organization_id)

    composer_chat = await ComposerService.get_composer_chat(
        chat_uuid, organization_uuid, db, kind="composer"
    )

    if not composer_chat:
        raise HTTPException(status_code=404, detail="Composer chat not found")

    if not composer_chat.running_id:
        raise HTTPException(status_code=400, detail="No active execution to cancel")

    run_id = composer_chat.running_id

    # Set cancel flag in Redis
    redis_service = await get_redis_service()
    await redis_service.set_cancel_flag(run_id, "User requested cancellation")

    # Publish cancel event
    await redis_service.publish_event(run_id, {
        "type": "cancelled",
        "reason": "User requested cancellation"
    })

    # Update status
    await redis_service.set_status(
        run_id=run_id,
        status="cancelled",
        thread_id=str(composer_chat.id),
        organization_id=user.organization_id
    )

    # If the chat was paused on a HITL interrupt, cancelling means the
    # question will never be answered. Clear the Redis pending sentinel AND
    # flip the audit row to 'cancelled' — otherwise the 7-day sentinel plus a
    # stuck 'pending' audit make GET /chat re-present the question on every
    # load (it rehydrates pending_user_input_request from exactly that pair).
    pending = await redis_service.get_composer_pending_request(
        str(composer_chat.id)
    )
    if pending is not None:
        pending_request_id = pending.get("request_id")
        if pending_request_id:
            await redis_service.clear_composer_pending_request(
                str(composer_chat.id),
                expected_request_id=pending_request_id,
            )
            await mark_audit_cancelled(db, pending_request_id)

    # Clear running state (compare-and-clear: only if this run still owns the
    # chat, so cancelling run A can't wipe a run B already started on it).
    await ComposerService.clear_running(
        composer_chat.id, db, expected_run_id=run_id
    )
    await db.commit()

    return {
        "status": "cancelled",
        "composer_chat_id": str(composer_chat.id),
        "run_id": run_id
    }
