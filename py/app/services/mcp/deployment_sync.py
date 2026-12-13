"""Keep published workflow interfaces aligned with authoritative deployments."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.mcp_publishing import McpBuiltinTool, McpServer, McpWorkflowTool
from app.models.workflow import Workflow
from app.models.workflow_deployment import WorkflowDeployment
from app.services.audit_service import AuditService

from .limits import MAX_ACTIVE_TOOLS_PER_SERVER
from .publication import (
    McpPublicationError,
    apply_current_interface,
    apply_invalid_interface,
    new_workflow_mapping,
    prepare_workflow_interface,
    scope_managed_tool_name,
)


@dataclass(frozen=True, slots=True)
class WorkflowPublicationTransitionSummary:
    """Bounded outcome of one authoritative workflow lifecycle transition."""

    created: int
    updated: int
    invalid: int
    unmaterialized: int
    affected_server_ids: tuple[uuid.UUID, ...]


@dataclass(frozen=True, slots=True)
class _AuditEvent:
    operation: str
    server_id: uuid.UUID
    tool_id: uuid.UUID | None
    status: str
    error_code: str | None


async def lock_mcp_publication_scope(
    db: AsyncSession,
    organization_id: uuid.UUID,
) -> None:
    """Acquire the common first lock for control-plane and deployment mutations."""
    await db.execute(text("SET LOCAL lock_timeout = '2s'"))
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:scope, 0))"),
        {"scope": f"mcp-publication-org:{organization_id}"},
    )


def _mapping_signature(tool: McpWorkflowTool) -> tuple:
    return (
        tool.source_deployment_id,
        tool.external_name,
        tool.published_description,
        tool.published_input_schema,
        tool.schema_sha256,
        tool.sync_status,
        tool.sync_error_code,
    )


def _invalid_error_code(
    *,
    workflow: Workflow,
    live_deployment: WorkflowDeployment | None,
    organization_id: uuid.UUID,
) -> str | None:
    if workflow.status == "archived":
        return "WORKFLOW_ARCHIVED"
    if workflow.live_deployment_id is None or live_deployment is None:
        return "WORKFLOW_NOT_DEPLOYED"
    if (
        workflow.organization_id != organization_id
        or live_deployment.organization_id != organization_id
        or live_deployment.workflow_id != workflow.id
        or live_deployment.id != workflow.live_deployment_id
    ):
        return "DEPLOYMENT_INCONSISTENT"
    return None


async def transition_workflow_publications(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    workflow: Workflow,
    live_deployment: WorkflowDeployment | None,
    actor_user_id: uuid.UUID | None,
    cause: str,
) -> WorkflowPublicationTransitionSummary:
    """Advance every covered tool inside the workflow mutation transaction.

    The caller must acquire the organization publication advisory lock before locking the
    workflow row. PostgreSQL errors propagate so the workflow and publication changes roll
    back together. Invalid external interfaces are data state, not transaction failures.
    """
    if workflow.organization_id != organization_id:
        raise ValueError("Workflow organization does not match publication scope")

    existing_publication = select(McpWorkflowTool.id).where(
        McpWorkflowTool.server_id == McpServer.id,
        McpWorkflowTool.organization_id == organization_id,
        McpWorkflowTool.workflow_id == workflow.id,
        McpWorkflowTool.deleted_at.is_(None),
    )
    servers = list(
        (
            await db.execute(
                select(McpServer)
                .where(
                    McpServer.organization_id == organization_id,
                    McpServer.deleted_at.is_(None),
                    or_(
                        McpServer.workflow_scope == "all_deployed",
                        existing_publication.exists(),
                    ),
                )
                .order_by(McpServer.id)
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    if not servers:
        return WorkflowPublicationTransitionSummary(0, 0, 0, 0, ())

    server_ids = [server.id for server in servers]
    mappings = list(
        (
            await db.execute(
                select(McpWorkflowTool)
                .where(
                    McpWorkflowTool.organization_id == organization_id,
                    McpWorkflowTool.server_id.in_(server_ids),
                    McpWorkflowTool.deleted_at.is_(None),
                )
                .order_by(McpWorkflowTool.server_id, McpWorkflowTool.id)
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )
    builtins = list(
        (
            await db.execute(
                select(McpBuiltinTool)
                .where(
                    McpBuiltinTool.organization_id == organization_id,
                    McpBuiltinTool.server_id.in_(server_ids),
                    McpBuiltinTool.deleted_at.is_(None),
                )
                .order_by(McpBuiltinTool.server_id, McpBuiltinTool.id)
                .with_for_update()
            )
        )
        .scalars()
        .all()
    )

    now = datetime.now(UTC)
    invalid_code = _invalid_error_code(
        workflow=workflow,
        live_deployment=live_deployment,
        organization_id=organization_id,
    )
    mappings_by_server: dict[uuid.UUID, list[McpWorkflowTool]] = {
        server.id: [] for server in servers
    }
    builtins_by_server: dict[uuid.UUID, list[McpBuiltinTool]] = {
        server.id: [] for server in servers
    }
    for mapping in mappings:
        mappings_by_server[mapping.server_id].append(mapping)
    for builtin in builtins:
        builtins_by_server[builtin.server_id].append(builtin)

    created = 0
    updated = 0
    invalid = 0
    unmaterialized = 0
    changed_server_ids: set[uuid.UUID] = set()
    audit_events: list[_AuditEvent] = []

    for server in servers:
        server_mappings = mappings_by_server[server.id]
        workflow_tool = next(
            (mapping for mapping in server_mappings if mapping.workflow_id == workflow.id),
            None,
        )
        if workflow_tool is not None:
            before = _mapping_signature(workflow_tool)
            tool_error = invalid_code
            interface = None
            if workflow_tool.management_mode != server.workflow_scope:
                tool_error = "SCOPE_INCONSISTENT"
            elif tool_error is None and live_deployment is not None:
                try:
                    interface = prepare_workflow_interface(
                        server=server,
                        workflow=workflow,
                        deployment=live_deployment,
                        requested_name=workflow_tool.external_name,
                        description_override=(
                            workflow_tool.published_description
                            if workflow_tool.description_overridden
                            else None
                        ),
                        timeout_seconds=workflow_tool.timeout_seconds,
                    )
                except McpPublicationError:
                    tool_error = "INVALID_TOOL_INTERFACE"

            if tool_error is not None:
                deployment_id = (
                    live_deployment.id
                    if live_deployment is not None
                    and live_deployment.organization_id == organization_id
                    and live_deployment.workflow_id == workflow.id
                    else None
                )
                desired = (
                    deployment_id or workflow_tool.source_deployment_id,
                    workflow_tool.external_name,
                    workflow_tool.published_description,
                    None,
                    None,
                    "invalid",
                    tool_error,
                )
                if desired != before:
                    apply_invalid_interface(
                        workflow_tool,
                        deployment_id=deployment_id,
                        error_code=tool_error,
                        now=now,
                    )
                    invalid += 1
                    changed_server_ids.add(server.id)
                    audit_events.append(
                        _AuditEvent(
                            operation="MCP_WORKFLOW_PUBLICATION_INVALID",
                            server_id=server.id,
                            tool_id=workflow_tool.id,
                            status="invalid",
                            error_code=tool_error,
                        )
                    )
            elif interface is not None:
                desired = (
                    live_deployment.id,
                    interface.external_name,
                    interface.description,
                    interface.input_schema,
                    interface.schema_sha256,
                    "current",
                    None,
                )
                if desired != before:
                    apply_current_interface(
                        workflow_tool,
                        interface=interface,
                        deployment_id=live_deployment.id,
                        now=now,
                    )
                    updated += 1
                    changed_server_ids.add(server.id)
                    audit_events.append(
                        _AuditEvent(
                            operation="MCP_WORKFLOW_AUTO_UPDATED",
                            server_id=server.id,
                            tool_id=workflow_tool.id,
                            status="current",
                            error_code=None,
                        )
                    )
            continue

        if (
            server.workflow_scope != "all_deployed"
            or invalid_code is not None
            or live_deployment is None
        ):
            continue

        occupied_names = {
            mapping.external_name
            for mapping in server_mappings
            if mapping.archived_at is None
        }
        occupied_names.update(
            builtin.tool_name
            for builtin in builtins_by_server[server.id]
            if builtin.archived_at is None
        )
        if len(server_mappings) + len(builtins_by_server[server.id]) >= (
            MAX_ACTIVE_TOOLS_PER_SERVER
        ):
            unmaterialized += 1
            audit_events.append(
                _AuditEvent(
                    operation="MCP_WORKFLOW_PUBLICATION_INVALID",
                    server_id=server.id,
                    tool_id=None,
                    status="unmaterialized",
                    error_code="TOOL_LIMIT_REACHED",
                )
            )
            continue

        external_name = scope_managed_tool_name(
            live_deployment.name or workflow.name,
            workflow.id,
            occupied_names=occupied_names,
        )
        try:
            interface = prepare_workflow_interface(
                server=server,
                workflow=workflow,
                deployment=live_deployment,
                requested_name=external_name,
                description_override=None,
                timeout_seconds=120,
            )
        except McpPublicationError:
            workflow_tool = McpWorkflowTool(
                id=uuid.uuid4(),
                server_id=server.id,
                organization_id=organization_id,
                management_mode="all_deployed",
                workflow_id=workflow.id,
                source_deployment_id=live_deployment.id,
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
            invalid += 1
            event_operation = "MCP_WORKFLOW_PUBLICATION_INVALID"
            event_status = "invalid"
            event_error = "INVALID_TOOL_INTERFACE"
        else:
            workflow_tool = new_workflow_mapping(
                server=server,
                workflow=workflow,
                deployment=live_deployment,
                interface=interface,
                actor_user_id=actor_user_id,
                description_overridden=False,
                timeout_seconds=120,
                management_mode="all_deployed",
            )
            workflow_tool.synced_at = now
            workflow_tool.created_at = now
            workflow_tool.updated_at = now
            created += 1
            event_operation = "MCP_WORKFLOW_AUTO_PUBLISHED"
            event_status = "current"
            event_error = None
        db.add(workflow_tool)
        server_mappings.append(workflow_tool)
        changed_server_ids.add(server.id)
        audit_events.append(
            _AuditEvent(
                operation=event_operation,
                server_id=server.id,
                tool_id=workflow_tool.id,
                status=event_status,
                error_code=event_error,
            )
        )

    for server in servers:
        if server.id in changed_server_ids:
            server.version += 1
            server.updated_at = now

    if changed_server_ids:
        await db.flush()
    for event in audit_events:
        await AuditService(db).log_mcp_event(
            organization_id=organization_id,
            operation=event.operation,
            actor_id=actor_user_id,
            target_id=event.tool_id or event.server_id,
            message="Synchronized MCP workflow publication",
            metadata={
                "server_id": str(event.server_id),
                "workflow_id": str(workflow.id),
                "cause": cause[:64],
                "status": event.status,
                "error_code": event.error_code,
            },
            mcp_server_id=event.server_id,
            mcp_service_principal_id=event.server_id,
            mcp_tool_id=event.tool_id,
        )
    if audit_events:
        await db.flush()

    return WorkflowPublicationTransitionSummary(
        created=created,
        updated=updated,
        invalid=invalid,
        unmaterialized=unmaterialized,
        affected_server_ids=tuple(sorted(changed_server_ids, key=str)),
    )
