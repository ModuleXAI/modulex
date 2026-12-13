"""Organization-admin control plane for logical inbound MCP servers."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthResult, organization_admin_required
from app.core.config import settings
from app.core.database import get_db
from app.models.mcp_publishing import McpBuiltinTool, McpServer, McpServerApiKey
from app.services.mcp.control_plane import (
    McpControlPlaneError,
    McpControlPlaneService,
    ServerPublicationSummary,
    WorkflowScopeIssue,
    WorkflowToolSpec,
    WorkflowToolView,
)
from app.services.mcp.limits import BUILTIN_TOOL_NAMES
from app.services.mcp.readiness import require_mcp_schema_ready

router = APIRouter(
    prefix="/mcp/servers",
    tags=["MCP publishing"],
    dependencies=[Depends(require_mcp_schema_ready)],
)


class StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WorkflowToolSelection(StrictRequest):
    workflow_id: UUID
    external_name: str | None = Field(default=None, min_length=1, max_length=64)
    description_override: str | None = Field(default=None, max_length=4096)
    timeout_seconds: int = Field(default=120, ge=1, le=180)


class CreateMcpServerRequest(StrictRequest):
    name: str = Field(min_length=1, max_length=256)
    description: str | None = Field(default=None, max_length=4096)
    access_mode: Literal["private"] = "private"
    oauth_enabled: bool = False
    initial_key_name: str = Field(min_length=1, max_length=128)
    key_expires_at: datetime | None = None
    rate_limit_per_minute: int = Field(default=60, ge=1, le=1000)
    builtin_tools: list[
        Literal[
            "workflows_list_available",
            "files_list",
            "files_get_content",
            "files_write_text",
            "files_append_text",
            "knowledge_list",
            "knowledge_search",
        ]
    ] = Field(default_factory=list, max_length=len(BUILTIN_TOOL_NAMES))
    workflow_scope: Literal["selected", "all_deployed"] = "selected"
    workflow_tools: list[WorkflowToolSelection] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def validate_workflow_scope(self):
        if self.workflow_scope == "all_deployed" and self.workflow_tools:
            raise ValueError("all_deployed scope derives workflow membership")
        workflow_ids = [tool.workflow_id for tool in self.workflow_tools]
        if len(set(workflow_ids)) != len(workflow_ids):
            raise ValueError("A workflow can be selected only once")
        return self


class CreateMcpKeyRequest(StrictRequest):
    name: str = Field(min_length=1, max_length=128)
    expires_at: datetime | None = None
    rate_limit_per_minute: int = Field(default=60, ge=1, le=1000)


class UpdateMcpServerRequest(StrictRequest):
    expected_version: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=256)
    description: str | None = Field(default=None, max_length=4096)
    access_mode: Literal["private"] | None = None
    oauth_enabled: bool | None = None


class RotateMcpKeyRequest(StrictRequest):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    expires_at: datetime | None = None
    rate_limit_per_minute: int | None = Field(default=None, ge=1, le=1000)
    grace_hours: int = Field(default=0, ge=0, le=24)


class AttachMcpWorkflowRequest(StrictRequest):
    workflow_id: UUID
    external_name: str | None = Field(default=None, min_length=1, max_length=64)
    description_override: str | None = Field(default=None, max_length=4096)
    timeout_seconds: int = Field(default=120, ge=1, le=180)


class ReconcileMcpWorkflowScopeRequest(StrictRequest):
    expected_version: int = Field(ge=1)


class McpWorkflowScopeIssueResponse(BaseModel):
    code: str
    workflow_id: str
    workflow_name: str


class McpWorkflowToolCountsResponse(BaseModel):
    current: int
    invalid: int
    archived: int
    unmaterialized: int


class McpPublicationSummaryResponse(McpWorkflowToolCountsResponse):
    publication_status: Literal["healthy", "degraded"]


class McpServerResponse(BaseModel):
    id: str
    organization_id: str
    name: str
    description: str | None
    status: Literal["active", "revoked", "deleted"]
    access_mode: Literal["private", "public"]
    oauth_enabled: bool
    workflow_scope: Literal["selected", "all_deployed"]
    publication_status: Literal["healthy", "degraded"]
    workflow_tool_counts: McpWorkflowToolCountsResponse
    workflow_scope_issues: list[McpWorkflowScopeIssueResponse] = Field(default_factory=list)
    version: int
    serve_url: str
    created_at: datetime
    updated_at: datetime


class McpKeyResponse(BaseModel):
    id: str
    name: str
    key_hint: str
    rate_limit_per_minute: int
    not_before: datetime
    expires_at: datetime
    created_at: datetime
    revoked_at: datetime | None
    scheduled_revocation_at: datetime | None = None


class OneTimeMcpKeyResponse(McpKeyResponse):
    key: str = Field(description="One-time-visible MCP server key")


class CreateMcpServerResponse(BaseModel):
    server: McpServerResponse
    initial_key: OneTimeMcpKeyResponse
    publication_summary: McpPublicationSummaryResponse


class McpServerListResponse(BaseModel):
    servers: list[McpServerResponse]


class McpKeyListResponse(BaseModel):
    keys: list[McpKeyResponse]


class McpWorkflowToolListResponse(BaseModel):
    tools: list[McpWorkflowToolResponse]
    scope_issues: list[McpWorkflowScopeIssueResponse] = Field(default_factory=list)


class McpBuiltinToolListResponse(BaseModel):
    tools: list[McpBuiltinToolResponse]


class McpWorkflowToolResponse(BaseModel):
    id: str
    workflow_id: str
    source_deployment_id: str
    external_name: str
    description: str | None
    input_schema: dict | None
    sync_status: str
    sync_error_code: str | None
    workflow_name: str | None
    source_deployment_version: str | None
    managed_by_scope: bool
    timeout_seconds: int
    archived_at: datetime | None
    created_at: datetime
    updated_at: datetime


class McpBuiltinToolResponse(BaseModel):
    id: str
    tool_name: str
    enabled: bool
    created_at: datetime
    updated_at: datetime


def _organization_id(current_user: AuthResult) -> UUID:
    if not current_user.current_organization_id:
        raise HTTPException(status_code=403, detail="Organization context is required")
    return UUID(current_user.current_organization_id)


def _actor_id(current_user: AuthResult) -> UUID:
    return UUID(current_user.user_id)


def _publication_summary_response(
    summary: ServerPublicationSummary,
) -> McpPublicationSummaryResponse:
    return McpPublicationSummaryResponse(
        publication_status=summary.publication_status,
        current=summary.current,
        invalid=summary.invalid,
        archived=summary.archived,
        unmaterialized=summary.unmaterialized,
    )


def _server_response(
    server: McpServer,
    summary: ServerPublicationSummary,
    issues: list[WorkflowScopeIssue] | None = None,
) -> McpServerResponse:
    return McpServerResponse(
        id=str(server.id),
        organization_id=str(server.organization_id),
        name=server.name,
        description=server.description,
        status=(
            "deleted"
            if server.deleted_at is not None
            else "active" if server.revoked_at is None else "revoked"
        ),
        access_mode=server.access_mode,
        oauth_enabled=server.oauth_enabled,
        workflow_scope=server.workflow_scope,
        publication_status=summary.publication_status,
        workflow_tool_counts=McpWorkflowToolCountsResponse(
            current=summary.current,
            invalid=summary.invalid,
            archived=summary.archived,
            unmaterialized=summary.unmaterialized,
        ),
        workflow_scope_issues=[_scope_issue_response(issue) for issue in issues or []],
        version=server.version,
        serve_url=f"{settings.BASE_URL.rstrip('/')}/mcp/serve/{server.id}",
        created_at=server.created_at,
        updated_at=server.updated_at,
    )


def _key_response(key: McpServerApiKey, plaintext: str | None = None):
    values = {
        "id": str(key.id),
        "name": key.name,
        "key_hint": key.key_hint,
        "rate_limit_per_minute": key.rate_limit_per_minute,
        "not_before": key.not_before,
        "expires_at": key.expires_at,
        "created_at": key.created_at,
        "revoked_at": key.revoked_at,
        "scheduled_revocation_at": key.scheduled_revocation_at,
    }
    if plaintext is not None:
        return OneTimeMcpKeyResponse(**values, key=plaintext)
    return McpKeyResponse(**values)


def _scope_issue_response(issue: WorkflowScopeIssue) -> McpWorkflowScopeIssueResponse:
    return McpWorkflowScopeIssueResponse(
        code=issue.code,
        workflow_id=str(issue.workflow_id),
        workflow_name=issue.workflow_name,
    )


def _workflow_tool_response(view: WorkflowToolView) -> McpWorkflowToolResponse:
    tool = view.tool
    return McpWorkflowToolResponse(
        id=str(tool.id),
        workflow_id=str(tool.workflow_id),
        source_deployment_id=str(tool.source_deployment_id),
        external_name=tool.external_name,
        description=tool.published_description,
        input_schema=tool.published_input_schema,
        sync_status=tool.sync_status,
        sync_error_code=tool.sync_error_code,
        workflow_name=view.workflow_name,
        source_deployment_version=view.source_deployment_version,
        managed_by_scope=view.managed_by_scope,
        timeout_seconds=tool.timeout_seconds,
        archived_at=tool.archived_at,
        created_at=tool.created_at,
        updated_at=tool.updated_at,
    )


def _builtin_tool_response(tool: McpBuiltinTool) -> McpBuiltinToolResponse:
    return McpBuiltinToolResponse(
        id=str(tool.id),
        tool_name=tool.tool_name,
        enabled=tool.archived_at is None and tool.deleted_at is None,
        created_at=tool.created_at,
        updated_at=tool.updated_at,
    )


def _raise_control_error(exc: McpControlPlaneError) -> None:
    raise HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message},
    ) from exc


@router.post("", response_model=CreateMcpServerResponse, status_code=status.HTTP_201_CREATED)
async def create_mcp_server(
    payload: CreateMcpServerRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        service = McpControlPlaneService(db)
        created = await service.create_server(
            organization_id=_organization_id(current_user),
            actor_user_id=_actor_id(current_user),
            name=payload.name,
            description=payload.description,
            access_mode=payload.access_mode,
            oauth_enabled=payload.oauth_enabled,
            initial_key_name=payload.initial_key_name,
            key_expires_at=payload.key_expires_at,
            rate_limit_per_minute=payload.rate_limit_per_minute,
            builtin_tools=payload.builtin_tools,
            workflow_scope=payload.workflow_scope,
            workflow_tools=[
                WorkflowToolSpec(
                    workflow_id=tool.workflow_id,
                    external_name=tool.external_name,
                    description_override=tool.description_override,
                    timeout_seconds=tool.timeout_seconds,
                )
                for tool in payload.workflow_tools
            ],
        )
        await db.commit()
        return CreateMcpServerResponse(
            server=_server_response(created.server, created.publication_summary),
            initial_key=_key_response(created.key, created.plaintext_key),
            publication_summary=_publication_summary_response(
                created.publication_summary
            ),
        )
    except McpControlPlaneError as exc:
        await db.rollback()
        _raise_control_error(exc)


@router.get("", response_model=McpServerListResponse)
async def list_mcp_servers(
    limit: int = Query(default=50, ge=1, le=100),
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    organization_id = _organization_id(current_user)
    service = McpControlPlaneService(db)
    servers = await service.list_servers(organization_id, limit=limit)
    summaries = await service.publication_summaries(
        organization_id=organization_id,
        servers=servers,
    )
    return McpServerListResponse(
        servers=[_server_response(server, summaries[server.id]) for server in servers]
    )


@router.get("/{server_id}", response_model=McpServerResponse)
async def get_mcp_server(
    server_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        organization_id = _organization_id(current_user)
        service = McpControlPlaneService(db)
        server = await service.get_server(organization_id, server_id)
        summary = (
            await service.publication_summaries(
                organization_id=organization_id,
                servers=[server],
            )
        )[server.id]
        issues = await service.workflow_scope_issues(
            organization_id=organization_id,
            server=server,
        )
        return _server_response(server, summary, issues)
    except McpControlPlaneError as exc:
        _raise_control_error(exc)


@router.patch("/{server_id}", response_model=McpServerResponse)
async def update_mcp_server(
    server_id: UUID,
    payload: UpdateMcpServerRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    changes = payload.model_dump(exclude_unset=True)
    expected_version = changes.pop("expected_version")
    if not changes:
        raise HTTPException(
            status_code=400,
            detail={"code": "NO_CHANGES", "message": "At least one update is required"},
        )
    try:
        organization_id = _organization_id(current_user)
        service = McpControlPlaneService(db)
        server = await service.update_server(
            organization_id=organization_id,
            server_id=server_id,
            actor_user_id=_actor_id(current_user),
            expected_version=expected_version,
            changes=changes,
        )
        summary = (
            await service.publication_summaries(
                organization_id=organization_id,
                servers=[server],
            )
        )[server.id]
        issues = await service.workflow_scope_issues(
            organization_id=organization_id,
            server=server,
        )
        await db.commit()
        return _server_response(server, summary, issues)
    except McpControlPlaneError as exc:
        await db.rollback()
        _raise_control_error(exc)


@router.post("/{server_id}/keys", response_model=OneTimeMcpKeyResponse, status_code=201)
async def create_mcp_key(
    server_id: UUID,
    payload: CreateMcpKeyRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        created = await McpControlPlaneService(db).create_key(
            organization_id=_organization_id(current_user),
            server_id=server_id,
            actor_user_id=_actor_id(current_user),
            name=payload.name,
            expires_at=payload.expires_at,
            rate_limit_per_minute=payload.rate_limit_per_minute,
        )
        await db.commit()
        return _key_response(created.key, created.plaintext_key)
    except McpControlPlaneError as exc:
        await db.rollback()
        _raise_control_error(exc)


@router.get("/{server_id}/keys", response_model=McpKeyListResponse)
async def list_mcp_keys(
    server_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        keys = await McpControlPlaneService(db).list_keys(
            _organization_id(current_user), server_id
        )
        return McpKeyListResponse(keys=[_key_response(key) for key in keys])
    except McpControlPlaneError as exc:
        _raise_control_error(exc)


@router.post("/{server_id}/keys/{key_id}/rotate", response_model=OneTimeMcpKeyResponse)
async def rotate_mcp_key(
    server_id: UUID,
    key_id: UUID,
    payload: RotateMcpKeyRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        created = await McpControlPlaneService(db).rotate_key(
            organization_id=_organization_id(current_user),
            server_id=server_id,
            key_id=key_id,
            actor_user_id=_actor_id(current_user),
            name=payload.name,
            expires_at=payload.expires_at,
            rate_limit_per_minute=payload.rate_limit_per_minute,
            grace_hours=payload.grace_hours,
        )
        await db.commit()
        return _key_response(created.key, created.plaintext_key)
    except McpControlPlaneError as exc:
        await db.rollback()
        _raise_control_error(exc)


@router.delete("/{server_id}/keys/{key_id}", response_model=McpKeyResponse)
async def revoke_mcp_key(
    server_id: UUID,
    key_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        key = await McpControlPlaneService(db).revoke_key(
            organization_id=_organization_id(current_user),
            server_id=server_id,
            key_id=key_id,
            actor_user_id=_actor_id(current_user),
        )
        await db.commit()
        return _key_response(key)
    except McpControlPlaneError as exc:
        await db.rollback()
        _raise_control_error(exc)


@router.post(
    "/{server_id}/workflow-tools",
    response_model=McpWorkflowToolResponse,
    status_code=201,
)
async def attach_mcp_workflow(
    server_id: UUID,
    payload: AttachMcpWorkflowRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        organization_id = _organization_id(current_user)
        service = McpControlPlaneService(db)
        tool = await service.attach_workflow(
            organization_id=organization_id,
            server_id=server_id,
            workflow_id=payload.workflow_id,
            actor_user_id=_actor_id(current_user),
            external_name=payload.external_name,
            description_override=payload.description_override,
            timeout_seconds=payload.timeout_seconds,
        )
        view = await service.get_workflow_tool_view(
            organization_id=organization_id,
            server_id=server_id,
            tool=tool,
        )
        await db.commit()
        return _workflow_tool_response(view)
    except McpControlPlaneError as exc:
        await db.rollback()
        _raise_control_error(exc)


@router.get("/{server_id}/workflow-tools", response_model=McpWorkflowToolListResponse)
async def list_mcp_workflow_tools(
    server_id: UUID,
    include_archived: bool = False,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        organization_id = _organization_id(current_user)
        service = McpControlPlaneService(db)
        server = await service.get_server(organization_id, server_id)
        tools = await service.list_workflow_tools(
            organization_id,
            server_id,
            include_archived=include_archived,
        )
        issues = await service.workflow_scope_issues(
            organization_id=organization_id,
            server=server,
        )
        return McpWorkflowToolListResponse(
            tools=[_workflow_tool_response(tool) for tool in tools],
            scope_issues=[_scope_issue_response(issue) for issue in issues],
        )
    except McpControlPlaneError as exc:
        _raise_control_error(exc)


@router.post(
    "/{server_id}/workflow-tools/reconcile",
    response_model=McpPublicationSummaryResponse,
)
async def reconcile_mcp_workflow_scope(
    server_id: UUID,
    payload: ReconcileMcpWorkflowScopeRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        summary = await McpControlPlaneService(db).reconcile_server_workflow_scope(
            organization_id=_organization_id(current_user),
            server_id=server_id,
            actor_user_id=_actor_id(current_user),
            expected_version=payload.expected_version,
        )
        await db.commit()
        return _publication_summary_response(summary)
    except McpControlPlaneError as exc:
        await db.rollback()
        _raise_control_error(exc)


@router.post(
    "/{server_id}/workflow-tools/{tool_id}/synchronize",
    response_model=McpWorkflowToolResponse,
)
async def synchronize_mcp_workflow(
    server_id: UUID,
    tool_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        organization_id = _organization_id(current_user)
        service = McpControlPlaneService(db)
        tool = await service.synchronize_workflow_tool(
            organization_id=organization_id,
            server_id=server_id,
            tool_id=tool_id,
            actor_user_id=_actor_id(current_user),
        )
        view = await service.get_workflow_tool_view(
            organization_id=organization_id,
            server_id=server_id,
            tool=tool,
        )
        await db.commit()
        return _workflow_tool_response(view)
    except McpControlPlaneError as exc:
        await db.rollback()
        _raise_control_error(exc)


async def _change_workflow_tool_lifecycle(
    server_id: UUID,
    tool_id: UUID,
    action: str,
    current_user: AuthResult,
    db: AsyncSession,
) -> McpWorkflowToolResponse:
    try:
        organization_id = _organization_id(current_user)
        service = McpControlPlaneService(db)
        tool = await service.change_workflow_tool_lifecycle(
            organization_id=organization_id,
            server_id=server_id,
            tool_id=tool_id,
            actor_user_id=_actor_id(current_user),
            action=action,
        )
        view = await service.get_workflow_tool_view(
            organization_id=organization_id,
            server_id=server_id,
            tool=tool,
        )
        await db.commit()
        return _workflow_tool_response(view)
    except McpControlPlaneError as exc:
        await db.rollback()
        _raise_control_error(exc)


@router.post(
    "/{server_id}/workflow-tools/{tool_id}/archive",
    response_model=McpWorkflowToolResponse,
)
async def archive_mcp_workflow_tool(
    server_id: UUID,
    tool_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    return await _change_workflow_tool_lifecycle(
        server_id, tool_id, "archive", current_user, db
    )


@router.post(
    "/{server_id}/workflow-tools/{tool_id}/restore",
    response_model=McpWorkflowToolResponse,
)
async def restore_mcp_workflow_tool(
    server_id: UUID,
    tool_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    return await _change_workflow_tool_lifecycle(
        server_id, tool_id, "restore", current_user, db
    )


@router.delete(
    "/{server_id}/workflow-tools/{tool_id}",
    response_model=McpWorkflowToolResponse,
)
async def delete_mcp_workflow_tool(
    server_id: UUID,
    tool_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    return await _change_workflow_tool_lifecycle(
        server_id, tool_id, "delete", current_user, db
    )


@router.get("/{server_id}/builtin-tools", response_model=McpBuiltinToolListResponse)
async def list_mcp_builtin_tools(
    server_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        tools = await McpControlPlaneService(db).list_builtin_tools(
            _organization_id(current_user), server_id
        )
        return McpBuiltinToolListResponse(
            tools=[_builtin_tool_response(tool) for tool in tools]
        )
    except McpControlPlaneError as exc:
        _raise_control_error(exc)


@router.put(
    "/{server_id}/builtin-tools/{tool_name}",
    response_model=McpBuiltinToolResponse,
)
async def enable_mcp_builtin_tool(
    server_id: UUID,
    tool_name: str,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        tool = await McpControlPlaneService(db).set_builtin_tool(
            organization_id=_organization_id(current_user),
            server_id=server_id,
            tool_name=tool_name,
            actor_user_id=_actor_id(current_user),
            enabled=True,
        )
        await db.commit()
        return _builtin_tool_response(tool)
    except (McpControlPlaneError, ValueError) as exc:
        await db.rollback()
        if isinstance(exc, McpControlPlaneError):
            _raise_control_error(exc)
        raise HTTPException(status_code=400, detail={"code": "INVALID_TOOL"}) from exc


@router.delete(
    "/{server_id}/builtin-tools/{tool_name}",
    response_model=McpBuiltinToolResponse,
)
async def disable_mcp_builtin_tool(
    server_id: UUID,
    tool_name: str,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        tool = await McpControlPlaneService(db).set_builtin_tool(
            organization_id=_organization_id(current_user),
            server_id=server_id,
            tool_name=tool_name,
            actor_user_id=_actor_id(current_user),
            enabled=False,
        )
        await db.commit()
        return _builtin_tool_response(tool)
    except (McpControlPlaneError, ValueError) as exc:
        await db.rollback()
        if isinstance(exc, McpControlPlaneError):
            _raise_control_error(exc)
        raise HTTPException(status_code=400, detail={"code": "INVALID_TOOL"}) from exc


async def _change_lifecycle(
    server_id: UUID,
    action: str,
    current_user: AuthResult,
    db: AsyncSession,
) -> McpServerResponse:
    try:
        organization_id = _organization_id(current_user)
        service = McpControlPlaneService(db)
        server = await service.change_server_lifecycle(
            organization_id=organization_id,
            server_id=server_id,
            actor_user_id=_actor_id(current_user),
            action=action,
        )
        summary = (
            await service.publication_summaries(
                organization_id=organization_id,
                servers=[server],
            )
        )[server.id]
        issues = await service.workflow_scope_issues(
            organization_id=organization_id,
            server=server,
        )
        await db.commit()
        return _server_response(server, summary, issues)
    except McpControlPlaneError as exc:
        await db.rollback()
        _raise_control_error(exc)


@router.post("/{server_id}/revoke", response_model=McpServerResponse)
async def revoke_mcp_server(
    server_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    return await _change_lifecycle(server_id, "revoke", current_user, db)


@router.post("/{server_id}/reactivate", response_model=McpServerResponse)
async def reactivate_mcp_server(
    server_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    return await _change_lifecycle(server_id, "reactivate", current_user, db)


@router.delete("/{server_id}", response_model=McpServerResponse)
async def delete_mcp_server(
    server_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    return await _change_lifecycle(server_id, "delete", current_user, db)
