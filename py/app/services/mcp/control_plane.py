"""Transactional lifecycle service for logical MCP servers and credentials."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.api_key_utils import generate_mcp_server_key
from app.core.config import settings
from app.core.db_errors import postgres_sqlstate
from app.models.mcp_publishing import (
    McpBuiltinTool,
    McpOAuthGrant,
    McpServer,
    McpServerApiKey,
    McpWorkflowTool,
)
from app.models.workflow import Workflow
from app.models.workflow_deployment import WorkflowDeployment
from app.services.audit_service import AuditService

from .deployment_sync import lock_mcp_publication_scope
from .limits import (
    DEFAULT_KEY_EXPIRY_DAYS,
    MAX_ACTIVE_KEYS_PER_SERVER,
    MAX_ACTIVE_TOOLS_PER_SERVER,
    MAX_KEY_EXPIRY_DAYS,
    MAX_SERVER_DESCRIPTION_BYTES,
    MAX_SERVER_NAME_BYTES,
    MAX_SERVERS_PER_ORGANIZATION,
)
from .oauth import oauth_adapter_configured
from .publication import (
    McpPublicationError,
    apply_current_interface,
    apply_invalid_interface,
    new_workflow_mapping,
    prepare_workflow_interface,
    prepare_workflow_tool,
    scope_managed_tool_name,
    validate_builtin_tool_name,
)


class McpControlPlaneError(ValueError):
    """Expected control-plane rejection with a stable machine code."""

    def __init__(self, message: str, code: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True, slots=True)
class WorkflowToolSpec:
    workflow_id: uuid.UUID
    external_name: str | None = None
    description_override: str | None = None
    timeout_seconds: int = 120


@dataclass(frozen=True, slots=True)
class ServerPublicationSummary:
    publication_status: str
    current: int
    invalid: int
    archived: int
    unmaterialized: int


@dataclass(frozen=True, slots=True)
class WorkflowToolView:
    tool: McpWorkflowTool
    workflow_name: str | None
    source_deployment_version: str | None
    managed_by_scope: bool


@dataclass(frozen=True, slots=True)
class WorkflowScopeIssue:
    code: str
    workflow_id: uuid.UUID
    workflow_name: str


@dataclass(frozen=True, slots=True)
class CreatedMcpServer:
    server: McpServer
    key: McpServerApiKey
    plaintext_key: str
    publication_summary: ServerPublicationSummary


@dataclass(frozen=True)
class CreatedMcpKey:
    key: McpServerApiKey
    plaintext_key: str


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _bounded_text(value: str | None, field: str, max_bytes: int, *, required: bool) -> str | None:
    cleaned = value.strip() if isinstance(value, str) else value
    if required and not cleaned:
        raise McpControlPlaneError(f"{field} is required", "INVALID_METADATA")
    if cleaned is not None and len(cleaned.encode("utf-8")) > max_bytes:
        raise McpControlPlaneError(
            f"{field} exceeds the {max_bytes}-byte limit", "METADATA_TOO_LARGE", 413
        )
    return cleaned


def validate_key_expiration(expires_at: datetime | None, *, now: datetime | None = None) -> datetime:
    point = now or _utcnow()
    if point.tzinfo is None:
        point = point.replace(tzinfo=UTC)
    value = expires_at or point + timedelta(days=DEFAULT_KEY_EXPIRY_DAYS)
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    if value <= point:
        raise McpControlPlaneError("Key expiration must be in the future", "INVALID_EXPIRY")
    if value > point + timedelta(days=MAX_KEY_EXPIRY_DAYS):
        raise McpControlPlaneError(
            f"Key expiration cannot exceed {MAX_KEY_EXPIRY_DAYS} days",
            "INVALID_EXPIRY",
        )
    return value


def build_server_key(
    *,
    server: McpServer,
    actor_user_id: uuid.UUID,
    name: str,
    expires_at: datetime | None,
    rate_limit_per_minute: int,
    rotated_from_key_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> tuple[McpServerApiKey, str]:
    """Create hash-only persistence state and return the transient secret separately."""
    point = now or _utcnow()
    key_name = _bounded_text(name, "Key name", 128, required=True)
    if not 1 <= rate_limit_per_minute <= 1_000:
        raise McpControlPlaneError("Key rate limit must be between 1 and 1000", "INVALID_RATE")
    valid_until = validate_key_expiration(expires_at, now=point)
    plaintext, key_hash, key_hint = generate_mcp_server_key()
    record = McpServerApiKey(
        id=uuid.uuid4(),
        server_id=server.id,
        organization_id=server.organization_id,
        created_by_user_id=actor_user_id,
        name=key_name,
        key_hash=key_hash,
        hash_version=1,
        key_hint=key_hint,
        rate_limit_per_minute=rate_limit_per_minute,
        not_before=point,
        expires_at=valid_until,
        rotated_from_key_id=rotated_from_key_id,
        created_at=point,
        updated_at=point,
    )
    return record, plaintext


class McpControlPlaneService:
    """Organization-admin mutations. Callers commit exactly once after success."""

    def __init__(self, db: AsyncSession):
        self.db = db

    @staticmethod
    def _require_selected_scope(server: McpServer) -> None:
        if server.workflow_scope != "selected":
            raise McpControlPlaneError(
                "Workflow membership is managed by this server scope",
                "SCOPE_MANAGED_TOOL",
                409,
            )

    async def _lock_scope(self, scope: uuid.UUID) -> None:
        try:
            await lock_mcp_publication_scope(self.db, scope)
        except Exception as exc:
            if postgres_sqlstate(exc) in {"55P03", "57014"}:
                raise McpControlPlaneError(
                    "MCP publishing is busy; retry the operation",
                    "PUBLICATION_BUSY",
                    409,
                ) from exc
            raise

    async def _ensure_server_name_available(
        self,
        organization_id: uuid.UUID,
        name: str,
        *,
        excluding_id: uuid.UUID | None = None,
    ) -> None:
        conditions = [
            McpServer.organization_id == organization_id,
            McpServer.deleted_at.is_(None),
            func.lower(McpServer.name) == name.lower(),
        ]
        if excluding_id is not None:
            conditions.append(McpServer.id != excluding_id)
        conflict = (
            await self.db.execute(select(McpServer.id).where(*conditions).limit(1))
        ).scalar_one_or_none()
        if conflict is not None:
            raise McpControlPlaneError(
                "An MCP server with this name already exists",
                "SERVER_NAME_CONFLICT",
                409,
            )

    async def _ensure_key_name_available(
        self,
        server_id: uuid.UUID,
        organization_id: uuid.UUID,
        name: str,
        *,
        excluding_id: uuid.UUID | None = None,
    ) -> None:
        conditions = [
            McpServerApiKey.server_id == server_id,
            McpServerApiKey.organization_id == organization_id,
            McpServerApiKey.revoked_at.is_(None),
            func.lower(McpServerApiKey.name) == name.lower(),
        ]
        if excluding_id is not None:
            conditions.append(McpServerApiKey.id != excluding_id)
        conflict = (
            await self.db.execute(select(McpServerApiKey.id).where(*conditions).limit(1))
        ).scalar_one_or_none()
        if conflict is not None:
            raise McpControlPlaneError(
                "An active MCP key with this name already exists",
                "KEY_NAME_CONFLICT",
                409,
            )

    async def _server_for_update(
        self, organization_id: uuid.UUID, server_id: uuid.UUID, *, include_deleted: bool = False
    ) -> McpServer:
        await self._lock_scope(organization_id)
        conditions = [
            McpServer.id == server_id,
            McpServer.organization_id == organization_id,
        ]
        if not include_deleted:
            conditions.append(McpServer.deleted_at.is_(None))
        result = await self.db.execute(
            select(McpServer).where(and_(*conditions)).with_for_update()
        )
        server = result.scalar_one_or_none()
        if server is None:
            raise McpControlPlaneError("MCP server not found", "SERVER_NOT_FOUND", 404)
        return server

    async def _creation_workflow_snapshots(
        self,
        *,
        organization_id: uuid.UUID,
        workflow_scope: str,
        workflow_tools: list[WorkflowToolSpec],
    ) -> list[tuple[Workflow, WorkflowDeployment, WorkflowToolSpec | None]]:
        if workflow_scope == "selected":
            requested_ids = [spec.workflow_id for spec in workflow_tools]
            if len(set(requested_ids)) != len(requested_ids):
                raise McpControlPlaneError(
                    "A workflow can be selected only once",
                    "TOOL_CONFLICT",
                    409,
                )
            if not requested_ids:
                return []
            ordered_ids = sorted(requested_ids, key=str)
            workflows = list(
                (
                    await self.db.execute(
                        select(Workflow)
                        .where(
                            Workflow.organization_id == organization_id,
                            Workflow.id.in_(ordered_ids),
                        )
                        .order_by(Workflow.id)
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            specs_by_id = {spec.workflow_id: spec for spec in workflow_tools}
        elif workflow_scope == "all_deployed":
            workflows = list(
                (
                    await self.db.execute(
                        select(Workflow)
                        .where(
                            Workflow.organization_id == organization_id,
                            Workflow.live_deployment_id.is_not(None),
                            Workflow.status != "archived",
                        )
                        .order_by(Workflow.id)
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            specs_by_id = {}
        else:
            raise McpControlPlaneError(
                "Unsupported workflow scope",
                "INVALID_WORKFLOW_SCOPE",
                422,
            )

        if workflow_scope == "selected" and len(workflows) != len(workflow_tools):
            raise McpControlPlaneError(
                "Only same-organization workflows with active deployments can be selected",
                "WORKFLOW_NOT_DEPLOYED",
                409,
            )
        if workflow_scope == "selected" and any(
            workflow.live_deployment_id is None or workflow.status == "archived"
            for workflow in workflows
        ):
            raise McpControlPlaneError(
                "Only same-organization workflows with active deployments can be selected",
                "WORKFLOW_NOT_DEPLOYED",
                409,
            )

        deployment_ids = sorted(
            {
                workflow.live_deployment_id
                for workflow in workflows
                if workflow.live_deployment_id is not None
            },
            key=str,
        )
        if not deployment_ids:
            return []
        deployments = list(
            (
                await self.db.execute(
                    select(WorkflowDeployment)
                    .where(
                        WorkflowDeployment.organization_id == organization_id,
                        WorkflowDeployment.id.in_(deployment_ids),
                    )
                    .order_by(WorkflowDeployment.id)
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        deployments_by_id = {deployment.id: deployment for deployment in deployments}
        snapshots: list[tuple[Workflow, WorkflowDeployment, WorkflowToolSpec | None]] = []
        for workflow in workflows:
            deployment = deployments_by_id.get(workflow.live_deployment_id)
            if (
                deployment is None
                or deployment.workflow_id != workflow.id
                or deployment.organization_id != organization_id
            ):
                raise McpControlPlaneError(
                    "The active workflow deployment is unavailable or inconsistent",
                    "DEPLOYMENT_INCONSISTENT",
                    409,
                )
            snapshots.append((workflow, deployment, specs_by_id.get(workflow.id)))
        return snapshots

    async def publication_summaries(
        self,
        *,
        organization_id: uuid.UUID,
        servers: list[McpServer],
    ) -> dict[uuid.UUID, ServerPublicationSummary]:
        """Load bounded publication health for a server page without N+1 queries."""
        if not servers:
            return {}
        server_ids = [server.id for server in servers]
        rows = (
            await self.db.execute(
                select(
                    McpWorkflowTool.server_id,
                    func.count()
                    .filter(
                        McpWorkflowTool.deleted_at.is_(None),
                        McpWorkflowTool.archived_at.is_(None),
                        McpWorkflowTool.sync_status == "current",
                    )
                    .label("current_count"),
                    func.count()
                    .filter(
                        McpWorkflowTool.deleted_at.is_(None),
                        McpWorkflowTool.archived_at.is_(None),
                        McpWorkflowTool.sync_status != "current",
                    )
                    .label("invalid_count"),
                    func.count()
                    .filter(
                        McpWorkflowTool.deleted_at.is_(None),
                        McpWorkflowTool.archived_at.is_not(None),
                    )
                    .label("archived_count"),
                )
                .where(
                    McpWorkflowTool.organization_id == organization_id,
                    McpWorkflowTool.server_id.in_(server_ids),
                )
                .group_by(McpWorkflowTool.server_id)
            )
        ).all()
        counts = {
            row.server_id: (
                int(row.current_count),
                int(row.invalid_count),
                int(row.archived_count),
            )
            for row in rows
        }
        live_count = int(
            (
                await self.db.execute(
                    select(func.count())
                    .select_from(Workflow)
                    .where(
                        Workflow.organization_id == organization_id,
                        Workflow.live_deployment_id.is_not(None),
                        Workflow.status != "archived",
                    )
                )
            ).scalar_one()
        )
        summaries: dict[uuid.UUID, ServerPublicationSummary] = {}
        for server in servers:
            current, invalid, archived = counts.get(server.id, (0, 0, 0))
            unmaterialized = (
                max(live_count - current - invalid, 0)
                if server.workflow_scope == "all_deployed"
                else 0
            )
            summaries[server.id] = ServerPublicationSummary(
                publication_status=(
                    "healthy" if invalid == 0 and unmaterialized == 0 else "degraded"
                ),
                current=current,
                invalid=invalid,
                archived=archived,
                unmaterialized=unmaterialized,
            )
        return summaries

    async def create_server(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        name: str,
        description: str | None,
        access_mode: str,
        oauth_enabled: bool,
        initial_key_name: str,
        key_expires_at: datetime | None,
        rate_limit_per_minute: int,
        builtin_tools: list[str],
        workflow_scope: str = "selected",
        workflow_tools: list[WorkflowToolSpec] | None = None,
    ) -> CreatedMcpServer:
        if access_mode != "private":
            raise McpControlPlaneError(
                "Public MCP servers are not available", "PUBLIC_ACCESS_UNAVAILABLE"
            )
        if oauth_enabled and not oauth_adapter_configured():
            raise McpControlPlaneError(
                "MCP OAuth is not configured", "OAUTH_NOT_CONFIGURED", 409
            )
        if workflow_scope not in {"selected", "all_deployed"}:
            raise McpControlPlaneError(
                "Unsupported workflow scope",
                "INVALID_WORKFLOW_SCOPE",
                422,
            )
        workflow_tools = list(workflow_tools or [])
        if workflow_scope == "all_deployed" and workflow_tools:
            raise McpControlPlaneError(
                "All-deployed scope derives workflow membership",
                "INVALID_WORKFLOW_SCOPE",
                422,
            )
        if (
            workflow_scope == "all_deployed"
            and not settings.MCP_ALL_DEPLOYED_SCOPE_ENABLED
        ):
            raise McpControlPlaneError(
                "All-deployed workflow scope is not available",
                "ALL_DEPLOYED_SCOPE_UNAVAILABLE",
                409,
            )
        name = _bounded_text(name, "Server name", MAX_SERVER_NAME_BYTES, required=True) or ""
        description = _bounded_text(
            description, "Server description", MAX_SERVER_DESCRIPTION_BYTES, required=False
        )
        try:
            tools = list(dict.fromkeys(validate_builtin_tool_name(tool) for tool in builtin_tools))
        except McpPublicationError as exc:
            raise McpControlPlaneError(str(exc), "INVALID_TOOL_INTERFACE", 422) from exc
        await self._lock_scope(organization_id)
        await self._ensure_server_name_available(organization_id, name)
        count = (
            await self.db.execute(
                select(func.count())
                .select_from(McpServer)
                .where(
                    McpServer.organization_id == organization_id,
                    McpServer.deleted_at.is_(None),
                )
            )
        ).scalar_one()
        if count >= MAX_SERVERS_PER_ORGANIZATION:
            raise McpControlPlaneError(
                "Organization MCP server limit reached", "SERVER_LIMIT_REACHED", 409
            )

        snapshots = await self._creation_workflow_snapshots(
            organization_id=organization_id,
            workflow_scope=workflow_scope,
            workflow_tools=workflow_tools,
        )
        if len(tools) + len(snapshots) > MAX_ACTIVE_TOOLS_PER_SERVER:
            raise McpControlPlaneError(
                "MCP server workflow scope exceeds the tool limit",
                "WORKFLOW_SCOPE_LIMIT_EXCEEDED",
                409,
            )

        now = _utcnow()
        server = McpServer(
            id=uuid.uuid4(),
            organization_id=organization_id,
            created_by_user_id=actor_user_id,
            owner_user_id=actor_user_id,
            name=name,
            description=description,
            access_mode="private",
            workflow_scope=workflow_scope,
            oauth_enabled=oauth_enabled,
            created_at=now,
            updated_at=now,
        )
        occupied_names = set(tools)
        mappings: list[McpWorkflowTool] = []
        current_count = 0
        invalid_count = 0
        for workflow, deployment, spec in snapshots:
            if workflow_scope == "all_deployed":
                external_name = scope_managed_tool_name(
                    deployment.name or workflow.name,
                    workflow.id,
                    occupied_names=occupied_names,
                )
                description_override = None
                timeout_seconds = 120
            else:
                if spec is None:
                    raise McpControlPlaneError(
                        "Selected workflow metadata is inconsistent",
                        "INVALID_TOOL_INTERFACE",
                        422,
                    )
                external_name = spec.external_name
                description_override = spec.description_override
                timeout_seconds = spec.timeout_seconds

            try:
                interface = prepare_workflow_interface(
                    server=server,
                    workflow=workflow,
                    deployment=deployment,
                    requested_name=external_name,
                    description_override=description_override,
                    timeout_seconds=timeout_seconds,
                )
            except McpPublicationError as exc:
                if workflow_scope == "selected":
                    raise McpControlPlaneError(
                        str(exc), "INVALID_TOOL_INTERFACE", 422
                    ) from exc
                stable_name = external_name or scope_managed_tool_name(
                    deployment.name or workflow.name,
                    workflow.id,
                    occupied_names=occupied_names,
                )
                mapping = McpWorkflowTool(
                    id=uuid.uuid4(),
                    server_id=server.id,
                    organization_id=organization_id,
                    management_mode="all_deployed",
                    workflow_id=workflow.id,
                    source_deployment_id=deployment.id,
                    external_name=stable_name,
                    published_description=None,
                    description_overridden=False,
                    published_input_schema=None,
                    parameter_description_overrides={},
                    schema_sha256=None,
                    sync_status="invalid",
                    sync_error_code="INVALID_TOOL_INTERFACE",
                    synced_at=now,
                    timeout_seconds=timeout_seconds,
                    created_by_user_id=actor_user_id,
                    created_at=now,
                    updated_at=now,
                )
                invalid_count += 1
            else:
                if interface.external_name in occupied_names:
                    raise McpControlPlaneError(
                        "Workflow tool names must be unique within the server",
                        "TOOL_CONFLICT",
                        409,
                    )
                mapping = new_workflow_mapping(
                    server=server,
                    workflow=workflow,
                    deployment=deployment,
                    interface=interface,
                    actor_user_id=actor_user_id,
                    description_overridden=description_override is not None,
                    timeout_seconds=timeout_seconds,
                    management_mode=workflow_scope,
                )
                mapping.synced_at = now
                mapping.created_at = now
                mapping.updated_at = now
                current_count += 1
            occupied_names.add(mapping.external_name)
            mappings.append(mapping)

        key, plaintext_key = build_server_key(
            server=server,
            actor_user_id=actor_user_id,
            name=initial_key_name,
            expires_at=key_expires_at,
            rate_limit_per_minute=rate_limit_per_minute,
            now=now,
        )
        self.db.add(server)
        await self.db.flush()

        self.db.add(key)
        for tool_name in tools:
            self.db.add(
                McpBuiltinTool(
                    id=uuid.uuid4(),
                    server_id=server.id,
                    organization_id=organization_id,
                    tool_name=tool_name,
                    created_by_user_id=actor_user_id,
                    created_at=now,
                    updated_at=now,
                )
            )
        self.db.add_all(mappings)
        await self.db.flush()

        await AuditService(self.db).log_mcp_event(
            organization_id=organization_id,
            operation="MCP_SERVER_CREATED",
            actor_id=actor_user_id,
            target_id=server.id,
            message=f"Created private MCP server '{name}'",
            metadata={
                "server_id": str(server.id),
                "initial_key_id": str(key.id),
                "builtin_tools": tools,
                "workflow_scope": workflow_scope,
                "workflow_tool_counts": {
                    "current": current_count,
                    "invalid": invalid_count,
                },
            },
            mcp_server_id=server.id,
            mcp_service_principal_id=server.id,
            mcp_key_id=key.id,
        )
        await self.db.flush()
        publication_summary = ServerPublicationSummary(
            publication_status="healthy" if invalid_count == 0 else "degraded",
            current=current_count,
            invalid=invalid_count,
            archived=0,
            unmaterialized=0,
        )
        return CreatedMcpServer(
            server=server,
            key=key,
            plaintext_key=plaintext_key,
            publication_summary=publication_summary,
        )

    async def list_servers(self, organization_id: uuid.UUID, *, limit: int = 50) -> list[McpServer]:
        result = await self.db.execute(
            select(McpServer)
            .where(
                McpServer.organization_id == organization_id,
                McpServer.deleted_at.is_(None),
                # Auto-provisioned universal-gateway servers are an execution
                # detail, not an admin-managed publication — keep them out of
                # the control-plane listing.
                McpServer.is_gateway_managed.is_(False),
            )
            .order_by(McpServer.created_at.desc(), McpServer.id.desc())
            .limit(min(max(limit, 1), 100))
        )
        return list(result.scalars().all())

    async def get_server(self, organization_id: uuid.UUID, server_id: uuid.UUID) -> McpServer:
        result = await self.db.execute(
            select(McpServer).where(
                McpServer.id == server_id,
                McpServer.organization_id == organization_id,
                McpServer.deleted_at.is_(None),
            )
        )
        server = result.scalar_one_or_none()
        if server is None:
            raise McpControlPlaneError("MCP server not found", "SERVER_NOT_FOUND", 404)
        return server

    async def update_server(
        self,
        *,
        organization_id: uuid.UUID,
        server_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        expected_version: int,
        changes: dict,
    ) -> McpServer:
        server = await self._server_for_update(organization_id, server_id)
        if server.version != expected_version:
            raise McpControlPlaneError(
                "MCP server configuration changed; reload and retry",
                "VERSION_CONFLICT",
                409,
            )
        if changes.get("access_mode", "private") != "private":
            raise McpControlPlaneError(
                "Public MCP servers are not available", "PUBLIC_ACCESS_UNAVAILABLE"
            )
        if "name" in changes:
            new_name = _bounded_text(
                changes["name"], "Server name", MAX_SERVER_NAME_BYTES, required=True
            ) or ""
            await self._ensure_server_name_available(
                organization_id, new_name, excluding_id=server.id
            )
            server.name = new_name
        if "description" in changes:
            server.description = _bounded_text(
                changes["description"],
                "Server description",
                MAX_SERVER_DESCRIPTION_BYTES,
                required=False,
            )
        if "oauth_enabled" in changes:
            requested_oauth = bool(changes["oauth_enabled"])
            if requested_oauth and not oauth_adapter_configured():
                raise McpControlPlaneError(
                    "MCP OAuth is not configured", "OAUTH_NOT_CONFIGURED", 409
                )
            if server.oauth_enabled and not requested_oauth:
                now = _utcnow()
                await self.db.execute(
                    update(McpOAuthGrant)
                    .where(
                        McpOAuthGrant.server_id == server.id,
                        McpOAuthGrant.organization_id == organization_id,
                        McpOAuthGrant.revoked_at.is_(None),
                    )
                    .values(revoked_at=now, revoked_by_user_id=actor_user_id)
                )
                server.auth_epoch += 1
            server.oauth_enabled = requested_oauth
        server.version += 1
        server.updated_at = _utcnow()
        await AuditService(self.db).log_mcp_event(
            organization_id=organization_id,
            operation="MCP_SERVER_UPDATED",
            actor_id=actor_user_id,
            target_id=server.id,
            message=f"Updated MCP server '{server.name}'",
            metadata={"server_id": str(server.id), "fields": sorted(changes)},
            mcp_server_id=server.id,
            mcp_service_principal_id=server.id,
        )
        await self.db.flush()
        return server

    async def create_key(
        self,
        *,
        organization_id: uuid.UUID,
        server_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        name: str,
        expires_at: datetime | None,
        rate_limit_per_minute: int,
    ) -> CreatedMcpKey:
        server = await self._server_for_update(organization_id, server_id)
        if not server.is_active:
            raise McpControlPlaneError("MCP server is not active", "SERVER_INACTIVE", 409)
        count = (
            await self.db.execute(
                select(func.count())
                .select_from(McpServerApiKey)
                .where(
                    McpServerApiKey.server_id == server_id,
                    McpServerApiKey.organization_id == organization_id,
                    McpServerApiKey.revoked_at.is_(None),
                    McpServerApiKey.expires_at > _utcnow(),
                    or_(
                        McpServerApiKey.scheduled_revocation_at.is_(None),
                        McpServerApiKey.scheduled_revocation_at > _utcnow(),
                    ),
                )
            )
        ).scalar_one()
        if count >= MAX_ACTIVE_KEYS_PER_SERVER:
            raise McpControlPlaneError("Active MCP key limit reached", "KEY_LIMIT_REACHED", 409)
        key, plaintext_key = build_server_key(
            server=server,
            actor_user_id=actor_user_id,
            name=name,
            expires_at=expires_at,
            rate_limit_per_minute=rate_limit_per_minute,
        )
        await self._ensure_key_name_available(
            server_id, organization_id, key.name
        )
        self.db.add(key)
        await self.db.flush()

        await AuditService(self.db).log_mcp_event(
            organization_id=organization_id,
            operation="MCP_KEY_CREATED",
            actor_id=actor_user_id,
            target_id=key.id,
            message=f"Created MCP key '{key.name}'",
            metadata={"server_id": str(server_id), "key_id": str(key.id)},
            mcp_server_id=server.id,
            mcp_service_principal_id=server.id,
            mcp_key_id=key.id,
        )
        await self.db.flush()
        return CreatedMcpKey(key=key, plaintext_key=plaintext_key)

    async def list_keys(
        self, organization_id: uuid.UUID, server_id: uuid.UUID
    ) -> list[McpServerApiKey]:
        await self.get_server(organization_id, server_id)
        result = await self.db.execute(
            select(McpServerApiKey)
            .where(
                McpServerApiKey.server_id == server_id,
                McpServerApiKey.organization_id == organization_id,
            )
            .order_by(McpServerApiKey.created_at.desc(), McpServerApiKey.id.desc())
        )
        return list(result.scalars().all())

    async def revoke_key(
        self,
        *,
        organization_id: uuid.UUID,
        server_id: uuid.UUID,
        key_id: uuid.UUID,
        actor_user_id: uuid.UUID,
    ) -> McpServerApiKey:
        server = await self._server_for_update(organization_id, server_id)
        result = await self.db.execute(
            select(McpServerApiKey)
            .where(
                McpServerApiKey.id == key_id,
                McpServerApiKey.server_id == server_id,
                McpServerApiKey.organization_id == organization_id,
            )
            .with_for_update()
        )
        key = result.scalar_one_or_none()
        if key is None:
            raise McpControlPlaneError("MCP key not found", "KEY_NOT_FOUND", 404)
        if key.revoked_at is None:
            key.revoked_at = _utcnow()
            key.revoked_by_user_id = actor_user_id
            await AuditService(self.db).log_mcp_event(
                organization_id=organization_id,
                operation="MCP_KEY_REVOKED",
                actor_id=actor_user_id,
                target_id=key.id,
                message=f"Revoked MCP key '{key.name}'",
                metadata={"server_id": str(server_id), "key_id": str(key.id)},
                mcp_server_id=server.id,
                mcp_service_principal_id=server.id,
                mcp_key_id=key.id,
            )
        await self.db.flush()
        return key

    async def rotate_key(
        self,
        *,
        organization_id: uuid.UUID,
        server_id: uuid.UUID,
        key_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        name: str | None,
        expires_at: datetime | None,
        rate_limit_per_minute: int | None,
        grace_hours: int,
    ) -> CreatedMcpKey:
        if not 0 <= grace_hours <= 24:
            raise McpControlPlaneError("Rotation grace must be between 0 and 24 hours", "INVALID_GRACE")
        server = await self._server_for_update(organization_id, server_id)
        result = await self.db.execute(
            select(McpServerApiKey)
            .where(
                McpServerApiKey.id == key_id,
                McpServerApiKey.server_id == server_id,
                McpServerApiKey.organization_id == organization_id,
            )
            .with_for_update()
        )
        old_key = result.scalar_one_or_none()
        if old_key is None:
            raise McpControlPlaneError("MCP key not found", "KEY_NOT_FOUND", 404)
        if not old_key.is_valid_at():
            raise McpControlPlaneError("Only an active MCP key can be rotated", "KEY_INACTIVE", 409)
        if old_key.superseded_by_key_id is not None:
            raise McpControlPlaneError(
                "This MCP key has already been rotated", "KEY_ALREADY_ROTATED", 409
            )
        if grace_hours > 0:
            active_count = (
                await self.db.execute(
                    select(func.count())
                    .select_from(McpServerApiKey)
                    .where(
                        McpServerApiKey.server_id == server_id,
                        McpServerApiKey.organization_id == organization_id,
                        McpServerApiKey.revoked_at.is_(None),
                        McpServerApiKey.expires_at > _utcnow(),
                        or_(
                            McpServerApiKey.scheduled_revocation_at.is_(None),
                            McpServerApiKey.scheduled_revocation_at > _utcnow(),
                        ),
                    )
                )
            ).scalar_one()
            if active_count >= MAX_ACTIVE_KEYS_PER_SERVER:
                raise McpControlPlaneError(
                    "Active MCP key limit reached; rotate without a grace period",
                    "KEY_LIMIT_REACHED",
                    409,
                )
        replacement, plaintext_key = build_server_key(
            server=server,
            actor_user_id=actor_user_id,
            name=name or f"{old_key.name} replacement",
            expires_at=expires_at,
            rate_limit_per_minute=rate_limit_per_minute or old_key.rate_limit_per_minute,
            rotated_from_key_id=old_key.id,
        )
        await self._ensure_key_name_available(
            server_id,
            organization_id,
            replacement.name,
            excluding_id=old_key.id if grace_hours == 0 else None,
        )
        if grace_hours == 0:
            old_key.revoked_at = _utcnow()
            old_key.revoked_by_user_id = actor_user_id
            old_key.scheduled_revocation_at = None
            # Free the active-name partial index before inserting a same-name
            # immediate replacement. The replacement FK is linked only after
            # its row exists.
            await self.db.flush()
        else:
            old_key.scheduled_revocation_at = _utcnow() + timedelta(hours=grace_hours)
        self.db.add(replacement)
        await self.db.flush()
        old_key.superseded_by_key_id = replacement.id
        await AuditService(self.db).log_mcp_event(
            organization_id=organization_id,
            operation="MCP_KEY_ROTATED",
            actor_id=actor_user_id,
            target_id=replacement.id,
            message=f"Rotated MCP key '{old_key.name}'",
            metadata={
                "server_id": str(server_id),
                "old_key_id": str(old_key.id),
                "new_key_id": str(replacement.id),
                "grace_hours": grace_hours,
            },
            mcp_server_id=server.id,
            mcp_service_principal_id=server.id,
            mcp_key_id=replacement.id,
        )
        await self.db.flush()
        return CreatedMcpKey(key=replacement, plaintext_key=plaintext_key)

    async def change_server_lifecycle(
        self,
        *,
        organization_id: uuid.UUID,
        server_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        action: str,
    ) -> McpServer:
        server = await self._server_for_update(organization_id, server_id)
        now = _utcnow()
        if action == "revoke":
            if server.revoked_at is None:
                server.revoked_at = now
                server.revoked_by_user_id = actor_user_id
                server.auth_epoch += 1
                await self.db.execute(
                    update(McpServerApiKey)
                    .where(
                        McpServerApiKey.server_id == server_id,
                        McpServerApiKey.organization_id == organization_id,
                        McpServerApiKey.revoked_at.is_(None),
                    )
                    .values(revoked_at=now, revoked_by_user_id=actor_user_id)
                )
                await self.db.execute(
                    update(McpOAuthGrant)
                    .where(
                        McpOAuthGrant.server_id == server_id,
                        McpOAuthGrant.organization_id == organization_id,
                        McpOAuthGrant.revoked_at.is_(None),
                    )
                    .values(revoked_at=now, revoked_by_user_id=actor_user_id)
                )
            operation = "MCP_SERVER_REVOKED"
        elif action == "reactivate":
            if server.revoked_at is None:
                return server
            server.revoked_at = None
            server.revoked_by_user_id = None
            server.auth_epoch += 1
            operation = "MCP_SERVER_REACTIVATED"
        elif action == "delete":
            server.revoked_at = server.revoked_at or now
            server.revoked_by_user_id = server.revoked_by_user_id or actor_user_id
            server.deleted_at = now
            server.deleted_by_user_id = actor_user_id
            server.auth_epoch += 1
            await self.db.execute(
                update(McpServerApiKey)
                .where(
                    McpServerApiKey.server_id == server_id,
                    McpServerApiKey.organization_id == organization_id,
                    McpServerApiKey.revoked_at.is_(None),
                )
                .values(revoked_at=now, revoked_by_user_id=actor_user_id)
            )
            await self.db.execute(
                update(McpOAuthGrant)
                .where(
                    McpOAuthGrant.server_id == server_id,
                    McpOAuthGrant.organization_id == organization_id,
                    McpOAuthGrant.revoked_at.is_(None),
                )
                .values(revoked_at=now, revoked_by_user_id=actor_user_id)
            )
            operation = "MCP_SERVER_DELETED"
        else:
            raise McpControlPlaneError("Unsupported server lifecycle action", "INVALID_ACTION")
        server.version += 1
        server.updated_at = now
        await AuditService(self.db).log_mcp_event(
            organization_id=organization_id,
            operation=operation,
            actor_id=actor_user_id,
            target_id=server.id,
            message=f"Changed MCP server lifecycle: {action}",
            metadata={"server_id": str(server.id)},
            mcp_server_id=server.id,
            mcp_service_principal_id=server.id,
        )
        await self.db.flush()
        return server

    async def attach_workflow(
        self,
        *,
        organization_id: uuid.UUID,
        server_id: uuid.UUID,
        workflow_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        external_name: str | None,
        description_override: str | None,
        timeout_seconds: int,
    ) -> McpWorkflowTool:
        server = await self._server_for_update(organization_id, server_id)
        self._require_selected_scope(server)
        if not server.is_active:
            raise McpControlPlaneError("MCP server is not active", "SERVER_INACTIVE", 409)
        workflow = (
            await self.db.execute(
                select(Workflow)
                .where(
                    Workflow.id == workflow_id,
                    Workflow.organization_id == organization_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if workflow is None or workflow.live_deployment_id is None:
            raise McpControlPlaneError(
                "Only a workflow with an active deployment can be attached",
                "WORKFLOW_NOT_DEPLOYED",
                409,
            )
        deployment = (
            await self.db.execute(
                select(WorkflowDeployment).where(
                    WorkflowDeployment.id == workflow.live_deployment_id,
                    WorkflowDeployment.workflow_id == workflow.id,
                    WorkflowDeployment.organization_id == organization_id,
                )
            )
        ).scalar_one_or_none()
        if deployment is None:
            raise McpControlPlaneError(
                "The active deployment is unavailable or inconsistent",
                "DEPLOYMENT_INCONSISTENT",
                409,
            )
        try:
            tool = prepare_workflow_tool(
                server=server,
                workflow=workflow,
                deployment=deployment,
                actor_user_id=actor_user_id,
                requested_name=external_name,
                description_override=description_override,
                timeout_seconds=timeout_seconds,
            )
        except McpPublicationError as exc:
            raise McpControlPlaneError(str(exc), "INVALID_TOOL_INTERFACE", 422) from exc
        duplicate = (
            await self.db.execute(
                select(McpWorkflowTool.id).where(
                    McpWorkflowTool.server_id == server_id,
                    McpWorkflowTool.deleted_at.is_(None),
                    or_(
                        McpWorkflowTool.workflow_id == workflow_id,
                        McpWorkflowTool.external_name == tool.external_name,
                    ),
                )
            )
        ).scalar_one_or_none()
        builtin_collision = (
            await self.db.execute(
                select(McpBuiltinTool.id).where(
                    McpBuiltinTool.server_id == server_id,
                    McpBuiltinTool.tool_name == tool.external_name,
                    McpBuiltinTool.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if duplicate is not None or builtin_collision is not None:
            raise McpControlPlaneError(
                "Workflow or tool name is already attached to this server",
                "TOOL_CONFLICT",
                409,
            )
        workflow_count = (
            await self.db.execute(
                select(func.count())
                .select_from(McpWorkflowTool)
                .where(
                    McpWorkflowTool.server_id == server_id,
                    McpWorkflowTool.deleted_at.is_(None),
                )
            )
        ).scalar_one()
        builtin_count = (
            await self.db.execute(
                select(func.count())
                .select_from(McpBuiltinTool)
                .where(
                    McpBuiltinTool.server_id == server_id,
                    McpBuiltinTool.deleted_at.is_(None),
                )
            )
        ).scalar_one()
        if workflow_count + builtin_count >= MAX_ACTIVE_TOOLS_PER_SERVER:
            raise McpControlPlaneError("MCP tool limit reached", "TOOL_LIMIT_REACHED", 409)
        now = _utcnow()
        tool.synced_at = now
        tool.created_at = now
        tool.updated_at = now
        self.db.add(tool)
        server.version += 1
        server.updated_at = now
        await AuditService(self.db).log_mcp_event(
            organization_id=organization_id,
            operation="MCP_TOOL_ATTACHED",
            actor_id=actor_user_id,
            target_id=tool.id,
            message=f"Attached workflow tool '{tool.external_name}'",
            metadata={
                "server_id": str(server_id),
                "tool_id": str(tool.id),
                "workflow_id": str(workflow_id),
                "deployment_id": str(deployment.id),
            },
            mcp_server_id=server.id,
            mcp_service_principal_id=server.id,
            mcp_tool_id=tool.id,
        )
        await self.db.flush()
        return tool

    async def list_workflow_tools(
        self,
        organization_id: uuid.UUID,
        server_id: uuid.UUID,
        *,
        include_archived: bool = False,
    ) -> list[WorkflowToolView]:
        await self.get_server(organization_id, server_id)
        conditions = [
            McpWorkflowTool.server_id == server_id,
            McpWorkflowTool.organization_id == organization_id,
            McpWorkflowTool.deleted_at.is_(None),
        ]
        if not include_archived:
            conditions.append(McpWorkflowTool.archived_at.is_(None))
        rows = (
            await self.db.execute(
                select(
                    McpWorkflowTool,
                    Workflow.name.label("workflow_name"),
                    WorkflowDeployment.version.label("source_deployment_version"),
                )
                .outerjoin(
                    Workflow,
                    and_(
                        Workflow.id == McpWorkflowTool.workflow_id,
                        Workflow.organization_id == McpWorkflowTool.organization_id,
                    ),
                )
                .outerjoin(
                    WorkflowDeployment,
                    and_(
                        WorkflowDeployment.id == McpWorkflowTool.source_deployment_id,
                        WorkflowDeployment.workflow_id == McpWorkflowTool.workflow_id,
                        WorkflowDeployment.organization_id
                        == McpWorkflowTool.organization_id,
                    ),
                )
                .where(*conditions)
                .order_by(McpWorkflowTool.external_name, McpWorkflowTool.id)
            )
        ).all()
        return [
            WorkflowToolView(
                tool=row.McpWorkflowTool,
                workflow_name=row.workflow_name,
                source_deployment_version=row.source_deployment_version,
                managed_by_scope=row.McpWorkflowTool.management_mode == "all_deployed",
            )
            for row in rows
        ]

    async def get_workflow_tool_view(
        self,
        *,
        organization_id: uuid.UUID,
        server_id: uuid.UUID,
        tool: McpWorkflowTool,
    ) -> WorkflowToolView:
        row = (
            await self.db.execute(
                select(
                    Workflow.name.label("workflow_name"),
                    WorkflowDeployment.version.label("source_deployment_version"),
                )
                .select_from(McpWorkflowTool)
                .outerjoin(
                    Workflow,
                    and_(
                        Workflow.id == McpWorkflowTool.workflow_id,
                        Workflow.organization_id == McpWorkflowTool.organization_id,
                    ),
                )
                .outerjoin(
                    WorkflowDeployment,
                    and_(
                        WorkflowDeployment.id == McpWorkflowTool.source_deployment_id,
                        WorkflowDeployment.workflow_id == McpWorkflowTool.workflow_id,
                        WorkflowDeployment.organization_id
                        == McpWorkflowTool.organization_id,
                    ),
                )
                .where(
                    McpWorkflowTool.id == tool.id,
                    McpWorkflowTool.server_id == server_id,
                    McpWorkflowTool.organization_id == organization_id,
                )
            )
        ).one()
        return WorkflowToolView(
            tool=tool,
            workflow_name=row.workflow_name,
            source_deployment_version=row.source_deployment_version,
            managed_by_scope=tool.management_mode == "all_deployed",
        )

    async def workflow_scope_issues(
        self,
        *,
        organization_id: uuid.UUID,
        server: McpServer,
        limit: int = 20,
    ) -> list[WorkflowScopeIssue]:
        if server.workflow_scope != "all_deployed":
            return []
        bounded_limit = min(max(limit, 1), 20)
        materialized = select(McpWorkflowTool.id).where(
            McpWorkflowTool.server_id == server.id,
            McpWorkflowTool.organization_id == organization_id,
            McpWorkflowTool.workflow_id == Workflow.id,
            McpWorkflowTool.deleted_at.is_(None),
        )
        missing = (
            await self.db.execute(
                select(Workflow.id, Workflow.name)
                .where(
                    Workflow.organization_id == organization_id,
                    Workflow.live_deployment_id.is_not(None),
                    Workflow.status != "archived",
                    ~materialized.exists(),
                )
                .order_by(Workflow.id)
                .limit(bounded_limit)
            )
        ).all()
        if not missing:
            return []
        workflow_count = int(
            (
                await self.db.execute(
                    select(func.count())
                    .select_from(McpWorkflowTool)
                    .where(
                        McpWorkflowTool.server_id == server.id,
                        McpWorkflowTool.organization_id == organization_id,
                        McpWorkflowTool.deleted_at.is_(None),
                    )
                )
            ).scalar_one()
        )
        builtin_count = int(
            (
                await self.db.execute(
                    select(func.count())
                    .select_from(McpBuiltinTool)
                    .where(
                        McpBuiltinTool.server_id == server.id,
                        McpBuiltinTool.organization_id == organization_id,
                        McpBuiltinTool.deleted_at.is_(None),
                    )
                )
            ).scalar_one()
        )
        code = (
            "TOOL_LIMIT_REACHED"
            if workflow_count + builtin_count >= MAX_ACTIVE_TOOLS_PER_SERVER
            else "RECONCILIATION_REQUIRED"
        )
        return [
            WorkflowScopeIssue(
                code=code,
                workflow_id=row.id,
                workflow_name=row.name,
            )
            for row in missing
        ]

    @staticmethod
    def _mapping_interface_signature(tool: McpWorkflowTool) -> tuple:
        return (
            tool.source_deployment_id,
            tool.published_description,
            tool.published_input_schema,
            tool.schema_sha256,
            tool.sync_status,
            tool.sync_error_code,
        )

    async def reconcile_server_workflow_scope(
        self,
        *,
        organization_id: uuid.UUID,
        server_id: uuid.UUID,
        actor_user_id: uuid.UUID | None,
        expected_version: int,
        audit_noop: bool = True,
    ) -> ServerPublicationSummary:
        server = await self._server_for_update(organization_id, server_id)
        if server.version != expected_version:
            raise McpControlPlaneError(
                "MCP server configuration changed; reload and retry",
                "VERSION_CONFLICT",
                409,
            )

        mappings = list(
            (
                await self.db.execute(
                    select(McpWorkflowTool)
                    .where(
                        McpWorkflowTool.server_id == server_id,
                        McpWorkflowTool.organization_id == organization_id,
                        McpWorkflowTool.deleted_at.is_(None),
                    )
                    .order_by(McpWorkflowTool.id)
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        mapped_workflow_ids = {mapping.workflow_id for mapping in mappings}
        workflow_conditions = [Workflow.organization_id == organization_id]
        if server.workflow_scope == "all_deployed":
            workflow_conditions.append(
                or_(
                    Workflow.id.in_(mapped_workflow_ids),
                    and_(
                        Workflow.live_deployment_id.is_not(None),
                        Workflow.status != "archived",
                    ),
                )
            )
        elif mapped_workflow_ids:
            workflow_conditions.append(Workflow.id.in_(mapped_workflow_ids))
        else:
            workflow_conditions.append(Workflow.id.is_(None))
        workflows = list(
            (
                await self.db.execute(
                    select(Workflow)
                    .where(*workflow_conditions)
                    .order_by(Workflow.id)
                    .with_for_update()
                )
            )
            .scalars()
            .all()
        )
        workflows_by_id = {workflow.id: workflow for workflow in workflows}
        deployment_ids = sorted(
            {
                workflow.live_deployment_id
                for workflow in workflows
                if workflow.live_deployment_id is not None
            },
            key=str,
        )
        deployments = (
            list(
                (
                    await self.db.execute(
                        select(WorkflowDeployment)
                        .where(
                            WorkflowDeployment.organization_id == organization_id,
                            WorkflowDeployment.id.in_(deployment_ids),
                        )
                        .order_by(WorkflowDeployment.id)
                        .with_for_update()
                    )
                )
                .scalars()
                .all()
            )
            if deployment_ids
            else []
        )
        deployments_by_id = {deployment.id: deployment for deployment in deployments}
        now = _utcnow()
        changed = 0
        for mapping in mappings:
            before = self._mapping_interface_signature(mapping)
            workflow = workflows_by_id.get(mapping.workflow_id)
            deployment = (
                deployments_by_id.get(workflow.live_deployment_id)
                if workflow is not None and workflow.live_deployment_id is not None
                else None
            )
            if workflow is None or workflow.live_deployment_id is None:
                apply_invalid_interface(
                    mapping,
                    deployment_id=None,
                    error_code="WORKFLOW_NOT_DEPLOYED",
                    now=now,
                )
            elif workflow.status == "archived":
                apply_invalid_interface(
                    mapping,
                    deployment_id=workflow.live_deployment_id,
                    error_code="WORKFLOW_ARCHIVED",
                    now=now,
                )
            elif (
                deployment is None
                or deployment.workflow_id != workflow.id
                or deployment.organization_id != organization_id
            ):
                apply_invalid_interface(
                    mapping,
                    deployment_id=None,
                    error_code="DEPLOYMENT_INCONSISTENT",
                    now=now,
                )
            else:
                try:
                    interface = prepare_workflow_interface(
                        server=server,
                        workflow=workflow,
                        deployment=deployment,
                        requested_name=mapping.external_name,
                        description_override=(
                            mapping.published_description
                            if mapping.description_overridden
                            else None
                        ),
                        timeout_seconds=mapping.timeout_seconds,
                    )
                except McpPublicationError:
                    apply_invalid_interface(
                        mapping,
                        deployment_id=deployment.id,
                        error_code="INVALID_TOOL_INTERFACE",
                        now=now,
                    )
                else:
                    apply_current_interface(
                        mapping,
                        interface=interface,
                        deployment_id=deployment.id,
                        now=now,
                    )
            if self._mapping_interface_signature(mapping) != before:
                changed += 1

        if server.workflow_scope == "all_deployed":
            builtin_count = int(
                (
                    await self.db.execute(
                        select(func.count())
                        .select_from(McpBuiltinTool)
                        .where(
                            McpBuiltinTool.server_id == server_id,
                            McpBuiltinTool.organization_id == organization_id,
                            McpBuiltinTool.deleted_at.is_(None),
                        )
                    )
                ).scalar_one()
            )
            occupied_names = {mapping.external_name for mapping in mappings}
            active_workflows = [
                workflow
                for workflow in workflows
                if workflow.live_deployment_id is not None and workflow.status != "archived"
            ]
            for workflow in active_workflows:
                if workflow.id in mapped_workflow_ids:
                    continue
                if len(mappings) + builtin_count >= MAX_ACTIVE_TOOLS_PER_SERVER:
                    continue
                deployment = deployments_by_id.get(workflow.live_deployment_id)
                if deployment is None or deployment.workflow_id != workflow.id:
                    continue
                external_name = scope_managed_tool_name(
                    deployment.name or workflow.name,
                    workflow.id,
                    occupied_names=occupied_names,
                )
                try:
                    interface = prepare_workflow_interface(
                        server=server,
                        workflow=workflow,
                        deployment=deployment,
                        requested_name=external_name,
                        description_override=None,
                        timeout_seconds=120,
                    )
                except McpPublicationError:
                    mapping = McpWorkflowTool(
                        id=uuid.uuid4(),
                        server_id=server.id,
                        organization_id=organization_id,
                        management_mode="all_deployed",
                        workflow_id=workflow.id,
                        source_deployment_id=deployment.id,
                        external_name=external_name,
                        published_description=None,
                        description_overridden=False,
                        published_input_schema=None,
                        parameter_description_overrides={},
                        schema_sha256=None,
                        sync_status="invalid",
                        sync_error_code="INVALID_TOOL_INTERFACE",
                        synced_at=now,
                        timeout_seconds=120,
                        created_by_user_id=actor_user_id,
                        created_at=now,
                        updated_at=now,
                    )
                else:
                    mapping = new_workflow_mapping(
                        server=server,
                        workflow=workflow,
                        deployment=deployment,
                        interface=interface,
                        actor_user_id=actor_user_id,
                        description_overridden=False,
                        timeout_seconds=120,
                        management_mode="all_deployed",
                    )
                    mapping.synced_at = now
                    mapping.created_at = now
                    mapping.updated_at = now
                self.db.add(mapping)
                mappings.append(mapping)
                mapped_workflow_ids.add(workflow.id)
                occupied_names.add(external_name)
                changed += 1

        if changed:
            server.version += 1
            server.updated_at = now
        await self.db.flush()
        summaries = await self.publication_summaries(
            organization_id=organization_id,
            servers=[server],
        )
        summary = summaries[server.id]
        if changed or audit_noop:
            await AuditService(self.db).log_mcp_event(
                organization_id=organization_id,
                operation="MCP_WORKFLOW_SCOPE_RECONCILED",
                actor_id=actor_user_id,
                target_id=server.id,
                message="Reconciled MCP workflow scope",
                metadata={
                    "server_id": str(server.id),
                    "workflow_scope": server.workflow_scope,
                    "changed": changed,
                    "current": summary.current,
                    "invalid": summary.invalid,
                    "unmaterialized": summary.unmaterialized,
                },
                mcp_server_id=server.id,
                mcp_service_principal_id=server.id,
            )
            await self.db.flush()
        return summary

    async def change_workflow_tool_lifecycle(
        self,
        *,
        organization_id: uuid.UUID,
        server_id: uuid.UUID,
        tool_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        action: str,
    ) -> McpWorkflowTool:
        server = await self._server_for_update(organization_id, server_id)
        self._require_selected_scope(server)
        tool = (
            await self.db.execute(
                select(McpWorkflowTool)
                .where(
                    McpWorkflowTool.id == tool_id,
                    McpWorkflowTool.server_id == server_id,
                    McpWorkflowTool.organization_id == organization_id,
                    McpWorkflowTool.deleted_at.is_(None),
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if tool is None:
            raise McpControlPlaneError("Workflow tool not found", "TOOL_NOT_FOUND", 404)
        now = _utcnow()
        if action == "archive":
            tool.archived_at = tool.archived_at or now
            tool.archived_by_user_id = actor_user_id
            operation = "MCP_TOOL_ARCHIVED"
        elif action == "restore":
            if not server.is_active:
                raise McpControlPlaneError("MCP server is not active", "SERVER_INACTIVE", 409)
            if tool.archived_at is None:
                return tool
            collision = (
                await self.db.execute(
                    select(McpBuiltinTool.id).where(
                        McpBuiltinTool.server_id == server_id,
                        McpBuiltinTool.tool_name == tool.external_name,
                        McpBuiltinTool.deleted_at.is_(None),
                        McpBuiltinTool.archived_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if collision is not None:
                raise McpControlPlaneError("Tool name conflict", "TOOL_CONFLICT", 409)
            workflow_collision = (
                await self.db.execute(
                    select(McpWorkflowTool.id).where(
                        McpWorkflowTool.server_id == server_id,
                        McpWorkflowTool.external_name == tool.external_name,
                        McpWorkflowTool.id != tool.id,
                        McpWorkflowTool.deleted_at.is_(None),
                        McpWorkflowTool.archived_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if workflow_collision is not None:
                raise McpControlPlaneError("Tool name conflict", "TOOL_CONFLICT", 409)
            workflow = (
                await self.db.execute(
                    select(Workflow)
                    .where(
                        Workflow.id == tool.workflow_id,
                        Workflow.organization_id == organization_id,
                    )
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if (
                workflow is None
                or workflow.live_deployment_id is None
                or workflow.live_deployment_id != tool.source_deployment_id
                or tool.sync_status != "current"
            ):
                raise McpControlPlaneError(
                    "Workflow tool must be synchronized before restore",
                    "TOOL_SYNC_REQUIRED",
                    409,
                )
            tool.archived_at = None
            tool.archived_by_user_id = None
            operation = "MCP_TOOL_RESTORED"
        elif action == "delete":
            tool.archived_at = tool.archived_at or now
            tool.archived_by_user_id = tool.archived_by_user_id or actor_user_id
            tool.deleted_at = now
            tool.deleted_by_user_id = actor_user_id
            operation = "MCP_TOOL_DELETED"
        else:
            raise McpControlPlaneError("Unsupported tool lifecycle action", "INVALID_ACTION")
        tool.updated_at = now
        server.version += 1
        server.updated_at = now
        await AuditService(self.db).log_mcp_event(
            organization_id=organization_id,
            operation=operation,
            actor_id=actor_user_id,
            target_id=tool.id,
            message=f"Changed MCP workflow tool lifecycle: {action}",
            metadata={"server_id": str(server_id), "tool_id": str(tool.id)},
            mcp_server_id=server.id,
            mcp_service_principal_id=server.id,
            mcp_tool_id=tool.id,
        )
        await self.db.flush()
        return tool

    async def synchronize_workflow_tool(
        self,
        *,
        organization_id: uuid.UUID,
        server_id: uuid.UUID,
        tool_id: uuid.UUID,
        actor_user_id: uuid.UUID,
    ) -> McpWorkflowTool:
        server = await self._server_for_update(organization_id, server_id)
        current = (
            await self.db.execute(
                select(McpWorkflowTool)
                .where(
                    McpWorkflowTool.id == tool_id,
                    McpWorkflowTool.server_id == server_id,
                    McpWorkflowTool.organization_id == organization_id,
                    McpWorkflowTool.deleted_at.is_(None),
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if current is None:
            raise McpControlPlaneError("Workflow tool not found", "TOOL_NOT_FOUND", 404)
        now = _utcnow()
        before = self._mapping_interface_signature(current)
        workflow = (
            await self.db.execute(
                select(Workflow)
                .where(
                    Workflow.id == current.workflow_id,
                    Workflow.organization_id == organization_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if workflow is None or workflow.live_deployment_id is None:
            apply_invalid_interface(
                current,
                deployment_id=None,
                error_code="WORKFLOW_NOT_DEPLOYED",
                now=now,
            )
            deployment = None
        else:
            deployment = (
                await self.db.execute(
                    select(WorkflowDeployment).where(
                        WorkflowDeployment.id == workflow.live_deployment_id,
                        WorkflowDeployment.workflow_id == workflow.id,
                        WorkflowDeployment.organization_id == organization_id,
                    )
                )
            ).scalar_one_or_none()
            if deployment is None:
                apply_invalid_interface(
                    current,
                    deployment_id=None,
                    error_code="DEPLOYMENT_INCONSISTENT",
                    now=now,
                )
            else:
                try:
                    interface = prepare_workflow_interface(
                        server=server,
                        workflow=workflow,
                        deployment=deployment,
                        requested_name=current.external_name,
                        description_override=(
                            current.published_description
                            if current.description_overridden
                            else None
                        ),
                        timeout_seconds=current.timeout_seconds,
                    )
                except McpPublicationError:
                    apply_invalid_interface(
                        current,
                        deployment_id=deployment.id,
                        error_code="INVALID_TOOL_INTERFACE",
                        now=now,
                    )
                else:
                    apply_current_interface(
                        current,
                        interface=interface,
                        deployment_id=deployment.id,
                        now=now,
                    )
                    current.parameter_description_overrides = (
                        current.parameter_description_overrides or {}
                    )
        if self._mapping_interface_signature(current) != before:
            server.version += 1
            server.updated_at = now
        await AuditService(self.db).log_mcp_event(
            organization_id=organization_id,
            operation="MCP_TOOL_SYNCHRONIZED",
            actor_id=actor_user_id,
            target_id=current.id,
            message=f"Synchronized workflow tool '{current.external_name}'",
            metadata={
                "server_id": str(server_id),
                "tool_id": str(current.id),
                "deployment_id": str(deployment.id) if deployment is not None else None,
                "sync_status": current.sync_status,
                "sync_error_code": current.sync_error_code,
            },
            mcp_server_id=server.id,
            mcp_service_principal_id=server.id,
            mcp_tool_id=current.id,
        )
        await self.db.flush()
        return current

    async def set_builtin_tool(
        self,
        *,
        organization_id: uuid.UUID,
        server_id: uuid.UUID,
        tool_name: str,
        actor_user_id: uuid.UUID,
        enabled: bool,
    ) -> McpBuiltinTool:
        try:
            tool_name = validate_builtin_tool_name(tool_name)
        except McpPublicationError as exc:
            raise McpControlPlaneError(str(exc), "INVALID_TOOL_INTERFACE", 422) from exc
        server = await self._server_for_update(organization_id, server_id)
        existing = (
            await self.db.execute(
                select(McpBuiltinTool)
                .where(
                    McpBuiltinTool.server_id == server_id,
                    McpBuiltinTool.organization_id == organization_id,
                    McpBuiltinTool.tool_name == tool_name,
                    McpBuiltinTool.deleted_at.is_(None),
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        now = _utcnow()
        if enabled:
            if existing is None:
                collision = (
                    await self.db.execute(
                        select(McpWorkflowTool.id).where(
                            McpWorkflowTool.server_id == server_id,
                            McpWorkflowTool.external_name == tool_name,
                            McpWorkflowTool.deleted_at.is_(None),
                        )
                    )
                ).scalar_one_or_none()
                if collision is not None:
                    raise McpControlPlaneError("Tool name conflict", "TOOL_CONFLICT", 409)
                workflow_count = (
                    await self.db.execute(
                        select(func.count())
                        .select_from(McpWorkflowTool)
                        .where(
                            McpWorkflowTool.server_id == server_id,
                            McpWorkflowTool.deleted_at.is_(None),
                        )
                    )
                ).scalar_one()
                builtin_count = (
                    await self.db.execute(
                        select(func.count())
                        .select_from(McpBuiltinTool)
                        .where(
                            McpBuiltinTool.server_id == server_id,
                            McpBuiltinTool.deleted_at.is_(None),
                        )
                    )
                ).scalar_one()
                if workflow_count + builtin_count >= MAX_ACTIVE_TOOLS_PER_SERVER:
                    raise McpControlPlaneError(
                        "MCP tool limit reached", "TOOL_LIMIT_REACHED", 409
                    )
                existing = McpBuiltinTool(
                    id=uuid.uuid4(),
                    server_id=server_id,
                    organization_id=organization_id,
                    tool_name=tool_name,
                    created_by_user_id=actor_user_id,
                    created_at=now,
                    updated_at=now,
                )
                self.db.add(existing)
            else:
                existing.archived_at = None
                existing.archived_by_user_id = None
        else:
            if existing is None:
                raise McpControlPlaneError("Built-in tool not found", "TOOL_NOT_FOUND", 404)
            existing.deleted_at = now
            existing.deleted_by_user_id = actor_user_id
        server.version += 1
        server.updated_at = now
        await AuditService(self.db).log_mcp_event(
            organization_id=organization_id,
            operation="MCP_TOOL_ATTACHED" if enabled else "MCP_TOOL_ARCHIVED",
            actor_id=actor_user_id,
            target_id=existing.id,
            message=f"{'Enabled' if enabled else 'Disabled'} built-in MCP tool '{tool_name}'",
            metadata={"server_id": str(server_id), "tool_id": str(existing.id)},
            mcp_server_id=server.id,
            mcp_service_principal_id=server.id,
            mcp_tool_id=existing.id,
        )
        await self.db.flush()
        return existing

    async def list_builtin_tools(
        self, organization_id: uuid.UUID, server_id: uuid.UUID
    ) -> list[McpBuiltinTool]:
        await self.get_server(organization_id, server_id)
        result = await self.db.execute(
            select(McpBuiltinTool)
            .where(
                McpBuiltinTool.server_id == server_id,
                McpBuiltinTool.organization_id == organization_id,
            )
            .order_by(McpBuiltinTool.tool_name, McpBuiltinTool.id)
        )
        return list(result.scalars().all())
