"""Workflow Runs API — FE-facing read endpoints for durable run history.

Reads the ``workflow_runs`` table (composer Track C persistence). Two
profiles:
- ``GET /workflow-runs``        — org-scoped history list, preview-optimized
  (light columns only; ``workflow_id`` filter serves per-workflow history).
- ``GET /workflow-runs/{id}``   — full run record incl. input/output.

The composer ``#workflow_run`` resolver (durable-first + Redis-enrich) is a
separate Track C concern and is NOT implemented here.

Tenant isolation: this codebase has no RLS, so every query pins
``organization_id`` (from AuthResult). A cross-tenant id returns 404.
"""
from datetime import datetime
from typing import Any, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.auth import organization_admin_required, AuthResult
from ..core.database import get_db
from ..services import workflow_run_service as runs

router = APIRouter(prefix="/workflow-runs", tags=["Workflow Runs"])


class WorkflowRunListItem(BaseModel):
    """Preview-optimized list row (no heavy JSONB)."""
    id: UUID
    run_id: str
    workflow_id: Optional[UUID]
    trigger_type: str
    is_ad_hoc: bool
    status: str
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    duration_seconds: Optional[float]
    error_message: Optional[str]
    created_at: datetime
    has_output: bool


class WorkflowRunListResponse(BaseModel):
    runs: List[WorkflowRunListItem]
    has_more: bool   # true if another page exists at offset+limit (no COUNT(*))
    limit: int
    offset: int


class WorkflowRunDetail(BaseModel):
    """Full run record incl. input/output snapshots."""
    id: UUID
    run_id: str
    organization_id: UUID
    workflow_id: Optional[UUID]
    trigger_type: str
    is_ad_hoc: bool
    status: str
    user_id: Optional[UUID]
    api_key_id: Optional[UUID]
    schedule_id: Optional[UUID]
    composer_chat_id: Optional[UUID]
    thread_id: Optional[str]
    chat_id: Optional[UUID]
    deployment_id: Optional[UUID]
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    duration_seconds: Optional[float]
    error_message: Optional[str]
    input_snapshot: Optional[Any]
    output_summary: Optional[Any]
    created_at: datetime
    updated_at: datetime


@router.get(
    "",
    response_model=WorkflowRunListResponse,
    summary="List workflow runs",
    description="Org-scoped run history, newest first (preview-optimized). "
                "Pass workflow_id for per-workflow history; filter by status/trigger_type.",
)
async def list_workflow_runs(
    workflow_id: Optional[UUID] = Query(None, description="Filter to a single workflow"),
    status: Optional[str] = Query(None, description="Filter by run status"),
    trigger_type: Optional[str] = Query(None, description="Filter by trigger type"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    auth: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    rows, has_more = await runs.list_runs(
        db,
        organization_id=auth.organization_id,
        workflow_id=workflow_id,
        status=status,
        trigger_type=trigger_type,
        limit=limit,
        offset=offset,
    )
    return WorkflowRunListResponse(
        runs=[WorkflowRunListItem(**r) for r in rows],
        has_more=has_more,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{run_pk}",
    response_model=WorkflowRunDetail,
    summary="Get workflow run detail",
    description="Full run record incl. input/output. 404 if not in the caller's organization.",
)
async def get_workflow_run(
    run_pk: UUID,
    auth: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    row = await runs.get_run(db, organization_id=auth.organization_id, run_pk=run_pk)
    if not row:
        raise HTTPException(status_code=404, detail="Workflow run not found")
    return WorkflowRunDetail(**row)
