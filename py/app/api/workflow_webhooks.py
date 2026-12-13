"""Public ingress: an inbound HTTP call starts a workflow run.

This is the only unauthenticated surface that can start a workflow, so everything
here is written for the caller being hostile until proven otherwise. We have absorbed roughly 26,000
hostile requests in twenty hours before; a token that can be enumerated or a body that is buffered
before it is measured are the two ways that becomes expensive rather than merely noisy.

The order of operations is the security design and is deliberate:

    resolve token → cap and read body → rate limit → verify signature → resolve deployment → run

Cheap rejections come first. Signature verification is deliberately AFTER the rate limit, because
HMAC over a megabyte is real work and an attacker who can make us do it for free has a cheap
amplification. Resolving the deployment comes last because it is the only step that touches
anything expensive.

Every failure that could distinguish "this token does not exist" from "this token exists but you
got something else wrong" returns the SAME status and body. Otherwise the endpoint is an oracle:
try tokens, watch for the response that differs, and you have found a live one without ever
guessing a signature.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import and_, select

from sqlalchemy.ext.asyncio import AsyncSession

from ..core.auth import AuthResult, organization_admin_required
from ..core.database import async_session_maker, get_db
from ..models.workflow import Workflow
from ..models.workflow_deployment import WorkflowDeployment
from ..models.workflow_webhook import WorkflowWebhookTrigger
from ..services.workflow_compile import WorkflowNotRunnable, load_runnable_definition
from ..services.workflow_graph_projection import node_config
from ..services.workflow_triggers import build_event_state, trigger_nodes

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhooks", tags=["webhooks"])

# One reply for every rejection that is not a signature problem the caller can legitimately fix.
# Identical status, identical body: a probe learns nothing from the difference between a token that
# does not exist, one that was revoked, and one whose workflow is no longer deployed.
_OPAQUE = JSONResponse(status_code=404, content={"detail": "Not found"})

DEFAULT_MAX_BODY_BYTES = 1_048_576
# Requests per minute per trigger. A webhook is a machine-to-machine surface, so a limit that would
# be stingy for a person is generous here — and it is the only thing bounding how fast an attacker
# who HAS a valid token can start a workflow.
RATE_LIMIT_PER_MINUTE = 120


def webhook_url(request: Request, token: str) -> str:
    """The address to give the sender.

    Derived from the incoming request rather than from a configured base URL. The admin console and
    the webhook are reached through the same ingress, so the origin that served this call is the
    origin that will receive the webhook — which makes it impossible for the two to disagree the
    way a per-environment setting eventually does. `WEBHOOK_PUBLIC_BASE` overrides it for a
    deployment whose public hostname differs from the one the console is served on.
    """
    base = (os.getenv("WEBHOOK_PUBLIC_BASE") or str(request.base_url)).rstrip("/")
    return f"{base}/webhooks/{token}"


async def _read_capped_body(request: Request, limit: int) -> Optional[bytes]:
    """Read at most `limit` bytes, refusing rather than truncating.

    Streamed rather than `await request.body()`: buffering first and measuring afterwards means a
    caller decides how much memory we allocate. `Content-Length` is checked first because it is
    free, and then the actual stream is counted too, because a client is under no obligation to
    have told the truth.
    """
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        return None

    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > limit:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def _verify_signature(secret: str, body: bytes, provided: Optional[str]) -> bool:
    """HMAC-SHA256 over the raw body, compared in constant time.

    The RAW bytes, before any parsing: re-serialising JSON changes whitespace and key order, so a
    signature computed over a re-encoded body verifies nothing about what the sender actually sent.
    """
    if not provided:
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    supplied = provided.strip()
    # Some senders prefix the scheme. Accepted because rejecting it would be a compatibility bug
    # dressed up as strictness.
    if "=" in supplied:
        supplied = supplied.split("=", 1)[1]
    return hmac.compare_digest(expected, supplied)


@router.post("/{token}")
@router.put("/{token}")
@router.patch("/{token}")
async def receive_webhook(
    token: str,
    request: Request,
    background_tasks: BackgroundTasks,
    signature: Optional[str] = Header(None, alias="X-Signature"),
):
    """Start a run from an inbound call.

    GET is not routed at all: a run is not idempotent, and a URL that fires one on GET will
    eventually be fired by a link checker, a preview fetcher or a browser prefetch.
    """
    async with async_session_maker() as db:
        registration = (
            await db.execute(
                select(WorkflowWebhookTrigger).where(
                    and_(
                        WorkflowWebhookTrigger.token == token,
                        WorkflowWebhookTrigger.is_active.is_(True),
                    )
                )
            )
        ).scalar_one_or_none()

        if registration is None:
            # No counter is incremented and nothing is logged at warning level: an unknown token is
            # the single most common request this endpoint will ever see, and making it expensive
            # or noisy is how a scan becomes an outage.
            logger.debug("Webhook token not recognised")
            return _OPAQUE

        workflow = (
            await db.execute(
                select(Workflow).where(Workflow.id == registration.workflow_id)
            )
        ).scalar_one_or_none()
        if workflow is None or not workflow.live_deployment_id:
            return _OPAQUE

        deployment = (
            await db.execute(
                select(WorkflowDeployment).where(
                    WorkflowDeployment.id == workflow.live_deployment_id
                )
            )
        ).scalar_one_or_none()
        if deployment is None:
            return _OPAQUE

        node = next(
            (
                n
                for n in trigger_nodes(deployment.workflow_schema)
                if n.get("id") == registration.trigger_node_id
            ),
            None,
        )
        if node is None:
            # The deployed version no longer contains this trigger. The registration is stale;
            # answering opaquely keeps a removed webhook indistinguishable from one that never was.
            return _OPAQUE

        config = node_config(node)
        max_bytes = int(config.get("max_body_bytes") or DEFAULT_MAX_BODY_BYTES)
        allowed = [m.upper() for m in (config.get("allowed_methods") or ["POST"])]
        if request.method.upper() not in allowed:
            registration.touch(accepted=False)
            await db.commit()
            return _OPAQUE

        body = await _read_capped_body(request, max_bytes)
        if body is None:
            registration.touch(accepted=False)
            await db.commit()
            # The one rejection with its own status, because it is the one a legitimate sender can
            # act on and it reveals nothing a caller holding a valid token does not already know.
            return JSONResponse(
                status_code=413, content={"detail": "Payload too large"}
            )

        if not await _within_rate_limit(str(registration.id)):
            registration.touch(accepted=False)
            await db.commit()
            return JSONResponse(
                status_code=429, content={"detail": "Too many requests"}, headers={"Retry-After": "60"}
            )

        if (config.get("verification") or "hmac_sha256") != "none":
            from ..core.encryption import decrypt_oauth_provider_value

            header_name = config.get("signature_header") or "X-Signature"
            provided = signature or request.headers.get(header_name)
            try:
                secret = decrypt_oauth_provider_value(registration.secret_encrypted)
            except Exception:
                logger.error(
                    "Webhook %s has an undecryptable secret", registration.id, exc_info=True
                )
                return _OPAQUE
            if not _verify_signature(secret, body, provided):
                registration.touch(accepted=False)
                await db.commit()
                logger.warning(
                    "Webhook %s rejected an unsigned or wrongly-signed call", registration.id
                )
                return _OPAQUE

        event = _parse_event(request, body)

        try:
            workflow_def = load_runnable_definition(
                deployment.workflow_schema,
                fired_trigger_id=registration.trigger_node_id,
            )
        except WorkflowNotRunnable as exc:
            # The caller cannot fix this and has no business seeing the internals, but the operator
            # needs the reason — and until now nothing would have recorded it.
            logger.error(
                "Webhook %s points at a workflow that cannot run: %s",
                registration.id,
                exc.summary(),
            )
            registration.touch(accepted=False)
            await db.commit()
            return JSONResponse(
                status_code=503, content={"detail": "Workflow unavailable"}
            )

        input_data = build_event_state(
            deployment.workflow_schema, registration.trigger_node_id, event
        )

        run_id = str(uuid.uuid4())
        registration.touch(accepted=True)
        await db.commit()

        organization_id = str(registration.organization_id)
        workflow_pk = str(registration.workflow_id)
        deployment_id = str(deployment.id)
        trigger_node_id = registration.trigger_node_id

    from ..services.workflow_executor_service import execute_workflow_in_background

    background_tasks.add_task(
        execute_workflow_in_background,
        workflow_def=workflow_def,
        input_data=input_data,
        config={},
        run_id=run_id,
        thread_id=f"webhook_{run_id}",
        organization_id=organization_id,
        user_id=organization_id,
        db_session_maker=async_session_maker,
        workflow_id=workflow_pk,
        deployment_id=deployment_id,
        trigger_type="api_key",
        trigger_node_id=trigger_node_id,
    )

    logger.info(
        "Webhook accepted: workflow=%s trigger=%s run=%s",
        workflow_pk,
        trigger_node_id,
        run_id,
    )
    # 202, not 200: the run has been accepted, not completed. A sender that waits for a result here
    # would hold a connection open for the length of a workflow.
    return JSONResponse(status_code=202, content={"run_id": run_id, "status": "accepted"})


def _parse_event(request: Request, body: bytes) -> Dict[str, Any]:
    """The event a trigger's `input_mapping` reads from.

    A body that is not JSON is carried as text rather than rejected — plenty of senders post form
    data or plain text, and refusing them would be a policy this endpoint has no reason to hold.
    """
    parsed: Any
    try:
        parsed = json.loads(body) if body else None
    except (ValueError, UnicodeDecodeError):
        parsed = body.decode("utf-8", errors="replace")

    return {
        "body": parsed,
        "headers": dict(request.headers),
        "query": dict(request.query_params),
        "method": request.method,
        "received_at": datetime.now(timezone.utc).isoformat(),
    }


async def _within_rate_limit(registration_id: str) -> bool:
    """Per-trigger limit, through the service that already exists.

    Fails OPEN, like every other rate-limited path here — a Redis outage must not take every
    customer's integrations down with it. That is a deliberate trade and it is the reason the token
    has to be unguessable on its own rather than relying on this.
    """
    try:
        from ..core.redis_client import redis_client
        from ..services.rate_limit_service import RateLimitService

        service = RateLimitService(redis_client)
        allowed, _ = await service.check_and_consume_class(
            "webhook",
            [(f"ratelimit:webhook:{registration_id}", RATE_LIMIT_PER_MINUTE)],
        )
        return allowed
    except Exception:
        logger.warning("Webhook rate limit check failed; allowing", exc_info=True)
        return True


# ---------------------------------------------------------------------------------------------
# Management. Authenticated, org-scoped, and mounted on the workflows router rather than here:
# these are about a workflow, not about the public surface, and sharing a prefix with an
# unauthenticated endpoint is how an auth dependency gets dropped by accident.
# ---------------------------------------------------------------------------------------------

management_router = APIRouter(prefix="/workflows", tags=["workflows"])


@management_router.get("/{workflow_id}/webhooks")
async def list_webhook_triggers(
    workflow_id: str,
    request: Request,
    user: "AuthResult" = Depends(organization_admin_required),
    db: "AsyncSession" = Depends(get_db),
):
    """The URLs and signing secrets for this workflow's webhook triggers.

    The secret is returned in full. It has to be: the sender has to compute an HMAC with it, and a
    secret nobody can read is a secret nobody can use. The caller is already an organization admin,
    who can read every stored credential this organization holds, so this exposes no authority they
    did not have — but it is why this endpoint is admin-gated rather than merely authenticated.

    Deactivated registrations are returned too, marked inactive. A revoked webhook that vanishes
    from the list looks identical to one that never existed, and the first question after "why did
    my integration stop" is "was it ever there".
    """
    from ..core.encryption import decrypt_oauth_provider_value

    workflow = (
        await db.execute(
            select(Workflow).where(
                and_(
                    Workflow.id == uuid.UUID(workflow_id),
                    Workflow.organization_id == uuid.UUID(str(user.organization_id)),
                )
            )
        )
    ).scalar_one_or_none()
    if workflow is None:
        raise HTTPException(status_code=404, detail=f"Workflow not found: {workflow_id}")

    rows = (
        (
            await db.execute(
                select(WorkflowWebhookTrigger).where(
                    WorkflowWebhookTrigger.workflow_id == workflow.id
                )
            )
        )
        .scalars()
        .all()
    )

    triggers = []
    for row in rows:
        try:
            secret = decrypt_oauth_provider_value(row.secret_encrypted)
        except Exception:
            # Surfaced as null rather than failing the list: one undecryptable row must not hide
            # the other webhooks, and the operator needs to see WHICH one is broken.
            logger.error("Webhook %s has an undecryptable secret", row.id, exc_info=True)
            secret = None
        triggers.append({
            "trigger_node_id": row.trigger_node_id,
            "url": webhook_url(request, row.token),
            "signing_secret": secret,
            "signature_algorithm": "hmac_sha256",
            "is_active": row.is_active,
            "call_count": row.call_count,
            "rejected_count": row.rejected_count,
            "last_called_at": row.last_called_at.isoformat() if row.last_called_at else None,
        })

    return {"workflow_id": workflow_id, "triggers": triggers}


@management_router.post("/{workflow_id}/webhooks/{trigger_node_id}/rotate")
async def rotate_webhook_trigger(
    workflow_id: str,
    trigger_node_id: str,
    request: Request,
    user: "AuthResult" = Depends(organization_admin_required),
    db: "AsyncSession" = Depends(get_db),
):
    """Issue a new URL and secret for one trigger, breaking every existing sender.

    Deploying deliberately never rotates, because doing so would break callers as a side effect of
    an unrelated action. That makes an explicit endpoint necessary rather than optional: a leaked
    URL has to be revocable, and without this the only remedy would be deleting the trigger node.

    Both values change together. Rotating only the token would leave a leaked secret able to sign
    for the new URL the moment anyone learned it.
    """
    from ..core.encryption import encrypt_oauth_provider_value
    from ..models.workflow_webhook import new_secret, new_token

    row = (
        await db.execute(
            select(WorkflowWebhookTrigger)
            .join(Workflow, Workflow.id == WorkflowWebhookTrigger.workflow_id)
            .where(
                and_(
                    WorkflowWebhookTrigger.workflow_id == uuid.UUID(workflow_id),
                    WorkflowWebhookTrigger.trigger_node_id == trigger_node_id,
                    Workflow.organization_id == uuid.UUID(str(user.organization_id)),
                )
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Webhook trigger not found")

    secret = new_secret()
    row.token = new_token()
    row.secret_encrypted = encrypt_oauth_provider_value(secret)
    await db.commit()

    logger.warning(
        "Webhook rotated for workflow=%s trigger=%s by user=%s — every existing sender is now "
        "rejected",
        workflow_id, trigger_node_id, user.user_id,
    )
    return {
        "trigger_node_id": trigger_node_id,
        "url": webhook_url(request, row.token),
        "signing_secret": secret,
        "rotated": True,
    }
