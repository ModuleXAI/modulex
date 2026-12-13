"""Admin-only deployed-workflow candidates for MCP server creation."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthResult, organization_admin_required
from app.core.database import get_db
from app.services.mcp.readiness import require_mcp_schema_ready
from app.services.mcp.workflow_candidates import list_workflow_candidates

router = APIRouter(
    prefix="/mcp/workflow-candidates",
    tags=["MCP publishing"],
    dependencies=[Depends(require_mcp_schema_ready)],
)


class WorkflowCandidateResponse(BaseModel):
    workflow_id: str
    name: str
    description: str | None
    live_deployment_id: str
    live_deployment_version: str
    default_tool_name: str
    eligible: bool
    ineligible_reason: str | None
    updated_at: datetime


class WorkflowCandidateListResponse(BaseModel):
    items: list[WorkflowCandidateResponse]
    next_cursor: str | None


def _organization_id(current_user: AuthResult) -> UUID:
    if not current_user.current_organization_id:
        raise HTTPException(status_code=403, detail="Organization context is required")
    return UUID(current_user.current_organization_id)


@router.get("", response_model=WorkflowCandidateListResponse)
async def get_workflow_candidates(
    cursor: str | None = Query(default=None, max_length=2_048),
    limit: int = Query(default=50, ge=1, le=100),
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
) -> WorkflowCandidateListResponse:
    try:
        candidates, next_cursor = await list_workflow_candidates(
            db,
            organization_id=_organization_id(current_user),
            cursor=cursor,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_CURSOR", "message": str(exc)},
        ) from exc

    return WorkflowCandidateListResponse(
        items=[
            WorkflowCandidateResponse(
                workflow_id=str(candidate.workflow_id),
                name=candidate.name,
                description=candidate.description,
                live_deployment_id=str(candidate.live_deployment_id),
                live_deployment_version=candidate.live_deployment_version,
                default_tool_name=candidate.default_tool_name,
                eligible=candidate.eligible,
                ineligible_reason=candidate.ineligible_reason,
                updated_at=candidate.updated_at,
            )
            for candidate in candidates
        ],
        next_cursor=next_cursor,
    )
