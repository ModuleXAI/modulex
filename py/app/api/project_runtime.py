"""Public runtime for Project endpoints — ``POST /api/v1/{endpoint}``.

Authenticated ONLY by a third-party JWT minted by the project's configured
identity provider. There is no ModuleX session, no API key, and no
``X-Organization-ID``: the tenant comes from the resolved Host, server-side.

Architectural precedent: app/api/mcp_gateway.py — an APIRouter with no auth
dependency that extracts and validates credentials imperatively inside the
handler and resolves tenancy from Postgres.
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any, Optional

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import client_ip
from app.core.limit_errors import LimitExceeded
from app.core.database import AsyncSessionLocal, get_db
from app.core.redis_client import redis_client
from app.models.project import MAX_REQUEST_BYTES, Project, ProjectAuthVerifier
from app.services.projects.execution import ProjectExecutionContext
from app.services.projects.host_resolver import ResolvedHost, origin_allowed, resolve_host
from app.services.projects.readiness import require_projects_schema_ready
from app.services.projects.runtime import (
    ProjectRuntimeError,
    build_execution_context,
    canonical_body_hash,
    close_request_log,
    find_replay,
    hash_idempotency_key,
    open_request_log,
    resolve_endpoint,
    resolve_workflow_snapshot,
    upsert_external_user,
    validate_request_body,
)
from app.services.projects.verifier import (
    ProjectTokenError,
    VerifierConfig,
    verify_project_token,
)
from app.services.rate_limit_service import RateLimitService
from app.services.usage_gate import consume_sync_exec

logger = logging.getLogger(__name__)

router = APIRouter(
    tags=["Projects runtime"],
    dependencies=[Depends(require_projects_schema_ready)],
)

# Pre-authentication budget, keyed by IP, mirroring the MCP gateway's two-tier
# shape. This runs BEFORE token validation so scanning traffic is cheap.
PRE_AUTH_RATE_LIMIT_PER_MIN = 300
# Post-authentication budget, keyed by the verified subject.
PER_SUBJECT_RATE_LIMIT_PER_MIN = 120
# Per-project ceiling so one project cannot starve the organization.
PER_PROJECT_RATE_LIMIT_PER_MIN = 600

_IDEMPOTENCY_MAX_LENGTH = 128


def _error(
    status_code: int,
    code: str,
    message: str,
    *,
    retryable: bool = False,
    headers: Optional[dict[str, str]] = None,
) -> JSONResponse:
    """Opaque, stable error envelope for external callers."""
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message, "retryable": retryable}},
        headers=headers or {},
    )


def _cors_headers(resolved: ResolvedHost, origin: Optional[str]) -> dict[str, str]:
    if not origin or not resolved.allowed_origins:
        return {}
    if not origin_allowed(resolved, origin):
        return {}
    return {
        "Access-Control-Allow-Origin": origin,
        "Vary": "Origin",
        "Access-Control-Allow-Credentials": "false",
    }


async def _consume_rate_limit(key: str, limit: int) -> bool:
    """Returns True when the request may proceed.

    Note the house-wide caveat: RateLimitService fails OPEN when Redis is
    unavailable. This is the first surface where that is exposed to
    unauthenticated internet traffic; see the design note in
    MODULEX_PROJECTS_DESIGN.md §11.
    """
    allowed, _result = await RateLimitService(redis_client).check_and_consume_class(
        "project_exec", [(key, limit)]
    )
    return allowed


@router.options("/api/v1/{endpoint_name}")
async def preflight(
    endpoint_name: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Response:
    """CORS preflight.

    Answered BEFORE the credential-shape check: a browser preflight carries no
    Authorization header, so treating it like a real call would 401 every
    browser client.
    """
    resolved = await resolve_host(db, request.headers.get("host"))
    if resolved is None:
        return Response(status_code=404)
    origin = request.headers.get("origin")
    if origin and not origin_allowed(resolved, origin):
        return Response(status_code=403)
    headers = _cors_headers(resolved, origin)
    headers.update(
        {
            "Access-Control-Allow-Methods": "POST, OPTIONS",
            "Access-Control-Allow-Headers": "authorization, content-type, idempotency-key",
            "Access-Control-Max-Age": "600",
        }
    )
    return Response(status_code=204, headers=headers)


@router.post("/api/v1/{endpoint_name}")
async def invoke_endpoint(
    endpoint_name: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Response:
    correlation_id = uuid.uuid4()
    origin = request.headers.get("origin")

    # 1-2. Host -> project. Unknown host 404s (fail-closed house style); the
    # platform's own routes must never answer on a customer hostname.
    resolved = await resolve_host(db, request.headers.get("host"))
    if resolved is None:
        return _error(404, "not_found", "No project is served on this host")

    cors = _cors_headers(resolved, origin)

    # 4. Origin.
    if origin and not origin_allowed(resolved, origin):
        return _error(403, "origin_forbidden", "This origin is not allowed for this project")

    # 5. Pre-auth per-IP budget, before any token work.
    caller_ip = client_ip(request)
    if not await _consume_rate_limit(
        f"ratelimit:project_auth:ip:{caller_ip}", PRE_AUTH_RATE_LIMIT_PER_MIN
    ):
        return _error(429, "rate_limited", "Too many requests", retryable=True,
                      headers={**cors, "Retry-After": "60"})

    # 6. Body size, enforced before reading so an oversized body cannot make the
    # log insert fail instead of the request.
    declared_length = request.headers.get("content-length")
    if declared_length and declared_length.isdigit() and int(declared_length) > MAX_REQUEST_BYTES:
        return _error(413, "body_too_large", "Request body is too large", headers=cors)

    # 7. Credential shape: exactly one bearer token, no ModuleX credentials, and
    # never a client-supplied tenant header.
    if request.headers.get("x-organization-id") is not None:
        return _error(401, "unauthorized", "Invalid credentials", headers=cors)
    if request.headers.get("x-api-key") is not None:
        return _error(401, "unauthorized", "Invalid credentials", headers=cors)
    authorization = request.headers.get("authorization") or ""
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip() or token.strip().startswith("mx_"):
        return _error(
            401, "unauthorized", "Invalid credentials",
            headers={**cors, "WWW-Authenticate": "Bearer"},
        )

    # 3. Endpoint lookup.
    try:
        endpoint = await resolve_endpoint(
            db,
            organization_id=resolved.organization_id,
            project_id=resolved.project_id,
            name=endpoint_name,
        )
    except ProjectRuntimeError as exc:
        return _error(exc.status_code, exc.code, exc.message, headers=cors)

    verifier_row = (
        await db.execute(
            select(ProjectAuthVerifier).where(
                ProjectAuthVerifier.project_id == resolved.project_id,
                ProjectAuthVerifier.organization_id == resolved.organization_id,
            )
        )
    ).scalar_one_or_none()
    if verifier_row is None:
        return _error(503, "verifier_unavailable", "This project has no auth verifier",
                      retryable=True, headers=cors)

    # 8-9. THE FAIL-CLOSED BOUNDARY. Any failure here returns an opaque 401 with
    # no side effects and no database row; the machine reason stays in logs.
    try:
        subject = await verify_project_token(
            token.strip(), VerifierConfig.from_row(verifier_row)
        )
    except ProjectTokenError as exc:
        logger.info(
            "Project token rejected",
            extra={
                "reason": exc.reason,
                "project_id": str(resolved.project_id),
                "correlation_id": str(correlation_id),
            },
        )
        return _error(
            401, "invalid_token", "Invalid credentials",
            headers={**cors, "WWW-Authenticate": 'Bearer error="invalid_token"'},
        )

    # 10. Post-auth budgets, BEFORE the external-user upsert so a flood of valid
    # tokens cannot inflate the tenant table.
    if not await _consume_rate_limit(
        f"ratelimit:project_exec:subject:{resolved.project_id}:{subject.subject}",
        PER_SUBJECT_RATE_LIMIT_PER_MIN,
    ) or not await _consume_rate_limit(
        f"ratelimit:project_exec:project:{resolved.project_id}",
        PER_PROJECT_RATE_LIMIT_PER_MIN,
    ):
        return _error(429, "rate_limited", "Too many requests", retryable=True,
                      headers={**cors, "Retry-After": "60"})

    raw_body = await request.body()
    if len(raw_body) > MAX_REQUEST_BYTES:
        return _error(413, "body_too_large", "Request body is too large", headers=cors)
    try:
        body: Any = json.loads(raw_body) if raw_body else {}
    except json.JSONDecodeError:
        return _error(422, "invalid_body", "Request body must be valid JSON", headers=cors)

    # 11. External-user upsert.
    try:
        external_user_id = await upsert_external_user(
            db,
            organization_id=resolved.organization_id,
            project_id=resolved.project_id,
            provider=verifier_row.provider,
            subject=subject,
        )
    except Exception:
        logger.exception(
            "Project external-user upsert failed",
            extra={"project_id": str(resolved.project_id)},
        )
        return _error(500, "internal_error", "Request could not be processed", headers=cors)

    # 12. Idempotency.
    raw_key = (request.headers.get("idempotency-key") or "").strip()
    idempotency_hash: Optional[str] = None
    canonical_hash: Optional[str] = None
    if raw_key:
        if len(raw_key) > _IDEMPOTENCY_MAX_LENGTH:
            return _error(400, "invalid_idempotency_key",
                          "Idempotency-Key is too long", headers=cors)
        idempotency_hash = hash_idempotency_key(raw_key)
        canonical_hash = canonical_body_hash(body)
        try:
            replay = await find_replay(
                db,
                endpoint_id=endpoint.id,
                external_user_id=external_user_id,
                idempotency_key_hash=idempotency_hash,
                canonical_hash=canonical_hash,
            )
        except ProjectRuntimeError as exc:
            return _error(exc.status_code, exc.code, exc.message,
                          retryable=exc.retryable, headers=cors)
        if replay is not None:
            return JSONResponse(
                status_code=replay.status_code,
                content=replay.payload,
                headers={**cors, "Idempotent-Replay": "true"},
            )

    if endpoint.kind == "assistant":
        return await _run_assistant_endpoint(
            db=db,
            request=request,
            resolved=resolved,
            endpoint=endpoint,
            subject_id=external_user_id,
            subject=subject.subject,
            body=body,
            raw_body_length=len(raw_body),
            correlation_id=correlation_id,
            caller_ip=caller_ip,
            idempotency_hash=idempotency_hash,
            canonical_hash=canonical_hash,
            cors=cors,
        )

    return await _run_workflow_endpoint(
        db=db,
        request=request,
        resolved=resolved,
        endpoint=endpoint,
        subject_id=external_user_id,
        subject=subject.subject,
        body=body,
        raw_body_length=len(raw_body),
        correlation_id=correlation_id,
        caller_ip=caller_ip,
        idempotency_hash=idempotency_hash,
        canonical_hash=canonical_hash,
        cors=cors,
    )


async def _run_workflow_endpoint(
    *,
    db: AsyncSession,
    request: Request,
    resolved: ResolvedHost,
    endpoint: Any,
    subject_id: uuid.UUID,
    subject: str,
    body: Any,
    raw_body_length: int,
    correlation_id: uuid.UUID,
    caller_ip: Optional[str],
    idempotency_hash: Optional[str],
    canonical_hash: Optional[str],
    cors: dict[str, str],
) -> Response:
    from app.services.workflow_executor_service import execute_workflow_awaitable

    try:
        snapshot = await resolve_workflow_snapshot(
            db, organization_id=resolved.organization_id, endpoint=endpoint
        )
        validated = validate_request_body(snapshot.input_schema, body)
    except ProjectRuntimeError as exc:
        return _error(exc.status_code, exc.code, exc.message,
                      retryable=exc.retryable, headers=cors)
    except Exception:
        # Anything unexpected must still answer through this router's envelope.
        # An exception escaping the handler is caught by ServerErrorMiddleware,
        # which runs OUTSIDE CORSMiddleware, so its 500 carries no CORS headers
        # and a browser client cannot see it at all.
        logger.exception(
            "Project workflow snapshot resolution failed",
            extra={
                "project_id": str(resolved.project_id),
                "endpoint_id": str(endpoint.id),
                "correlation_id": str(correlation_id),
            },
        )
        return _error(500, "internal_error", "Request could not be processed", headers=cors)

    # 13. Durable record + lease. First database write of the request.
    try:
        request_log = await open_request_log(
            db,
            organization_id=resolved.organization_id,
            project_id=resolved.project_id,
            endpoint_id=endpoint.id,
            external_user_id=subject_id,
            correlation_id=correlation_id,
            request_path=str(request.url.path),
            http_method="POST",
            request_body=body,
            request_bytes=raw_body_length,
            source_ip=caller_ip,
            user_agent=request.headers.get("user-agent"),
            idempotency_key_hash=idempotency_hash,
            canonical_hash=canonical_hash,
            timeout_seconds=endpoint.timeout_seconds,
        )
    except ProjectRuntimeError as exc:
        return _error(exc.status_code, exc.code, exc.message,
                      retryable=exc.retryable, headers=cors)
    except Exception:
        logger.exception(
            "Project workflow request log could not be opened",
            extra={
                "project_id": str(resolved.project_id),
                "endpoint_id": str(endpoint.id),
                "correlation_id": str(correlation_id),
            },
        )
        return _error(500, "internal_error", "Request could not be processed", headers=cors)

    context = build_execution_context(
        resolved_organization_id=resolved.organization_id,
        project=resolved,
        endpoint=endpoint,
        external_user_id=subject_id,
        external_subject=subject,
        request_log=request_log,
    )
    identity = context.request_identity()
    run_id = f"proj_{request_log.id.hex}"

    try:
        await consume_sync_exec(
            organization_id=str(resolved.organization_id),
            user_id=None,
            request_identity=identity,
        )
        workflow_def, fired_trigger_id = _workflow_definition(snapshot.workflow_schema)
        outcome = await execute_workflow_awaitable(
            workflow_def=workflow_def,
            input_data={**snapshot.default_input, **validated},
            config={
                "configurable": {"thread_id": run_id},
                "recursion_limit": _recursion_limit(snapshot.config),
            },
            run_id=run_id,
            thread_id=run_id,
            workflow_id=snapshot.workflow_id,
            deployment_id=snapshot.deployment_id,
            db_session_maker=AsyncSessionLocal,
            execution_context=context,
            timeout=context.remaining_seconds(),
            trigger_node_id=fired_trigger_id,
        )
    except LimitExceeded as exc:
        await close_request_log(
            db,
            request_log_id=request_log.id,
            organization_id=resolved.organization_id,
            status="rejected",
            error_code=exc.envelope.code,
            retryable=exc.envelope.layer == "rate",
        )
        return JSONResponse(
            status_code=exc.http_status,
            content={
                "error": {
                    "code": exc.envelope.code,
                    "message": "The workspace has reached its configured limit",
                    "retryable": exc.envelope.layer == "rate",
                }
            },
            headers={**cors, **exc.headers},
        )
    except TimeoutError:
        await close_request_log(
            db, request_log_id=request_log.id, organization_id=resolved.organization_id,
            status="timed_out", error_code="timeout", retryable=True,
            workflow_run_id=run_id,
        )
        return _error(504, "timeout", "The endpoint timed out", retryable=True, headers=cors)
    except Exception:
        logger.exception(
            "Project workflow endpoint failed",
            extra={"project_id": str(resolved.project_id), "run_id": run_id},
        )
        await close_request_log(
            db, request_log_id=request_log.id, organization_id=resolved.organization_id,
            status="failed", error_code="execution_failed", retryable=False,
            workflow_run_id=run_id,
        )
        return _error(502, "execution_failed", "The endpoint failed to execute", headers=cors)

    if outcome.status not in ("completed", "succeeded"):
        await close_request_log(
            db, request_log_id=request_log.id, organization_id=resolved.organization_id,
            status="failed", error_code=f"workflow_{outcome.status}", retryable=False,
            workflow_run_id=run_id,
            accepted_workflow_id=snapshot.workflow_id,
            accepted_deployment_id=snapshot.deployment_id,
        )
        if outcome.status == "interrupted":
            # NOT a failure, and saying so mattered: the workflow reached a node
            # that waits for a human, and this surface has no human and no
            # channel to reach one. Reported apart from workflow_failed so the
            # customer's app can tell "your backend is misconfigured" from "the
            # run crashed" — the two need completely different responses, and a
            # generic 502 sent the last investigation to the wrong layer.
            logger.warning(
                "Project workflow endpoint reached an approval node",
                extra={
                    "project_id": str(resolved.project_id),
                    "endpoint_id": str(endpoint.id),
                    "run_id": run_id,
                },
            )
            return _error(
                409, "approval_required",
                "This endpoint's workflow pauses for human approval, which cannot be "
                "granted on an externally-called endpoint. The project's owner must "
                "remove that step.",
                headers=cors,
            )
        return _error(502, "workflow_failed",
                      "The workflow did not complete successfully", headers=cors)

    payload = {"data": outcome.output, "request_id": str(request_log.id)}
    await close_request_log(
        db,
        request_log_id=request_log.id,
        organization_id=resolved.organization_id,
        status="succeeded",
        response_payload=payload,
        workflow_run_id=run_id,
        accepted_workflow_id=snapshot.workflow_id,
        accepted_deployment_id=snapshot.deployment_id,
    )
    return JSONResponse(status_code=200, content=payload, headers=cors)


def _workflow_definition(workflow_schema: dict[str, Any]):
    # Gated like every other run surface. A project is an externally-callable backend, so its
    # caller cannot fix the workflow — but the refusal still has to be a 422 naming the node
    # rather than a 500, which is what an unhandled Pydantic error produced here.
    #
    # Returns the resolved trigger alongside the definition so the run row records which entry
    # point a project call came in through. A project endpoint is exactly the kind of surface an
    # `api_trigger` exists for, and a run history that cannot name it is unreadable once a workflow
    # offers more than one way in.
    from app.services.workflow_compile import load_runnable_entry

    return load_runnable_entry(workflow_schema)


def _recursion_limit(config: dict[str, Any]) -> int:
    raw = config.get("recursion_limit", 100)
    try:
        return min(max(int(raw), 1), 1000)
    except (TypeError, ValueError):
        return 100


async def _run_assistant_endpoint(
    *,
    db: AsyncSession,
    request: Request,
    resolved: ResolvedHost,
    endpoint: Any,
    subject_id: uuid.UUID,
    subject: str,
    body: Any,
    raw_body_length: int,
    correlation_id: uuid.UUID,
    caller_ip: Optional[str],
    idempotency_hash: Optional[str],
    canonical_hash: Optional[str],
    cors: dict[str, str],
) -> Response:
    """One agentic turn, scoped to (organization, project, external end-user).

    Capability scoping is deny-by-default and lives in
    app/services/projects/assistant.py: without it the built-in assistant
    toolset would expose org-wide knowledge search and org-wide file reads to an
    external end-user.
    """
    from app.services.projects.assistant import (
        PROJECT_ASSISTANT_PROFILE,
        build_system_prompt,
        build_tools,
        get_or_create_chat,
        load_grant,
        record_message,
    )

    message = body.get("message") if isinstance(body, dict) else None
    if not isinstance(message, str) or not message.strip():
        return _error(422, "invalid_body",
                      "Provide a non-empty 'message' string", headers=cors)
    if len(message) > 32_000:
        return _error(413, "body_too_large", "Message is too long", headers=cors)

    # Setup, wrapped whole. An exception escaping this handler reaches Starlette's
    # ServerErrorMiddleware, which sits OUTSIDE CORSMiddleware and answers with a
    # bare 500 carrying no Access-Control-Allow-Origin — so a browser refuses to
    # expose it and the caller sees an opaque network error rather than a
    # diagnosable status. For a surface whose entire clientele is browsers, an
    # unhandled 500 is worse than useless: it is invisible.
    try:
        grant = await load_grant(
            db,
            organization_id=resolved.organization_id,
            endpoint=endpoint,
            # Both come from the verified token, never from the request body.
            # They resolve the endpoint's pinned arguments down to THIS caller,
            # which is what scopes an org-wide credential to one end-user.
            external_subject=subject,
            external_user_id=subject_id,
        )
        chat = await get_or_create_chat(
            db,
            organization_id=resolved.organization_id,
            project_id=resolved.project_id,
            endpoint_id=endpoint.id,
            external_user_id=subject_id,
        )
        request_log = await open_request_log(
            db,
            organization_id=resolved.organization_id,
            project_id=resolved.project_id,
            endpoint_id=endpoint.id,
            external_user_id=subject_id,
            correlation_id=correlation_id,
            request_path=str(request.url.path),
            http_method="POST",
            request_body=body,
            request_bytes=raw_body_length,
            source_ip=caller_ip,
            user_agent=request.headers.get("user-agent"),
            idempotency_key_hash=idempotency_hash,
            canonical_hash=canonical_hash,
            timeout_seconds=endpoint.timeout_seconds,
        )
        context = build_execution_context(
            resolved_organization_id=resolved.organization_id,
            project=resolved,
            endpoint=endpoint,
            external_user_id=subject_id,
            external_subject=subject,
            request_log=request_log,
        )
    except ProjectRuntimeError as exc:
        return _error(exc.status_code, exc.code, exc.message,
                      retryable=exc.retryable, headers=cors)
    except Exception:
        logger.exception(
            "Project assistant setup failed",
            extra={
                "project_id": str(resolved.project_id),
                "endpoint_id": str(endpoint.id),
                "correlation_id": str(correlation_id),
            },
        )
        return _error(500, "internal_error", "Request could not be processed", headers=cors)
    identity = context.request_identity()
    run_id = f"proj_{request_log.id.hex}"

    try:
        await consume_sync_exec(
            organization_id=str(resolved.organization_id),
            user_id=None,
            request_identity=identity,
        )

        await record_message(
            db, chat_id=chat.id, role="user", content={"text": message},
            run_id=run_id, request_log_id=request_log.id,
        )
        if wants_stream(request):
            # The request-scoped session is RELEASED before streaming starts.
            # FastAPI tears down yield-dependencies only after the response
            # completes, so a stream would otherwise pin one pooled connection
            # for its whole life — the pool is 10+5 per replica and this endpoint
            # admits 30 calls a minute each lasting up to 230s, so a handful of
            # concurrent readers would exhaust it. Everything after this point
            # opens its own short-lived session.
            await db.close()
            return StreamingResponse(
                _assistant_event_stream(
                    organization_id=str(resolved.organization_id),
                    project_id=resolved.project_id,
                    endpoint=endpoint,
                    chat=chat,
                    grant=grant,
                    message=message,
                    run_id=run_id,
                    request_log_id=request_log.id,
                    project_storage_limit=resolved.project_storage_limit,
                    per_user_storage_limit=resolved.per_user_storage_limit,
                ),
                media_type="text/event-stream",
                headers={
                    **cors,
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                    # nginx and friends buffer by default, which turns a stream
                    # back into a single slow response.
                    "X-Accel-Buffering": "no",
                },
            )

        answer = await _invoke_assistant(
            organization_id=str(resolved.organization_id),
            endpoint=endpoint,
            chat=chat,
            grant=grant,
            message=message,
            profile=PROJECT_ASSISTANT_PROFILE,
            build_tools=build_tools,
            build_system_prompt=build_system_prompt,
            project_storage_limit=resolved.project_storage_limit,
            per_user_storage_limit=resolved.per_user_storage_limit,
        )
        await record_message(
            db, chat_id=chat.id, role="assistant", content={"text": answer},
            run_id=run_id, request_log_id=request_log.id,
        )
    except LimitExceeded as exc:
        await close_request_log(
            db, request_log_id=request_log.id, organization_id=resolved.organization_id,
            status="rejected", error_code=exc.envelope.code,
            retryable=exc.envelope.layer == "rate",
        )
        return JSONResponse(
            status_code=exc.http_status,
            content={"error": {"code": exc.envelope.code,
                               "message": "The workspace has reached its configured limit",
                               "retryable": exc.envelope.layer == "rate"}},
            headers={**cors, **exc.headers},
        )
    except Exception:
        logger.exception(
            "Project assistant endpoint failed",
            extra={"project_id": str(resolved.project_id), "run_id": run_id},
        )
        await close_request_log(
            db, request_log_id=request_log.id, organization_id=resolved.organization_id,
            status="failed", error_code="assistant_failed", retryable=False,
        )
        return _error(502, "assistant_failed", "The assistant failed to respond", headers=cors)

    payload = {
        "data": {"message": answer, "conversation_id": str(chat.id)},
        "request_id": str(request_log.id),
    }
    await close_request_log(
        db, request_log_id=request_log.id, organization_id=resolved.organization_id,
        status="succeeded", response_payload=payload,
    )
    return JSONResponse(status_code=200, content=payload, headers=cors)


async def _assistant_event_stream(
    *, organization_id: str, project_id: Any, endpoint: Any, chat: Any, grant: Any,
    message: str, run_id: str, request_log_id: Any,
    project_storage_limit: Any = None, per_user_storage_limit: Any = None,
):
    """The SSE body: deltas, then one terminal event.

    Every database write in here opens its OWN short-lived session. The request
    session was released before the response started, and holding one for the
    life of a stream is what would exhaust the pool.

    The terminal bookkeeping sits in `finally` because the most likely way this
    ends is not an exception but a CLOSED SOCKET — an end-user navigating away
    mid-answer. The organization was already charged before execution began, so
    a request that vanishes must still leave a closed log rather than a row stuck
    at `running` forever.
    """
    from app.services.projects.assistant import (
        PROJECT_ASSISTANT_PROFILE,
        build_system_prompt,
        build_tools,
        record_message,
    )

    pieces: list[str] = []
    status = "succeeded"
    error_code: Optional[str] = None
    try:
        async with AsyncSessionLocal() as db:
            await record_message(
                db, chat_id=chat.id, role="user", content={"text": message},
                run_id=run_id, request_log_id=request_log_id,
            )
        async for piece in _stream_assistant(
            organization_id=organization_id,
            endpoint=endpoint,
            chat=chat,
            grant=grant,
            message=message,
            profile=PROJECT_ASSISTANT_PROFILE,
            build_tools=build_tools,
            build_system_prompt=build_system_prompt,
            project_storage_limit=project_storage_limit,
            per_user_storage_limit=per_user_storage_limit,
        ):
            pieces.append(piece)
            yield _sse({"type": "delta", "text": piece})
    except Exception:
        logger.exception(
            "Project assistant stream failed",
            extra={"project_id": str(project_id), "run_id": run_id},
        )
        status, error_code = "failed", "assistant_failed"
        # The status line went out as 200 the moment the stream opened, so a
        # failure can only be an EVENT. A caller that stops reading at the first
        # non-delta would otherwise treat a broken answer as a complete one.
        yield _sse({
            "type": "error",
            "error": {"code": "assistant_failed",
                      "message": "The assistant failed to respond",
                      "retryable": False},
        })
    else:
        answer = "".join(pieces)
        yield _sse({
            "type": "done",
            "data": {"message": answer, "conversation_id": str(chat.id)},
            "request_id": str(request_log_id),
        })
    finally:
        answer = "".join(pieces)
        try:
            async with AsyncSessionLocal() as db:
                if answer:
                    await record_message(
                        db, chat_id=chat.id, role="assistant",
                        content={"text": answer},
                        run_id=run_id, request_log_id=request_log_id,
                    )
                await close_request_log(
                    db,
                    request_log_id=request_log_id,
                    organization_id=uuid.UUID(organization_id),
                    status=status,
                    error_code=error_code,
                    response_payload=(
                        {"data": {"message": answer, "conversation_id": str(chat.id)},
                         "request_id": str(request_log_id)}
                        if status == "succeeded" else None
                    ),
                )
        except Exception:
            # Never re-raise out of a generator's finally: it would replace the
            # real outcome with a bookkeeping error the caller cannot act on.
            logger.exception(
                "Project assistant stream bookkeeping failed",
                extra={"run_id": run_id},
            )


def wants_stream(request: Request) -> bool:
    """Whether the caller asked for Server-Sent Events.

    Negotiated on Accept rather than a separate URL or a body flag: the customer
    keeps one endpoint and one contract, and a client that does not know about
    streaming keeps getting exactly the JSON it always got.
    """
    accept = (request.headers.get("accept") or "").lower()
    return "text/event-stream" in accept


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, default=str)}\n\n"


async def _stream_assistant(
    *, organization_id: str, endpoint: Any, chat: Any, grant: Any,
    message: str, profile: str, build_tools: Any, build_system_prompt: Any,
    project_storage_limit: Any = None, per_user_storage_limit: Any = None,
):
    """Yield the assistant's reply in pieces, then the finished text.

    The same agent as _invoke_assistant, consumed through astream_events instead
    of ainvoke. Deliberately NOT routed through Redis the way the in-app
    assistant is: that shape exists so a browser tab can reconnect to a run it
    lost, and it costs a second request, a run id and a channel. An embedded
    widget calling one endpoint needs none of that.
    """
    agent, _ = await _build_assistant_agent(
        organization_id=organization_id, endpoint=endpoint, chat=chat, grant=grant,
        profile=profile, build_tools=build_tools,
        build_system_prompt=build_system_prompt,
        project_storage_limit=project_storage_limit,
        per_user_storage_limit=per_user_storage_limit,
    )

    async for event in agent.astream_events(
        {"messages": [{"role": "user", "content": message}]},
        config={
            "configurable": {"thread_id": str(chat.id)},
            "recursion_limit": max(4, min(grant.max_iterations * 2, 60)),
        },
        version="v2",
    ):
        if event.get("event") != "on_chat_model_stream":
            continue
        chunk = (event.get("data") or {}).get("chunk")
        text = getattr(chunk, "content", None)
        if isinstance(text, list):
            # Anthropic-style content blocks.
            text = "".join(
                part.get("text", "") for part in text if isinstance(part, dict)
            )
        if text:
            yield text


async def _build_assistant_agent(
    *, organization_id: str, endpoint: Any, chat: Any, grant: Any,
    profile: str, build_tools: Any, build_system_prompt: Any,
    project_storage_limit: Any = None, per_user_storage_limit: Any = None,
):
    """The agent, shared by the buffered and streaming paths.

    Extracted so the two cannot drift. A difference between what a streaming
    caller and a buffered caller are served would be a difference in what the
    assistant can DO, decided by an Accept header.
    """
    """Build the restricted agent and run one turn.

    The chat row id is the LangGraph thread_id, which is what keeps each
    external end-user's memory isolated.
    """
    from app.core.database import AsyncSessionLocal as SessionMaker
    from app.services.checkpointer_service import get_checkpointer
    from app.services.composer.composer_agent import create_composer_agent
    from app.services.organization_service import OrganizationService

    llm_config = await OrganizationService.get_composer_llm_default(organization_id)
    if not llm_config:
        raise RuntimeError("This organization has no default assistant model configured")

    from app.core.database import engine
    from app.models.workflow_schemas import LLMConfig
    from app.services.workflow_engine import initialize_llm

    async with SessionMaker() as db:
        chat_model, _credential = await initialize_llm(
            llm_config=LLMConfig(**llm_config),
            db=db,
            organization_id=organization_id,
            # NOT the endpoint id. There is no ModuleX user behind an external
            # end-user's call, and `credential_usage_logs.user_id` carries a
            # foreign key to `users` — passing any non-null id that is not a real
            # user aborts the insert and takes the whole request down with it.
            # The column is nullable precisely for non-human callers; the row
            # still carries organization_id, which is what the org is billed on.
            # Credential SELECTION never reads user_id (it resolves on
            # organization + integration + credential_id), so this costs nothing.
            user_id=None,
            request_metadata={"surface": profile},
        )

    tools = build_tools(
        organization_id=organization_id,
        endpoint_id=str(endpoint.id),
        db_session_maker=SessionMaker,
        grant=grant,
        chat_id=str(chat.id),
        # Scope for the file tools, taken from the chat row and the resolved
        # host — both server-derived. The chat is keyed on (endpoint, external
        # user), so its own columns ARE the scope; nothing here comes from the
        # request body.
        project_id=chat.project_id,
        external_user_id=chat.external_user_id,
        project_storage_limit=project_storage_limit,
        per_user_storage_limit=per_user_storage_limit,
    )
    agent = create_composer_agent(
        organization_id=organization_id,
        user_id=str(endpoint.id),
        workflow_id=None,
        db_session_maker=SessionMaker,
        composer_chat_id=str(chat.id),
        checkpointer=await get_checkpointer(engine),
        chat_model=chat_model,
        profile=profile,
        tools=tools,
        # Built from `tools` rather than from the profile, so the model is told
        # about exactly what it was handed. Without this the surface inherits the
        # in-app assistant's prompt, which introduces itself as ModuleX and lists
        # fourteen tools that are not bound here.
        system_prompt=build_system_prompt(grant=grant, tools=tools),
        max_iterations=grant.max_iterations,
    )
    return agent, None


async def _invoke_assistant(
    *, organization_id: str, endpoint: Any, chat: Any, grant: Any,
    message: str, profile: str, build_tools: Any, build_system_prompt: Any,
    project_storage_limit: Any = None, per_user_storage_limit: Any = None,
) -> str:
    """One agentic turn, buffered — the reply is returned whole."""
    agent, _ = await _build_assistant_agent(
        organization_id=organization_id, endpoint=endpoint, chat=chat, grant=grant,
        profile=profile, build_tools=build_tools,
        build_system_prompt=build_system_prompt,
        project_storage_limit=project_storage_limit,
        per_user_storage_limit=per_user_storage_limit,
    )
    result = await agent.ainvoke(
        {"messages": [{"role": "user", "content": message}]},
        config={
            "configurable": {"thread_id": str(chat.id)},
            "recursion_limit": max(4, min(grant.max_iterations * 2, 60)),
        },
    )
    messages = result.get("messages") if isinstance(result, dict) else None
    if messages:
        last = messages[-1]
        content = getattr(last, "content", None)
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            return "".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
    return ""
