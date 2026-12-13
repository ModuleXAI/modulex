"""Reconcile MCP invocations whose execution replica disappeared."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, or_, select, text, update

from app.core.database import AsyncSessionLocal
from app.models.mcp_publishing import McpInvocation, McpServer, McpWorkflowTool
from app.models.workflow import Workflow
from app.models.workflow_run import WorkflowRun
from app.services.audit_service import AuditService

from .control_plane import McpControlPlaneService
from .deployment_sync import lock_mcp_publication_scope

logger = logging.getLogger(__name__)

_ACTIVE_STATUSES = ("accepted", "running")


def indeterminate_replay() -> dict[str, Any]:
    return {
        "content": [
            {
                "type": "text",
                "text": json.dumps(
                    {
                        "error": {
                            "code": "prior_invocation_indeterminate",
                            "retryable": True,
                        }
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ),
            }
        ],
        "isError": True,
    }


async def mark_invocation_indeterminate(
    db,
    invocation: McpInvocation,
    *,
    now: datetime,
    replay: dict[str, Any] | None = None,
) -> None:
    terminal = replay or indeterminate_replay()
    invocation.status = "indeterminate"
    invocation.error_code = "prior_invocation_indeterminate"
    invocation.retryable = True
    invocation.replay_response = terminal
    invocation.output_bytes = len(
        json.dumps(terminal, ensure_ascii=False, sort_keys=True).encode("utf-8")
    )
    invocation.completed_at = now
    invocation.lease_owner = None
    invocation.lease_expires_at = None

    await db.execute(
        update(WorkflowRun)
        .where(
            WorkflowRun.mcp_invocation_id == invocation.id,
            WorkflowRun.organization_id == invocation.organization_id,
            WorkflowRun.status.in_(("pending", "running")),
        )
        .values(
            status="failed",
            error_message="reconciled: MCP invocation lease expired",
            completed_at=now,
            updated_at=now,
        )
    )
    tool_id = invocation.workflow_tool_id or invocation.builtin_tool_id
    await AuditService(db).log_mcp_event(
        organization_id=invocation.organization_id,
        operation="MCP_INVOCATION",
        actor_id=invocation.actor_user_id,
        target_id=invocation.id,
        message="MCP tool invocation reconciled after an expired lease",
        metadata={
            "status": "indeterminate",
            "error_code": "prior_invocation_indeterminate",
        },
        mcp_invocation_id=invocation.id,
        mcp_server_id=invocation.server_id,
        mcp_service_principal_id=invocation.mcp_service_principal_id,
        mcp_tool_id=tool_id,
        mcp_key_id=invocation.mcp_key_id,
        mcp_oauth_grant_id=invocation.mcp_oauth_grant_id,
        correlation_id=invocation.correlation_id,
    )


async def reconcile_expired_mcp_invocations(
    *,
    session_maker=AsyncSessionLocal,
    batch_size: int = 100,
    now: datetime | None = None,
) -> int:
    """Terminalize expired leases in bounded, skip-locked batches."""
    if not 1 <= batch_size <= 500:
        raise ValueError("batch_size must be between 1 and 500")
    point = now or datetime.now(UTC)
    try:
        async with session_maker() as db:
            await db.execute(text("SET LOCAL lock_timeout = '1s'"))
            invocations = (
                await db.execute(
                    select(McpInvocation)
                    .where(
                        McpInvocation.status.in_(_ACTIVE_STATUSES),
                        McpInvocation.lease_expires_at.is_not(None),
                        McpInvocation.lease_expires_at <= point,
                    )
                    .order_by(McpInvocation.lease_expires_at, McpInvocation.id)
                    .limit(batch_size)
                    .with_for_update(skip_locked=True)
                )
            ).scalars().all()
            for invocation in invocations:
                await mark_invocation_indeterminate(db, invocation, now=point)
            await db.commit()
            if invocations:
                logger.warning(
                    "Reconciled expired inbound MCP invocation leases",
                    extra={"reconciled_count": len(invocations)},
                )
            return len(invocations)
    except Exception:
        logger.exception("Inbound MCP lease reconciliation failed")
        return 0


def _publication_repair_candidate():
    materialized = select(McpWorkflowTool.id).where(
        McpWorkflowTool.server_id == McpServer.id,
        McpWorkflowTool.organization_id == McpServer.organization_id,
        McpWorkflowTool.workflow_id == Workflow.id,
        McpWorkflowTool.deleted_at.is_(None),
    )
    missing_scope_mapping = select(Workflow.id).where(
        Workflow.organization_id == McpServer.organization_id,
        Workflow.live_deployment_id.is_not(None),
        Workflow.status != "archived",
        ~materialized.exists(),
    )
    mapped_issue = (
        select(McpWorkflowTool.id)
        .outerjoin(
            Workflow,
            and_(
                Workflow.id == McpWorkflowTool.workflow_id,
                Workflow.organization_id == McpWorkflowTool.organization_id,
            ),
        )
        .where(
            McpWorkflowTool.server_id == McpServer.id,
            McpWorkflowTool.organization_id == McpServer.organization_id,
            McpWorkflowTool.deleted_at.is_(None),
            or_(
                McpWorkflowTool.sync_status == "stale",
                and_(
                    McpWorkflowTool.sync_status == "current",
                    or_(
                        Workflow.id.is_(None),
                        Workflow.status == "archived",
                        Workflow.live_deployment_id.is_(None),
                        Workflow.live_deployment_id
                        != McpWorkflowTool.source_deployment_id,
                        McpWorkflowTool.published_input_schema.is_(None),
                        McpWorkflowTool.schema_sha256.is_(None),
                    ),
                ),
                and_(
                    McpWorkflowTool.sync_status == "invalid",
                    Workflow.id.is_not(None),
                    Workflow.status != "archived",
                    Workflow.live_deployment_id.is_not(None),
                    or_(
                        Workflow.live_deployment_id
                        != McpWorkflowTool.source_deployment_id,
                        McpWorkflowTool.sync_error_code.in_(
                            (
                                "WORKFLOW_ARCHIVED",
                                "WORKFLOW_NOT_DEPLOYED",
                                "DEPLOYMENT_INCONSISTENT",
                                "SCOPE_INCONSISTENT",
                            )
                        ),
                    ),
                ),
            ),
        )
    )
    return or_(
        mapped_issue.exists(),
        and_(
            McpServer.workflow_scope == "all_deployed",
            missing_scope_mapping.exists(),
        ),
    )


async def reconcile_mcp_workflow_publications(
    *,
    session_maker=AsyncSessionLocal,
    batch_size: int = 20,
) -> int:
    """Repair bounded publication drift from canonical PostgreSQL state."""
    if not 1 <= batch_size <= 100:
        raise ValueError("batch_size must be between 1 and 100")

    try:
        async with session_maker() as db:
            organization_ids = list(
                (
                    await db.execute(
                        select(McpServer.organization_id)
                        .where(
                            McpServer.deleted_at.is_(None),
                            _publication_repair_candidate(),
                        )
                        .distinct()
                        .order_by(McpServer.organization_id)
                        .limit(batch_size)
                    )
                )
                .scalars()
                .all()
            )
    except Exception:
        logger.exception("Inbound MCP publication candidate scan failed")
        return 0

    repaired = 0
    inspected = 0
    for organization_id in organization_ids:
        if inspected >= batch_size:
            break
        try:
            async with session_maker() as db:
                await lock_mcp_publication_scope(db, organization_id)
                servers = list(
                    (
                        await db.execute(
                            select(McpServer)
                            .where(
                                McpServer.organization_id == organization_id,
                                McpServer.deleted_at.is_(None),
                                _publication_repair_candidate(),
                            )
                            .order_by(McpServer.id)
                            .limit(batch_size - inspected)
                            .with_for_update(skip_locked=True)
                        )
                    )
                    .scalars()
                    .all()
                )
                service = McpControlPlaneService(db)
                for server in servers:
                    before_version = server.version
                    await service.reconcile_server_workflow_scope(
                        organization_id=organization_id,
                        server_id=server.id,
                        actor_user_id=None,
                        expected_version=before_version,
                        audit_noop=False,
                    )
                    inspected += 1
                    if server.version != before_version:
                        repaired += 1
                await db.commit()
        except Exception:
            logger.exception(
                "Inbound MCP publication repair failed",
                extra={"organization_id": str(organization_id)},
            )
    if repaired:
        logger.info(
            "Repaired inbound MCP workflow publications",
            extra={"repaired_server_count": repaired},
        )
    return repaired
