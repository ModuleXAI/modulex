"""Trusted MCP tool execution gateway."""

from __future__ import annotations

import asyncio
import base64
import copy
import hashlib
import json
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Optional

from jsonschema import Draft202012Validator, FormatChecker
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import IntegrityError

from app.core.limit_errors import LimitExceeded
from app.core.database import AsyncSessionLocal
from app.models.mcp_publishing import McpInvocation, McpServer, McpWorkflowTool
from app.models.workflow import Workflow
from app.models.workflow_deployment import WorkflowDeployment
from app.models.workflow_run import WorkflowRun
from app.models.workflow_schemas import WorkflowDefinition
from app.services.workflow_compile import WorkflowNotRunnable, load_runnable_entry
from app.services.audit_service import AuditService
from app.services.knowledge import (
    KnowledgeBaseAccessDeniedError,
    KnowledgeBaseNotFoundError,
    KnowledgeBaseService,
    SearchAccessDeniedError,
    SearchService,
)
from app.services.storage.file_service import FileService, FileServiceError
from app.services.usage_gate import consume_sync_exec
from app.services.workflow_executor_service import (
    execute_workflow_awaitable,
    flatten_deployment_input,
)

from .auth import McpAuthenticatedPrincipal
from .identity import McpServiceIdentity
from .context import McpExecutionContext
from .limits import (
    MAX_ACTIVE_INVOCATIONS_PER_ORGANIZATION,
    MAX_ACTIVE_INVOCATIONS_PER_SERVER,
    MAX_TOOL_ARGUMENT_BYTES,
    MAX_TOOL_OUTPUT_BYTES,
)
from .reconciliation import mark_invocation_indeterminate
from .tool_catalog import McpCatalogError, McpToolCatalog, ResolvedMcpTool

logger = logging.getLogger(__name__)


class McpToolExecutionError(RuntimeError):
    def __init__(self, message: str, *, code: str = "tool_error", retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


def validate_tool_arguments(schema: dict, arguments: dict) -> dict:
    try:
        encoded = json.dumps(arguments, sort_keys=True, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise McpToolExecutionError("Tool arguments must be JSON serializable") from exc
    if len(encoded) > MAX_TOOL_ARGUMENT_BYTES:
        raise McpToolExecutionError("Tool arguments exceed the byte limit", code="arguments_too_large")
    result = copy.deepcopy(arguments)
    for name, property_schema in (schema.get("properties") or {}).items():
        if name not in result and "default" in property_schema:
            result[name] = copy.deepcopy(property_schema["default"])
    errors = sorted(
        Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(result),
        key=lambda error: list(error.absolute_path),
    )
    if errors:
        raise McpToolExecutionError("Tool arguments do not match the published schema", code="invalid_arguments")
    return result


def safe_file_metadata(value: dict) -> dict:
    return {
        "id": value.get("id"),
        "name": value.get("original_name"),
        "content_type": value.get("content_type"),
        "size_bytes": value.get("size"),
        "content_version": value.get("content_version"),
        "folder_id": value.get("folder_id"),
        "uploaded_at": value.get("uploaded_at"),
        "updated_at": value.get("updated_at"),
    }


def safe_knowledge_metadata(value: dict) -> dict:
    return {
        key: value.get(key)
        for key in (
            "id",
            "name",
            "description",
            "status",
            "document_count",
            "total_chunks",
            "created_at",
            "updated_at",
        )
        if key in value
    }


def bounded_call_result(payload: dict, *, is_error: bool = False) -> dict:
    try:
        text = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise McpToolExecutionError("Tool output is not JSON serializable", code="invalid_output") from exc
    result = {"content": [{"type": "text", "text": text}], "isError": is_error}
    if _persisted_json_bytes(result) > MAX_TOOL_OUTPUT_BYTES:
        raise McpToolExecutionError("Tool output exceeds the byte limit", code="output_too_large")
    return result


def _persisted_json_bytes(value: dict) -> int:
    """Measure the JSON representation persisted in the invocation JSONB replay column."""
    return len(
        json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    )


def _error_result(code: str, *, retryable: bool) -> dict:
    return bounded_call_result(
        {"error": {"code": code, "retryable": retryable}}, is_error=True
    )


def _cursor_offset(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        value = int(base64.b64decode(padded, altchars=b"-_", validate=True).decode("ascii"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise McpToolExecutionError("Invalid pagination cursor", code="invalid_arguments") from exc
    if value < 0 or value > 1_000_000:
        raise McpToolExecutionError("Invalid pagination cursor", code="invalid_arguments")
    return value


def _offset_cursor(offset: int) -> str:
    return base64.urlsafe_b64encode(str(offset).encode("ascii")).decode("ascii").rstrip("=")


def _request_hash(name: str, arguments: dict) -> tuple[str, int]:
    raw = json.dumps(
        {"name": name, "arguments": arguments},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest(), len(raw)


def _idempotency_hash(value: str | None) -> str | None:
    if value is None:
        return None
    return hashlib.sha256(b"mcp-idempotency:v1\x00" + value.encode("utf-8")).hexdigest()


def _idempotency_disposition(
    existing: McpInvocation,
    *,
    request_sha256: str,
    now: datetime,
) -> tuple[str, dict | None]:
    expires_at = existing.idempotency_expires_at
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at is not None and expires_at <= now:
        return "expired", None
    if existing.canonical_request_hash != request_sha256:
        raise McpToolExecutionError(
            "Idempotency key was already used for a different request",
            code="idempotency_conflict",
        )
    if existing.replay_response is not None:
        return "replay", existing.replay_response
    if existing.status in {"accepted", "running"}:
        lease_expires_at = existing.lease_expires_at
        if lease_expires_at is not None and lease_expires_at.tzinfo is None:
            lease_expires_at = lease_expires_at.replace(tzinfo=UTC)
        if lease_expires_at is not None and lease_expires_at <= now:
            return "indeterminate", _error_result(
                "prior_invocation_indeterminate", retryable=True
            )
        raise McpToolExecutionError(
            "An invocation with this idempotency key is already in progress",
            code="invocation_in_progress",
            retryable=True,
        )
    return "replay", _error_result(
        existing.error_code or "prior_invocation_failed",
        retryable=bool(existing.retryable),
    )


async def _existing_invocation(
    db,
    principal: McpAuthenticatedPrincipal,
    tool: ResolvedMcpTool,
    idempotency_hash: str,
) -> McpInvocation | None:
    credential_column = (
        McpInvocation.mcp_key_id
        if principal.authentication_method == "server_key"
        else McpInvocation.mcp_oauth_grant_id
    )
    tool_column = (
        McpInvocation.workflow_tool_id
        if tool.kind == "workflow"
        else McpInvocation.builtin_tool_id
    )
    return (
        await db.execute(
            select(McpInvocation).where(
                McpInvocation.server_id == principal.server_id,
                credential_column == principal.credential_id,
                tool_column == tool.id,
                McpInvocation.idempotency_key_hash == idempotency_hash,
            ).with_for_update()
        )
    ).scalar_one_or_none()


async def _invocation_capacity_available(
    db,
    *,
    principal: McpAuthenticatedPrincipal,
    now: datetime,
) -> bool:
    """Serialize short admission checks and bound active calls across API replicas."""
    await db.execute(text("SET LOCAL lock_timeout = '1s'"))
    for scope in (
        f"mcp-invocation-org:{principal.organization_id}",
        f"mcp-invocation-server:{principal.server_id}",
    ):
        await db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:scope, 0))"),
            {"scope": scope},
        )

    active = (
        McpInvocation.status.in_(("accepted", "running")),
        or_(McpInvocation.lease_expires_at.is_(None), McpInvocation.lease_expires_at > now),
    )
    organization_count = (
        await db.execute(
            select(func.count())
            .select_from(McpInvocation)
            .where(McpInvocation.organization_id == principal.organization_id, *active)
        )
    ).scalar_one()
    if organization_count >= MAX_ACTIVE_INVOCATIONS_PER_ORGANIZATION:
        return False
    server_count = (
        await db.execute(
            select(func.count())
            .select_from(McpInvocation)
            .where(McpInvocation.server_id == principal.server_id, *active)
        )
    ).scalar_one()
    return server_count < MAX_ACTIVE_INVOCATIONS_PER_SERVER


async def _claim_invocation(
    *,
    principal: McpAuthenticatedPrincipal,
    tool: ResolvedMcpTool,
    arguments: dict,
    idempotency_key: str | None,
    correlation_id: uuid.UUID,
) -> tuple[McpInvocation, dict | None]:
    request_sha256, request_bytes = _request_hash(tool.name, arguments)
    idem_hash = _idempotency_hash(idempotency_key)
    async with AsyncSessionLocal() as db:
        await db.execute(text("SET LOCAL lock_timeout = '1s'"))
        now = datetime.now(UTC)
        if idem_hash:
            existing = await _existing_invocation(db, principal, tool, idem_hash)
            if existing is not None:
                disposition, replay = _idempotency_disposition(
                    existing, request_sha256=request_sha256, now=now
                )
                if disposition == "expired":
                    existing.idempotency_key_hash = None
                    existing.canonical_request_hash = None
                    existing.idempotency_expires_at = None
                    await db.commit()
                elif disposition == "indeterminate":
                    await mark_invocation_indeterminate(
                        db, existing, now=now, replay=replay
                    )
                    await db.commit()
                    return existing, replay
                else:
                    return existing, replay

        capacity_available = await _invocation_capacity_available(
            db,
            principal=principal,
            now=now,
        )
        rejection = (
            None
            if capacity_available
            else _error_result("concurrency_limited", retryable=True)
        )
        invocation = McpInvocation(
            id=uuid.uuid4(),
            organization_id=principal.organization_id,
            server_id=principal.server_id,
            mcp_service_principal_id=principal.service_principal_id,
            workflow_tool_id=tool.id if tool.kind == "workflow" else None,
            builtin_tool_id=tool.id if tool.kind == "builtin" else None,
            authentication_method=principal.authentication_method,
            mcp_key_id=(
                principal.credential_id
                if principal.authentication_method == "server_key"
                else None
            ),
            mcp_oauth_grant_id=(
                principal.credential_id if principal.authentication_method == "oauth" else None
            ),
            actor_type=principal.actor_type,
            actor_user_id=principal.actor_user_id,
            correlation_id=correlation_id,
            accepted_workflow_id=(tool.workflow_id if tool.kind == "workflow" else None),
            accepted_deployment_id=(tool.deployment_id if tool.kind == "workflow" else None),
            status="running" if capacity_available else "rejected",
            request_sha256=request_sha256,
            request_bytes=request_bytes,
            idempotency_key_hash=idem_hash,
            canonical_request_hash=request_sha256 if idem_hash else None,
            idempotency_expires_at=(
                now.replace(microsecond=0) + timedelta(hours=24)
                if idem_hash
                else None
            ),
            lease_owner=str(correlation_id) if capacity_available else None,
            lease_expires_at=(
                now + timedelta(seconds=tool.timeout_seconds + 30)
                if capacity_available
                else None
            ),
            output_bytes=(
                _persisted_json_bytes(rejection)
                if rejection is not None
                else None
            ),
            error_code="concurrency_limited" if rejection is not None else None,
            retryable=True if rejection is not None else None,
            replay_response=rejection,
            started_at=now,
            completed_at=now if rejection is not None else None,
        )
        db.add(invocation)
        if rejection is not None:
            await db.flush()
            await AuditService(db).log_mcp_event(
                organization_id=principal.organization_id,
                operation="MCP_INVOCATION",
                actor_id=principal.actor_user_id,
                target_id=invocation.id,
                message="MCP tool invocation rejected",
                metadata={
                    "tool_name": tool.name,
                    "status": "rejected",
                    "error_code": "concurrency_limited",
                },
                mcp_invocation_id=invocation.id,
                mcp_server_id=principal.server_id,
                mcp_service_principal_id=principal.service_principal_id,
                mcp_tool_id=tool.id,
                mcp_key_id=(
                    principal.credential_id
                    if principal.authentication_method == "server_key"
                    else None
                ),
                mcp_oauth_grant_id=(
                    principal.credential_id
                    if principal.authentication_method == "oauth"
                    else None
                ),
                correlation_id=correlation_id,
            )
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            if not idem_hash:
                raise
            # ROLLBACK clears transaction-local settings. Reapply the bound before
            # locking the winning concurrent row so a retry cannot wait indefinitely.
            await db.execute(text("SET LOCAL lock_timeout = '1s'"))
            existing = await _existing_invocation(db, principal, tool, idem_hash)
            if existing is None:
                raise McpToolExecutionError(
                    "Idempotency key conflict", code="idempotency_conflict"
                ) from None
            _disposition, replay = _idempotency_disposition(
                existing, request_sha256=request_sha256, now=datetime.now(UTC)
            )
            return existing, replay
        return invocation, rejection


async def _finish_invocation(
    context: McpExecutionContext,
    *,
    status: str,
    result: dict | None,
    error_code: str | None,
    retryable: bool | None,
) -> None:
    async with AsyncSessionLocal() as db:
        invocation = (
            await db.execute(
                select(McpInvocation).where(
                    McpInvocation.id == context.invocation_id,
                    McpInvocation.server_id == context.server_id,
                    McpInvocation.organization_id == context.organization_id,
                )
            )
        ).scalar_one_or_none()
        if invocation is None:
            return
        encoded_size = _persisted_json_bytes(result) if result else 0
        if encoded_size > MAX_TOOL_OUTPUT_BYTES:
            result = _error_result("output_too_large", retryable=False)
            encoded_size = _persisted_json_bytes(result)
            status = "failed"
            error_code = "output_too_large"
            retryable = False
        invocation.status = status
        invocation.output_bytes = encoded_size
        invocation.error_code = error_code
        invocation.retryable = retryable
        invocation.replay_response = result
        invocation.completed_at = datetime.now(UTC)
        if invocation.workflow_tool_id is not None:
            invocation.workflow_run_id = (
                await db.execute(
                    select(WorkflowRun.id).where(
                        WorkflowRun.mcp_invocation_id == context.invocation_id,
                        WorkflowRun.organization_id == context.organization_id,
                    )
                )
            ).scalar_one_or_none()
        identity = McpServiceIdentity.from_context(context)
        await AuditService(db).log_mcp_event(
            organization_id=context.organization_id,
            operation="MCP_INVOCATION",
            actor_id=context.actor_user_id,
            target_id=context.invocation_id,
            message=f"MCP tool invocation {status}",
            metadata={
                "tool_name": context.tool_name,
                "status": status,
                "error_code": error_code,
                "output_bytes": encoded_size,
            },
            **identity.persistence_values(),
        )
        await db.commit()


async def _execute_builtin(
    tool: ResolvedMcpTool,
    arguments: dict,
    context: McpExecutionContext,
) -> dict:
    organization_id = str(context.organization_id)
    if tool.name == "files_list":
        offset = _cursor_offset(arguments.get("cursor"))
        limit = arguments.get("limit", 50)
        folder_id = uuid.UUID(arguments["folder_id"]) if arguments.get("folder_id") else None
        async with AsyncSessionLocal() as db:
            page = await FileService(db).list_files(
                organization_id,
                folder_id=folder_id,
                root_only=folder_id is None,
                limit=limit,
                offset=offset,
            )
        return {
            "items": [safe_file_metadata(item) for item in page["items"]],
            "next_cursor": _offset_cursor(offset + limit)
            if offset + limit < page["total"]
            else None,
            "total": page["total"],
        }

    if tool.name == "files_get_content":
        file_id = uuid.UUID(arguments["file_id"])
        max_characters = arguments.get("max_characters", 100_000)
        async with AsyncSessionLocal() as db:
            service = FileService(db)
            metadata = await service.get_file(organization_id=organization_id, file_id=file_id)
            content = await service.read_text_content(
                organization_id=organization_id,
                file_id=file_id,
                max_bytes=min(max_characters * 4, 400_000),
            )
        return {
            "file": safe_file_metadata(metadata),
            "content": content[:max_characters],
            "truncated": len(content) > max_characters,
        }

    if tool.name == "files_write_text":
        folder_id = uuid.UUID(arguments["folder_id"]) if arguments.get("folder_id") else None
        async with AsyncSessionLocal() as db:
            value = await FileService(db).create_text_file(
                organization_id=organization_id,
                user_id=None,
                name=arguments["file_name"],
                content=arguments["content"],
                folder_id=folder_id,
            )
        return {"file": safe_file_metadata(value)}

    if tool.name == "files_append_text":
        async with AsyncSessionLocal() as db:
            value = await FileService(db).append_text_content(
                organization_id=organization_id,
                file_id=uuid.UUID(arguments["file_id"]),
                content=arguments["content"],
                expected_content_version=arguments.get("expected_content_version"),
            )
        return {"file": safe_file_metadata(value)}

    if tool.name == "knowledge_list":
        offset = _cursor_offset(arguments.get("cursor"))
        limit = arguments.get("limit", 50)
        async with AsyncSessionLocal() as db:
            values = await KnowledgeBaseService(db).list_knowledge_bases(
                organization_id, status="active", limit=limit + 1, offset=offset
            )
        has_more = len(values) > limit
        return {
            "items": [safe_knowledge_metadata(value) for value in values[:limit]],
            "next_cursor": _offset_cursor(offset + limit) if has_more else None,
        }

    if tool.name == "knowledge_search":
        knowledge_base_id = uuid.UUID(arguments["knowledge_base_id"])
        async with AsyncSessionLocal() as db:
            # Verify tenant access before searching.
            await KnowledgeBaseService(db).get_knowledge_base(
                knowledge_base_id, organization_id, include_stats=False
            )
            service = SearchService(db)
            result = await service.search(
                knowledge_base_id=knowledge_base_id,
                organization_id=organization_id,
                query=arguments["query"],
                top_k=arguments.get("result_count", 5),
                include_content=True,
                include_metadata=False,
            )
        remaining = arguments.get("max_context_characters", 20_000)
        matches = []
        for match in result.get("matches", []):
            content = str(match.get("content") or "")[:remaining]
            remaining -= len(content)
            matches.append(
                {
                    "chunk_id": match.get("chunk_id"),
                    "document_id": match.get("document_id"),
                    "source": match.get("document_filename"),
                    "chunk_index": match.get("chunk_index"),
                    "score": match.get("score"),
                    "content": content,
                }
            )
            if remaining <= 0:
                break
        return {
            "knowledge_base_id": str(knowledge_base_id),
            "matches": matches,
            "result_count": len(matches),
            "truncated": len(matches) < len(result.get("matches", [])),
        }

    if tool.name == "workflows_list_available":
        offset = _cursor_offset(arguments.get("cursor"))
        limit = arguments.get("limit", 50)
        async with AsyncSessionLocal() as db:
            rows = (
                await db.execute(
                    select(McpWorkflowTool, Workflow)
                    .join(
                        McpServer,
                        (McpServer.id == McpWorkflowTool.server_id)
                        & (McpServer.organization_id == McpWorkflowTool.organization_id),
                    )
                    .join(
                        Workflow,
                        (Workflow.id == McpWorkflowTool.workflow_id)
                        & (Workflow.organization_id == McpWorkflowTool.organization_id),
                    )
                    .join(
                        WorkflowDeployment,
                        (WorkflowDeployment.id == McpWorkflowTool.source_deployment_id)
                        & (WorkflowDeployment.workflow_id == McpWorkflowTool.workflow_id)
                        & (
                            WorkflowDeployment.organization_id
                            == McpWorkflowTool.organization_id
                        ),
                    )
                    .where(
                        McpWorkflowTool.server_id == context.server_id,
                        McpWorkflowTool.organization_id == context.organization_id,
                        McpWorkflowTool.management_mode == McpServer.workflow_scope,
                        McpWorkflowTool.archived_at.is_(None),
                        McpWorkflowTool.deleted_at.is_(None),
                        McpWorkflowTool.sync_status == "current",
                        McpWorkflowTool.published_input_schema.is_not(None),
                        McpWorkflowTool.schema_sha256.is_not(None),
                        McpServer.revoked_at.is_(None),
                        McpServer.deleted_at.is_(None),
                        McpServer.access_mode == "private",
                        Workflow.live_deployment_id == McpWorkflowTool.source_deployment_id,
                        Workflow.status != "archived",
                    )
                    .order_by(McpWorkflowTool.external_name, McpWorkflowTool.id)
                    .offset(offset)
                    .limit(limit + 1)
                )
            ).all()
        has_more = len(rows) > limit
        return {
            "items": [
                {
                    "tool_name": mapping.external_name,
                    "description": mapping.published_description,
                    "workflow_name": workflow.name,
                }
                for mapping, workflow in rows[:limit]
            ],
            "next_cursor": _offset_cursor(offset + limit) if has_more else None,
        }
    raise McpToolExecutionError("Built-in MCP tool is unavailable", code="tool_unavailable")


@dataclass(frozen=True, slots=True)
class _ResolvedWorkflowSnapshot:
    workflow_def: WorkflowDefinition
    default_input: dict
    config: dict
    # Which trigger the snapshot resolved to, so the run row can say how it started. Carried here
    # rather than re-derived at the call site: the resolution happens once, inside the gate.
    trigger_node_id: Optional[str] = None


async def _resolve_workflow_snapshot(
    tool: ResolvedMcpTool,
    context: McpExecutionContext,
) -> _ResolvedWorkflowSnapshot:
    """Revalidate the complete tenant/deployment chain immediately before admission."""
    if tool.workflow_id is None or tool.deployment_id is None:
        raise McpToolExecutionError("Workflow tool is incomplete", code="tool_unavailable")
    async with AsyncSessionLocal() as db:
        row = (
            await db.execute(
                select(McpWorkflowTool, Workflow, WorkflowDeployment)
                .join(
                    McpServer,
                    (McpServer.id == McpWorkflowTool.server_id)
                    & (McpServer.organization_id == McpWorkflowTool.organization_id),
                )
                .join(
                    Workflow,
                    (Workflow.id == McpWorkflowTool.workflow_id)
                    & (Workflow.organization_id == McpWorkflowTool.organization_id),
                )
                .join(
                    WorkflowDeployment,
                    (WorkflowDeployment.id == McpWorkflowTool.source_deployment_id)
                    & (WorkflowDeployment.workflow_id == McpWorkflowTool.workflow_id)
                    & (
                        WorkflowDeployment.organization_id
                        == McpWorkflowTool.organization_id
                    ),
                )
                .where(
                    McpWorkflowTool.id == context.tool_id,
                    McpWorkflowTool.id == tool.id,
                    McpWorkflowTool.server_id == context.server_id,
                    McpWorkflowTool.organization_id == context.organization_id,
                    McpWorkflowTool.workflow_id == tool.workflow_id,
                    McpWorkflowTool.source_deployment_id == tool.deployment_id,
                    McpWorkflowTool.management_mode == McpServer.workflow_scope,
                    McpWorkflowTool.archived_at.is_(None),
                    McpWorkflowTool.deleted_at.is_(None),
                    McpWorkflowTool.sync_status == "current",
                    McpWorkflowTool.published_input_schema.is_not(None),
                    McpWorkflowTool.schema_sha256.is_not(None),
                    McpServer.revoked_at.is_(None),
                    McpServer.deleted_at.is_(None),
                    McpServer.access_mode == "private",
                    Workflow.status != "archived",
                    Workflow.live_deployment_id == WorkflowDeployment.id,
                )
            )
        ).one_or_none()
    if row is None:
        raise McpToolExecutionError(
            "Published workflow is no longer executable", code="tool_unavailable"
        )
    _mapping, _workflow, deployment = row
    try:
        workflow_def, fired_trigger_id = load_runnable_entry(
            copy.deepcopy(deployment.workflow_schema)
        )
    except WorkflowNotRunnable as exc:
        # The caller is an external MCP client with no authority to fix the workflow and no
        # business knowing its internals, so the public message stays opaque — but the operator
        # needs the node name, and until now nobody recorded it anywhere.
        logger.warning("MCP tool %s has an uncompilable snapshot: %s", _mapping.tool_name, exc.summary())
        raise McpToolExecutionError(
            "Published workflow snapshot is invalid", code="tool_unavailable"
        ) from exc
    except Exception as exc:
        raise McpToolExecutionError(
            "Published workflow snapshot is invalid", code="tool_unavailable"
        ) from exc
    return _ResolvedWorkflowSnapshot(
        workflow_def=workflow_def,
        # Flattened here, not at the merge site: the caller's tool arguments must
        # override a RUNTIME scalar, never a storage envelope.
        default_input=flatten_deployment_input(copy.deepcopy(deployment.input)),
        config=copy.deepcopy(deployment.config or {}),
        trigger_node_id=fired_trigger_id,
    )


async def _execute_workflow(
    tool: ResolvedMcpTool,
    arguments: dict,
    context: McpExecutionContext,
) -> dict:
    snapshot = await _resolve_workflow_snapshot(tool, context)
    identity = McpServiceIdentity.from_context(context)
    run_id = f"mcp_{context.invocation_id.hex}"
    thread_id = run_id
    await consume_sync_exec(
        organization_id=str(context.organization_id),
        user_id=None,
        request_identity=identity,
    )

    raw_recursion_limit = snapshot.config.get(
        "recursion_limit", snapshot.workflow_def.config.recursion_limit
    )
    try:
        recursion_limit = min(max(int(raw_recursion_limit), 1), 1_000)
    except (TypeError, ValueError):
        recursion_limit = min(
            max(int(snapshot.workflow_def.config.recursion_limit), 1), 1_000
        )
    config = {
        "configurable": {"thread_id": thread_id},
        "recursion_limit": recursion_limit,
    }
    remaining_seconds = max(
        1,
        min(
            tool.timeout_seconds,
            int((context.deadline_at - datetime.now(UTC)).total_seconds()),
        ),
    )

    outcome = await execute_workflow_awaitable(
        workflow_def=snapshot.workflow_def,
        input_data={**snapshot.default_input, **arguments},
        config=config,
        run_id=run_id,
        thread_id=thread_id,
        workflow_id=tool.workflow_id,
        deployment_id=tool.deployment_id,
        db_session_maker=AsyncSessionLocal,
        execution_context=context,
        timeout=remaining_seconds,
        trigger_node_id=snapshot.trigger_node_id,
    )
    if outcome.status != "succeeded":
        raise McpToolExecutionError(
            "Workflow did not produce a terminal result",
            code="workflow_interrupted" if outcome.status == "interrupted" else "workflow_failed",
        )
    return {
        "run_id": run_id,
        "status": outcome.status,
        "final_node": outcome.final_node,
        "output": outcome.output,
    }


class McpExecutionGateway:
    """Dispatch explicit capabilities; concrete service adapters are defined in this module."""

    async def call_tool(
        self,
        *,
        principal: McpAuthenticatedPrincipal,
        name: str,
        arguments: dict,
        idempotency_key: str | None,
        correlation_id: uuid.UUID,
    ) -> dict:
        try:
            tool = await McpToolCatalog().resolve_tool(principal, name=name)
        except McpCatalogError:
            logger.info(
                "Inbound MCP tool resolution rejected",
                extra={
                    "mcp_server_id": str(principal.server_id),
                    "mcp_tool_name": name,
                    "correlation_id": str(correlation_id),
                },
            )
            return _error_result("tool_unavailable", retryable=False)

        invocation = None
        context = None
        try:
            invocation, replay = await _claim_invocation(
                principal=principal,
                tool=tool,
                arguments=arguments,
                idempotency_key=idempotency_key,
                correlation_id=correlation_id,
            )
            if replay is not None:
                return replay
            context = McpExecutionContext.from_principal(
                principal,
                tool_id=tool.id,
                tool_name=tool.name,
                invocation_id=invocation.id,
                correlation_id=correlation_id,
                deadline_seconds=tool.timeout_seconds,
            )
            validated = validate_tool_arguments(tool.input_schema, arguments)
            async with asyncio.timeout(tool.timeout_seconds):
                if tool.kind == "builtin":
                    payload = await _execute_builtin(tool, validated, context)
                else:
                    payload = await _execute_workflow(tool, validated, context)
            result = bounded_call_result(payload)
            await _finish_invocation(
                context, status="succeeded", result=result, error_code=None, retryable=False
            )
            return result
        except asyncio.CancelledError:
            if context is not None:
                await asyncio.shield(
                    _finish_invocation(
                        context,
                        status="cancelled",
                        result=None,
                        error_code="cancelled",
                        retryable=True,
                    )
                )
            raise
        except TimeoutError:
            result = _error_result("timed_out", retryable=True)
            if context is not None:
                await _finish_invocation(
                    context,
                    status="timed_out",
                    result=result,
                    error_code="timed_out",
                    retryable=True,
                )
            return result
        except LimitExceeded as exc:
            code = exc.envelope.code
            result = _error_result(code, retryable=exc.envelope.layer == "rate")
            if context is not None:
                await _finish_invocation(
                    context,
                    status="rejected",
                    result=result,
                    error_code=code,
                    retryable=exc.envelope.layer == "rate",
                )
            return result
        except McpToolExecutionError as exc:
            result = _error_result(exc.code, retryable=exc.retryable)
            if context is not None:
                await _finish_invocation(
                    context,
                    status="rejected" if exc.code == "invalid_arguments" else "failed",
                    result=result,
                    error_code=exc.code,
                    retryable=exc.retryable,
                )
            return result
        except FileServiceError as exc:
            code = getattr(exc, "code", None) or "file_error"
            result = _error_result(code, retryable=False)
            if context is not None:
                await _finish_invocation(
                    context,
                    status="failed",
                    result=result,
                    error_code=code,
                    retryable=False,
                )
            return result
        except (
            KnowledgeBaseNotFoundError,
            KnowledgeBaseAccessDeniedError,
            SearchAccessDeniedError,
        ):
            code = "knowledge_not_found"
            result = _error_result(code, retryable=False)
            if context is not None:
                await _finish_invocation(
                    context,
                    status="failed",
                    result=result,
                    error_code=code,
                    retryable=False,
                )
            return result
        except Exception:
            logger.exception(
                "Inbound MCP tool execution failed",
                extra={
                    "mcp_server_id": str(principal.server_id),
                    "mcp_tool_name": name,
                    "mcp_invocation_id": str(invocation.id) if invocation is not None else None,
                    "correlation_id": str(correlation_id),
                },
            )
            result = _error_result("internal_error", retryable=True)
            if context is not None:
                await _finish_invocation(
                    context,
                    status="failed",
                    result=result,
                    error_code="internal_error",
                    retryable=True,
                )
            return result
