"""Execution runtime for Project endpoints — the external-facing request path.

Lifecycle (each step's failure mode is the caller's HTTP status):

    host -> project        404 unknown host          (app/services/projects/host_resolver.py)
    path -> endpoint       404 unknown endpoint
    origin / body size     403 / 413
    pre-auth IP limit      429                        Redis-counted, no DB row
    credential shape       401
    JWT verification       401  <-- FAIL-CLOSED BOUNDARY; no side effects, no DB row
    per-subject limit      429
    external-user upsert   500
    idempotency replay     200 replay / 409 conflict
    resource limits        403 / 429            <-- first DB row is written here
    dispatch               200 / 422 / 504 / 502
    terminal log write     durable (it IS the idempotency record)

Pre-authentication rejections are deliberately never inserted, so unauthenticated
internet traffic cannot drive Postgres writes.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Optional

from jsonschema import Draft202012Validator, FormatChecker
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.project import (
    MAX_OUTPUT_BYTES,
    MAX_REQUEST_BYTES,
    Project,
    ProjectEndpoint,
    ProjectExternalUser,
    ProjectRequestLog,
)
from app.models.workflow import Workflow
from app.models.workflow_deployment import WorkflowDeployment
from app.services.projects.execution import ProjectExecutionContext
from app.services.projects.verifier import VerifiedSubject
from app.services.workflow_executor_service import flatten_deployment_input

logger = logging.getLogger(__name__)

IDEMPOTENCY_TTL_HOURS = 24
# Salted + versioned so a raw client key is never stored and the scheme can be
# rotated, mirroring the MCP gateway.
_IDEMPOTENCY_SALT = b"project-idempotency:v1\x00"


class ProjectRuntimeError(Exception):
    """Expected runtime rejection with a stable machine code."""

    def __init__(self, message: str, code: str, status_code: int = 400, retryable: bool = False):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.retryable = retryable


@dataclass(frozen=True, slots=True)
class ReplayHit:
    """A prior terminal response for the same idempotency key."""

    payload: dict[str, Any]
    status_code: int = 200


def hash_idempotency_key(value: str) -> str:
    return hashlib.sha256(_IDEMPOTENCY_SALT + value.encode()).hexdigest()


def canonical_body_hash(body: Any) -> str:
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode()).hexdigest()


def hash_client_ip(ip: Optional[str]) -> Optional[str]:
    """Store a hash, never the raw address — this table is end-user PII."""
    if not ip:
        return None
    return hashlib.sha256(f"project-ip:v1:{ip}".encode()).hexdigest()


async def resolve_endpoint(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    project_id: uuid.UUID,
    name: str,
) -> ProjectEndpoint:
    endpoint = (
        await db.execute(
            select(ProjectEndpoint).where(
                ProjectEndpoint.organization_id == organization_id,
                ProjectEndpoint.project_id == project_id,
                ProjectEndpoint.name == name.lower(),
                ProjectEndpoint.deleted_at.is_(None),
                ProjectEndpoint.is_enabled.is_(True),
            )
        )
    ).scalar_one_or_none()
    if endpoint is None:
        raise ProjectRuntimeError("Endpoint not found", code="endpoint_not_found", status_code=404)
    return endpoint


async def upsert_external_user(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    project_id: uuid.UUID,
    provider: str,
    subject: VerifiedSubject,
) -> uuid.UUID:
    """Record/refresh the verified end-user.

    Idempotent by construction: a concurrent first-sight race resolves through
    ON CONFLICT rather than raising. External users NEVER enter the ``users``
    table and never receive an organization membership — that would grant them
    the whole product.
    """
    now = datetime.now(UTC)
    statement = (
        pg_insert(ProjectExternalUser)
        .values(
            id=uuid.uuid4(),
            organization_id=organization_id,
            project_id=project_id,
            subject=subject.subject,
            provider=provider,
            email=subject.email,
            display_name=subject.display_name,
            claims_digest=dict(subject.claims_digest or {}),
            first_seen_at=now,
            last_seen_at=now,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_update(
            index_elements=["project_id", "subject"],
            set_={
                "last_seen_at": now,
                "updated_at": now,
                "email": subject.email,
                "display_name": subject.display_name,
                "claims_digest": dict(subject.claims_digest or {}),
            },
        )
        .returning(ProjectExternalUser.id)
    )
    external_user_id = (await db.execute(statement)).scalar_one()
    await db.commit()
    return external_user_id


async def find_replay(
    db: AsyncSession,
    *,
    endpoint_id: uuid.UUID,
    external_user_id: uuid.UUID,
    idempotency_key_hash: str,
    canonical_hash: str,
) -> Optional[ReplayHit]:
    """Five-way idempotency disposition, mirroring the MCP gateway.

    expired -> None (a fresh attempt), terminal+same body -> replay,
    terminal+different body -> conflict, still running -> in-progress.
    """
    row = (
        await db.execute(
            select(ProjectRequestLog).where(
                ProjectRequestLog.endpoint_id == endpoint_id,
                ProjectRequestLog.external_user_id == external_user_id,
                ProjectRequestLog.idempotency_key_hash == idempotency_key_hash,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        return None

    now = datetime.now(UTC)
    expires_at = row.idempotency_expires_at
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at is not None and expires_at <= now:
        # Expired: free the key so a retry is a fresh request.
        await db.delete(row)
        await db.commit()
        return None

    if row.canonical_request_hash != canonical_hash:
        raise ProjectRuntimeError(
            "This idempotency key was already used with a different request body",
            code="idempotency_conflict",
            status_code=409,
        )

    if row.status == "running":
        lease_expires = row.lease_expires_at
        if lease_expires is not None and lease_expires.tzinfo is None:
            lease_expires = lease_expires.replace(tzinfo=UTC)
        if lease_expires is None or lease_expires > now:
            raise ProjectRuntimeError(
                "A request with this idempotency key is still running",
                code="request_in_progress",
                status_code=409,
                retryable=True,
            )
        # The lease expired: the worker died mid-flight and the true outcome is
        # unknown. Terminalize rather than silently re-running a billed call.
        row.status = "indeterminate"
        row.error_code = "lease_expired"
        row.completed_at = now
        await db.commit()
        raise ProjectRuntimeError(
            "The previous attempt with this idempotency key did not complete",
            code="indeterminate",
            status_code=409,
            retryable=True,
        )

    if row.replay_response is not None:
        return ReplayHit(payload=row.replay_response)
    return ReplayHit(payload={"status": row.status})


async def open_request_log(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    project_id: uuid.UUID,
    endpoint_id: uuid.UUID,
    external_user_id: uuid.UUID,
    correlation_id: uuid.UUID,
    request_path: str,
    http_method: str,
    request_body: Any,
    request_bytes: int,
    source_ip: Optional[str],
    user_agent: Optional[str],
    idempotency_key_hash: Optional[str],
    canonical_hash: Optional[str],
    timeout_seconds: int,
) -> ProjectRequestLog:
    """Insert the durable request record and take its lease.

    This is the FIRST database write of the request: everything before it is
    pre-authentication and stays in Redis.
    """
    now = datetime.now(UTC)
    row = ProjectRequestLog(
        organization_id=organization_id,
        project_id=project_id,
        endpoint_id=endpoint_id,
        external_user_id=external_user_id,
        correlation_id=correlation_id,
        http_method=http_method,
        request_path=request_path[:512],
        request_sha256=canonical_body_hash(request_body),
        request_bytes=min(request_bytes, MAX_REQUEST_BYTES),
        source_ip_hash=hash_client_ip(source_ip),
        user_agent=(user_agent or None) and user_agent[:512],
        status="running",
        idempotency_key_hash=idempotency_key_hash,
        canonical_request_hash=canonical_hash,
        idempotency_expires_at=(
            now.replace(microsecond=0) + timedelta(hours=IDEMPOTENCY_TTL_HOURS)
            if idempotency_key_hash
            else None
        ),
        lease_owner=str(correlation_id),
        lease_expires_at=now + timedelta(seconds=timeout_seconds + 30),
        started_at=now,
    )
    db.add(row)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        # Lost an idempotency race with a concurrent identical request.
        raise ProjectRuntimeError(
            "A request with this idempotency key is already in flight",
            code="request_in_progress",
            status_code=409,
            retryable=True,
        ) from exc
    await db.refresh(row)
    return row


async def close_request_log(
    db: AsyncSession,
    *,
    request_log_id: uuid.UUID,
    organization_id: uuid.UUID,
    status: str,
    response_payload: Optional[dict[str, Any]] = None,
    error_code: Optional[str] = None,
    retryable: Optional[bool] = None,
    workflow_run_id: Optional[str] = None,
    accepted_workflow_id: Optional[uuid.UUID] = None,
    accepted_deployment_id: Optional[uuid.UUID] = None,
) -> None:
    """Write the terminal record. Durable, NOT best-effort.

    A lost terminal write means a retry finds no replay row and re-executes a
    billed workflow, so this must not be swallowed.
    """
    row = (
        await db.execute(
            select(ProjectRequestLog).where(
                ProjectRequestLog.id == request_log_id,
                ProjectRequestLog.organization_id == organization_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        logger.error(
            "Project request log vanished before terminal write",
            extra={"request_log_id": str(request_log_id)},
        )
        return

    payload = response_payload
    if payload is not None:
        encoded = json.dumps(payload, default=str).encode()
        if len(encoded) > MAX_OUTPUT_BYTES:
            payload = None
            status = "failed" if status == "succeeded" else status
            error_code = error_code or "output_too_large"
        else:
            row.output_bytes = len(encoded)

    row.status = status
    row.replay_response = payload
    row.error_code = error_code
    row.retryable = retryable
    row.workflow_run_id = workflow_run_id
    row.accepted_workflow_id = accepted_workflow_id
    row.accepted_deployment_id = accepted_deployment_id
    row.completed_at = datetime.now(UTC)
    row.lease_expires_at = None
    await db.commit()


def narrow_to_input_parameters(
    schema: Optional[dict[str, Any]], workflow_schema: dict[str, Any]
) -> Optional[dict[str, Any]]:
    """Drop node-output channels from a workflow's published input contract.

    ``derive_workflow_input_schema`` maps EVERY state field to a property,
    because ModuleX state channels serve double duty: some are request
    parameters, and one per node holds that node's output (the engine writes
    them keyed by node id — workflow_engine.py:2964). Combined with
    ``additionalProperties: false``, advertising the output channels lets a
    caller pre-seed a node's result before the node has run.

    For MCP that is bounded — callers are the organization's own service
    principals. A Project endpoint is called by the customer's arbitrary
    end-users, so the contract is narrowed here instead. Deliberately NOT fixed
    inside derive_workflow_input_schema: that function's output is hashed into
    ``schema_sha256`` for every published MCP tool, and changing it would
    invalidate live published interfaces.
    """
    if not schema or not isinstance(schema.get("properties"), dict):
        return schema

    node_ids = {
        str(node.get("id"))
        for node in (workflow_schema.get("nodes") or [])
        if isinstance(node, dict) and node.get("id")
    }
    if not node_ids:
        return schema

    properties = {
        name: definition
        for name, definition in schema["properties"].items()
        if name not in node_ids
    }
    if len(properties) == len(schema["properties"]):
        return schema

    narrowed = dict(schema)
    narrowed["properties"] = properties
    if isinstance(schema.get("required"), list):
        still_required = [name for name in schema["required"] if name in properties]
        if still_required:
            narrowed["required"] = still_required
        else:
            narrowed.pop("required", None)
    return narrowed


@dataclass(frozen=True, slots=True)
class WorkflowSnapshot:
    workflow_id: uuid.UUID
    deployment_id: uuid.UUID
    workflow_schema: dict[str, Any]
    default_input: dict[str, Any]
    config: dict[str, Any]
    input_schema: Optional[dict[str, Any]]


async def resolve_workflow_snapshot(
    db: AsyncSession, *, organization_id: uuid.UUID, endpoint: ProjectEndpoint
) -> WorkflowSnapshot:
    """Resolve what this endpoint actually runs, re-asserting tenancy."""
    return await resolve_binding_snapshot(
        db,
        organization_id=organization_id,
        workflow_id=endpoint.workflow_id,
        binding_mode=endpoint.binding_mode,
        pinned_deployment_id=endpoint.pinned_deployment_id,
        published_input_schema=endpoint.published_input_schema,
    )


async def resolve_binding_snapshot(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    workflow_id: Optional[uuid.UUID],
    binding_mode: Optional[str],
    pinned_deployment_id: Optional[uuid.UUID],
    # REQUIRED, not defaulted: this is the ENFORCED contract when a publication
    # step eventually writes it. A caller that forgot the kwarg would silently
    # fall back to deriving from the deployment — which can be wider than what
    # was published — with no type error to catch it.
    published_input_schema: Optional[dict[str, Any]],
) -> WorkflowSnapshot:
    """Resolve a workflow binding to its deployment and request contract.

    Takes the binding values rather than an endpoint row so the admin console can
    preview the contract for a binding that has not been saved yet (the create
    dialog has no endpoint_id). Same code path either way, so the preview cannot
    disagree with what the runtime will enforce.

    ``pinned`` uses the stored deployment; ``live`` follows
    ``Workflow.live_deployment_id``, which is how an admin proceeds without
    pinning anything. Org alignment is re-checked here even though composite FKs
    already guarantee it — this is the execution-time gate, and a workflow can be
    archived or undeployed between configuration and the call.
    """
    conditions = [
        Workflow.id == workflow_id,
        Workflow.organization_id == organization_id,
        WorkflowDeployment.organization_id == organization_id,
        WorkflowDeployment.workflow_id == Workflow.id,
    ]
    if binding_mode == "pinned":
        conditions.append(WorkflowDeployment.id == pinned_deployment_id)
    else:
        conditions.append(Workflow.live_deployment_id == WorkflowDeployment.id)

    row = (
        await db.execute(
            select(Workflow, WorkflowDeployment).join(
                WorkflowDeployment, WorkflowDeployment.workflow_id == Workflow.id
            ).where(*conditions).limit(1)
        )
    ).first()
    if row is None:
        raise ProjectRuntimeError(
            "This endpoint's workflow is not currently deployed",
            code="endpoint_unavailable",
            status_code=503,
            retryable=True,
        )
    workflow, deployment = row

    input_schema = published_input_schema
    if input_schema is None:
        # Not yet published: derive the contract from the immutable deployment
        # snapshot, exactly as MCP publication does.
        try:
            from app.services.mcp.publication import derive_workflow_input_schema

            input_schema = derive_workflow_input_schema(
                deployment.workflow_schema, deployment.input
            )
        except Exception:
            input_schema = None
    input_schema = narrow_to_input_parameters(input_schema, deployment.workflow_schema)

    return WorkflowSnapshot(
        workflow_id=workflow.id,
        deployment_id=deployment.id,
        workflow_schema=copy.deepcopy(deployment.workflow_schema),
        # Flattened here, not at the merge site: the caller's validated body must
        # override a RUNTIME scalar, never a storage envelope.
        default_input=flatten_deployment_input(copy.deepcopy(deployment.input)),
        config=copy.deepcopy(deployment.config or {}),
        input_schema=input_schema,
    )


def approval_node_names(workflow_schema: Optional[dict[str, Any]]) -> list[str]:
    """Nodes that would pause the run waiting for a human.

    A Project endpoint is unattended: the caller is one of the customer's own
    end-users, no ModuleX operator is watching, and the surface has no channel
    for an approval. A run reaching one of these can never finish — it
    terminates as ``interrupted``, the caller gets an error, the organization
    has already been charged, and a run row is left behind that nobody can
    resume.

    Reported, not blocked. Under ``live`` binding a workflow can gain an
    interrupt node long after the endpoint was created, so refusing at bind time
    would buy false confidence. Computed from the CURRENT binding, the warning
    stays true as the workflow changes.
    """
    if not isinstance(workflow_schema, dict):
        return []
    nodes = workflow_schema.get("nodes")
    if not isinstance(nodes, list):
        return []
    return [
        str(node.get("name") or node.get("id") or "interrupt")
        for node in nodes
        if isinstance(node, dict) and str(node.get("type") or "").lower() == "interrupt"
    ]


def validate_request_body(schema: Optional[dict[str, Any]], body: Any) -> dict[str, Any]:
    """Validate an untrusted end-user body against the published contract.

    Mirrors the MCP argument validator: size cap, default injection, then a
    Draft 2020-12 validation. The derived schema sets
    ``additionalProperties: false``, so a caller cannot smuggle extra state
    fields into a workflow.
    """
    if not isinstance(body, dict):
        raise ProjectRuntimeError(
            "Request body must be a JSON object", code="invalid_body", status_code=422
        )
    try:
        encoded = json.dumps(body, default=str).encode()
    except (TypeError, ValueError):
        raise ProjectRuntimeError(
            "Request body must be JSON-serializable", code="invalid_body", status_code=422
        )
    if len(encoded) > MAX_REQUEST_BYTES:
        raise ProjectRuntimeError(
            "Request body is too large", code="body_too_large", status_code=413
        )
    if not schema:
        return dict(body)

    result = dict(body)
    for field, definition in (schema.get("properties") or {}).items():
        if field not in result and isinstance(definition, dict) and "default" in definition:
            result[field] = definition["default"]

    errors = sorted(
        Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(result),
        key=lambda e: list(e.path),
    )
    if errors:
        first = errors[0]
        location = ".".join(str(part) for part in first.path) or "(root)"
        raise ProjectRuntimeError(
            f"Request does not match this endpoint's schema at {location}: {first.message}",
            code="invalid_arguments",
            status_code=422,
        )
    return result


def build_execution_context(
    *,
    resolved_organization_id: uuid.UUID,
    project: Project | Any,
    endpoint: ProjectEndpoint,
    external_user_id: uuid.UUID,
    external_subject: str,
    request_log: ProjectRequestLog,
) -> ProjectExecutionContext:
    return ProjectExecutionContext.build(
        organization_id=resolved_organization_id,
        project_id=endpoint.project_id,
        project_slug=getattr(project, "project_slug", None) or getattr(project, "slug", ""),
        endpoint_id=endpoint.id,
        endpoint_name=endpoint.name,
        endpoint_kind=endpoint.kind,
        external_user_id=external_user_id,
        external_subject=external_subject,
        request_log_id=request_log.id,
        correlation_id=request_log.correlation_id,
        deadline_seconds=endpoint.timeout_seconds,
    )
