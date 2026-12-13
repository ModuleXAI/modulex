"""Organization-pinned candidate discovery for MCP workflow publication."""

from __future__ import annotations

import base64
import json
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.workflow import Workflow
from app.models.workflow_deployment import WorkflowDeployment

from .limits import MAX_TOOL_DESCRIPTION_BYTES
from .publication import McpPublicationError, normalize_tool_name, prepare_workflow_interface

MAX_CANDIDATE_CURSOR_BYTES = 2_048


@dataclass(frozen=True, slots=True)
class WorkflowCandidate:
    workflow_id: uuid.UUID
    name: str
    description: str | None
    live_deployment_id: uuid.UUID
    live_deployment_version: str
    default_tool_name: str
    eligible: bool
    ineligible_reason: str | None
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class _OrganizationBoundary:
    organization_id: uuid.UUID


def encode_candidate_cursor(name: str, workflow_id: uuid.UUID) -> str:
    payload = json.dumps(
        [name, str(workflow_id)], separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def decode_candidate_cursor(cursor: str) -> tuple[str, uuid.UUID]:
    try:
        if not cursor or len(cursor.encode("utf-8")) > MAX_CANDIDATE_CURSOR_BYTES:
            raise ValueError
        padding = "=" * (-len(cursor) % 4)
        raw = base64.b64decode(cursor + padding, altchars=b"-_", validate=True)
        payload = json.loads(raw)
        if (
            not isinstance(payload, list)
            or len(payload) != 2
            or not isinstance(payload[0], str)
            or not payload[0]
        ):
            raise ValueError
        name = payload[0]
        if len(name.encode("utf-8")) > 255:
            raise ValueError
        return name, uuid.UUID(payload[1])
    except (TypeError, ValueError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid workflow candidate cursor") from exc


def _bounded_description(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    encoded = stripped.encode("utf-8")
    if len(encoded) <= MAX_TOOL_DESCRIPTION_BYTES:
        return stripped
    return encoded[:MAX_TOOL_DESCRIPTION_BYTES].decode("utf-8", errors="ignore")


async def list_workflow_candidates(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    cursor: str | None,
    limit: int,
) -> tuple[list[WorkflowCandidate], str | None]:
    """List consistent live workflow snapshots in deterministic display order."""
    if not 1 <= limit <= 100:
        raise ValueError("Workflow candidate limit must be between 1 and 100")

    normalized_name: str | None = None
    cursor_id: uuid.UUID | None = None
    if cursor is not None:
        normalized_name, cursor_id = decode_candidate_cursor(cursor)

    lowered_name = func.lower(Workflow.name)
    statement = (
        select(Workflow, WorkflowDeployment, lowered_name.label("cursor_name"))
        .join(
            WorkflowDeployment,
            and_(
                Workflow.live_deployment_id == WorkflowDeployment.id,
                Workflow.id == WorkflowDeployment.workflow_id,
                Workflow.organization_id == WorkflowDeployment.organization_id,
            ),
        )
        .where(
            Workflow.organization_id == organization_id,
            Workflow.status != "archived",
            Workflow.live_deployment_id.is_not(None),
        )
        .order_by(lowered_name, Workflow.id)
        .limit(limit + 1)
    )
    if normalized_name is not None and cursor_id is not None:
        statement = statement.where(
            or_(
                lowered_name > normalized_name,
                and_(lowered_name == normalized_name, Workflow.id > cursor_id),
            )
        )

    rows = list((await db.execute(statement)).all())
    has_more = len(rows) > limit
    rows = rows[:limit]
    boundary = _OrganizationBoundary(organization_id=organization_id)
    candidates: list[WorkflowCandidate] = []
    last_cursor_name: str | None = None
    for workflow, deployment, cursor_name in rows:
        last_cursor_name = cursor_name
        eligible = True
        ineligible_reason = None
        try:
            prepare_workflow_interface(
                server=boundary,
                workflow=workflow,
                deployment=deployment,
                requested_name=None,
                description_override=None,
                timeout_seconds=120,
            )
        except McpPublicationError:
            eligible = False
            ineligible_reason = "INVALID_TOOL_INTERFACE"

        candidates.append(
            WorkflowCandidate(
                workflow_id=workflow.id,
                name=workflow.name,
                description=_bounded_description(deployment.description),
                live_deployment_id=deployment.id,
                live_deployment_version=deployment.version,
                default_tool_name=normalize_tool_name(deployment.name or workflow.name),
                eligible=eligible,
                ineligible_reason=ineligible_reason,
                updated_at=workflow.updated_at,
            )
        )

    next_cursor = None
    if has_more and candidates and last_cursor_name is not None:
        last = candidates[-1]
        next_cursor = encode_candidate_cursor(last_cursor_name, last.workflow_id)
    return candidates, next_cursor
