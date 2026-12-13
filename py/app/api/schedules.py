"""
Workflow Schedules API Endpoints

CRUD endpoints for workflow schedules and execution history.
Enables users to create scheduled workflows that run periodically.
"""
from fastapi import APIRouter, Depends, HTTPException, Query
from typing import Optional, List
from uuid import UUID
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, model_validator
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from ..core.auth import organization_admin_required, AuthResult
from ..core.database import get_db
from ..services.workflow_scheduler_service import WorkflowSchedulerService
from ..models.workflow_schedule import WorkflowSchedule, WorkflowScheduleRun
from ..workers.tasks.scheduler_tasks import defer_scheduler_tick

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/schedules", tags=["Schedules"])


# ==================== Request/Response Models ====================

class CreateScheduleRequest(BaseModel):
    """Request to create a new schedule."""
    workflow_id: UUID
    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    schedule_type: str = Field(..., pattern="^(interval|cron)$")
    interval_seconds: Optional[int] = Field(None, ge=60)
    cron_expression: Optional[str] = Field(None, max_length=100)
    timezone: str = Field(default="UTC", max_length=50)
    input: Optional[dict] = Field(default_factory=dict)
    config: Optional[dict] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_timing(self):
        if self.schedule_type == "interval" and self.interval_seconds is None:
            raise ValueError("Interval schedules require interval_seconds")
        if self.schedule_type == "cron" and not (self.cron_expression or "").strip():
            raise ValueError("Cron schedules require a cron expression")
        return self


class UpdateScheduleRequest(BaseModel):
    """Request to update a schedule."""
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = None
    schedule_type: Optional[str] = Field(None, pattern="^(interval|cron)$")
    interval_seconds: Optional[int] = Field(None, ge=60)
    cron_expression: Optional[str] = Field(None, max_length=100)
    timezone: Optional[str] = Field(None, max_length=50)
    input: Optional[dict] = None
    config: Optional[dict] = None


class ScheduleResponse(BaseModel):
    """Schedule response model."""
    id: UUID
    workflow_id: UUID
    organization_id: UUID
    name: str
    description: Optional[str]
    schedule_type: str
    interval_seconds: Optional[int]
    cron_expression: Optional[str]
    timezone: str
    input: dict
    config: dict
    is_active: bool
    next_run_at: Optional[datetime]
    last_run_at: Optional[datetime]
    last_run_status: Optional[str]
    total_runs: int
    successful_runs: int
    failed_runs: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ScheduleRunResponse(BaseModel):
    """Schedule run response model."""
    id: UUID
    schedule_id: UUID
    workflow_id: Optional[UUID]
    run_id: Optional[str]
    thread_id: Optional[str]
    scheduled_at: datetime
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    duration_seconds: Optional[float]
    status: str
    error_message: Optional[str]
    triggered_by: str
    deployment_id: Optional[UUID]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ScheduleStatsResponse(BaseModel):
    """Schedule statistics response."""
    period_days: int
    total_runs: int
    successful_runs: int
    failed_runs: int
    success_rate: float
    avg_duration_seconds: Optional[float]
    min_duration_seconds: Optional[float]
    max_duration_seconds: Optional[float]


class ScheduleListResponse(BaseModel):
    """Paginated schedule list response."""
    schedules: List[ScheduleResponse]
    total: int
    limit: int
    offset: int


class RunListResponse(BaseModel):
    """Paginated run list response."""
    runs: List[ScheduleRunResponse]
    total: int
    limit: int
    offset: int


# ==================== Schedule Endpoints ====================

@router.post(
    "",
    response_model=ScheduleResponse,
    summary="Create a new schedule",
    description="Create a new scheduled workflow execution. The workflow must have a live deployment. Requires admin or owner role."
)
async def create_schedule(
    request: CreateScheduleRequest,
    auth: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """Create a new workflow schedule."""
    service = WorkflowSchedulerService(db)

    try:
        schedule = await service.create_schedule(
            workflow_id=request.workflow_id,
            organization_id=UUID(str(auth.organization_id)),
            user_id=UUID(str(auth.user_id)),
            name=request.name,
            description=request.description,
            schedule_type=request.schedule_type,
            interval_seconds=request.interval_seconds,
            cron_expression=request.cron_expression,
            timezone=request.timezone,
            input=request.input,
            config=request.config
        )

        return ScheduleResponse.model_validate(schedule)

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get(
    "",
    response_model=ScheduleListResponse,
    summary="List schedules",
    description="List all schedules for the organization."
)
async def list_schedules(
    workflow_id: Optional[UUID] = Query(None, description="Filter by workflow ID"),
    is_active: Optional[bool] = Query(None, description="Filter by active status"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    auth: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """List schedules for the organization."""
    service = WorkflowSchedulerService(db)

    schedules = await service.list_schedules(
        organization_id=UUID(str(auth.organization_id)),
        workflow_id=workflow_id,
        is_active=is_active,
        limit=limit,
        offset=offset
    )

    # Get total count (simplified - in production, use a separate count query)
    all_schedules = await service.list_schedules(
        organization_id=UUID(str(auth.organization_id)),
        workflow_id=workflow_id,
        is_active=is_active,
        limit=10000,
        offset=0
    )

    return ScheduleListResponse(
        schedules=[ScheduleResponse.model_validate(s) for s in schedules],
        total=len(all_schedules),
        limit=limit,
        offset=offset
    )


@router.get(
    "/{schedule_id}",
    response_model=ScheduleResponse,
    summary="Get schedule details",
    description="Get details of a specific schedule."
)
async def get_schedule(
    schedule_id: UUID,
    auth: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """Get a specific schedule."""
    service = WorkflowSchedulerService(db)

    schedule = await service.get_schedule(
        schedule_id=schedule_id,
        organization_id=UUID(str(auth.organization_id))
    )

    if not schedule:
        raise HTTPException(status_code=404, detail="Schedule not found")

    return ScheduleResponse.model_validate(schedule)


@router.put(
    "/{schedule_id}",
    response_model=ScheduleResponse,
    summary="Update schedule",
    description="Update a schedule's configuration. Requires admin or owner role."
)
async def update_schedule(
    schedule_id: UUID,
    request: UpdateScheduleRequest,
    auth: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """Update a schedule."""
    service = WorkflowSchedulerService(db)

    # Filter out None values
    updates = {k: v for k, v in request.model_dump().items() if v is not None}

    if not updates:
        raise HTTPException(status_code=400, detail="No updates provided")

    try:
        schedule = await service.update_schedule(
            schedule_id=schedule_id,
            organization_id=UUID(str(auth.organization_id)),
            **updates
        )

        if not schedule:
            raise HTTPException(status_code=404, detail="Schedule not found")

        return ScheduleResponse.model_validate(schedule)

    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete(
    "/{schedule_id}",
    summary="Delete schedule",
    description="Delete a schedule and all its run history. Requires admin or owner role."
)
async def delete_schedule(
    schedule_id: UUID,
    auth: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """Delete a schedule."""
    service = WorkflowSchedulerService(db)

    deleted = await service.delete_schedule(
        schedule_id=schedule_id,
        organization_id=UUID(str(auth.organization_id))
    )

    if not deleted:
        raise HTTPException(status_code=404, detail="Schedule not found")

    return {"message": "Schedule deleted successfully"}


@router.post(
    "/{schedule_id}/pause",
    response_model=ScheduleResponse,
    summary="Pause schedule",
    description="Pause a schedule to stop future executions. Requires admin or owner role."
)
async def pause_schedule(
    schedule_id: UUID,
    auth: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """Pause a schedule."""
    service = WorkflowSchedulerService(db)

    schedule = await service.pause_schedule(
        schedule_id=schedule_id,
        organization_id=UUID(str(auth.organization_id))
    )

    if not schedule:
        raise HTTPException(status_code=404, detail="Schedule not found")

    return ScheduleResponse.model_validate(schedule)


@router.post(
    "/{schedule_id}/resume",
    response_model=ScheduleResponse,
    summary="Resume schedule",
    description="Resume a paused schedule. Recalculates next run time from now. Requires admin or owner role."
)
async def resume_schedule(
    schedule_id: UUID,
    auth: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """Resume a paused schedule."""
    service = WorkflowSchedulerService(db)

    schedule = await service.resume_schedule(
        schedule_id=schedule_id,
        organization_id=UUID(str(auth.organization_id))
    )

    if not schedule:
        raise HTTPException(status_code=404, detail="Schedule not found")

    return ScheduleResponse.model_validate(schedule)


# ==================== Run History Endpoints ====================

@router.get(
    "/{schedule_id}/runs",
    response_model=RunListResponse,
    summary="List schedule runs",
    description="List execution history for a schedule."
)
async def list_runs(
    schedule_id: UUID,
    status: Optional[str] = Query(None, description="Filter by status"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    auth: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """List runs for a schedule."""
    service = WorkflowSchedulerService(db)

    # Verify schedule belongs to organization
    schedule = await service.get_schedule(
        schedule_id=schedule_id,
        organization_id=UUID(str(auth.organization_id))
    )

    if not schedule:
        raise HTTPException(status_code=404, detail="Schedule not found")

    runs = await service.list_runs(
        schedule_id=schedule_id,
        status=status,
        limit=limit,
        offset=offset
    )

    # Get total count
    all_runs = await service.list_runs(
        schedule_id=schedule_id,
        status=status,
        limit=10000,
        offset=0
    )

    return RunListResponse(
        runs=[ScheduleRunResponse.model_validate(r) for r in runs],
        total=len(all_runs),
        limit=limit,
        offset=offset
    )


@router.get(
    "/{schedule_id}/runs/stats",
    response_model=ScheduleStatsResponse,
    summary="Get schedule statistics",
    description="Get execution statistics for a schedule."
)
async def get_run_stats(
    schedule_id: UUID,
    days: int = Query(7, ge=1, le=90, description="Number of days to include"),
    auth: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """Get statistics for a schedule."""
    service = WorkflowSchedulerService(db)

    # Verify schedule belongs to organization
    schedule = await service.get_schedule(
        schedule_id=schedule_id,
        organization_id=UUID(str(auth.organization_id))
    )

    if not schedule:
        raise HTTPException(status_code=404, detail="Schedule not found")

    stats = await service.get_run_stats(
        schedule_id=schedule_id,
        days=days
    )

    return ScheduleStatsResponse(**stats)


@router.get(
    "/{schedule_id}/runs/{run_id}",
    response_model=ScheduleRunResponse,
    summary="Get run details",
    description="Get details of a specific run."
)
async def get_run(
    schedule_id: UUID,
    run_id: UUID,
    auth: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """Get a specific run."""
    service = WorkflowSchedulerService(db)

    # Verify schedule belongs to organization
    schedule = await service.get_schedule(
        schedule_id=schedule_id,
        organization_id=UUID(str(auth.organization_id))
    )

    if not schedule:
        raise HTTPException(status_code=404, detail="Schedule not found")

    run = await service.get_run(run_id=run_id)

    if not run or run.schedule_id != schedule_id:
        raise HTTPException(status_code=404, detail="Run not found")

    return ScheduleRunResponse.model_validate(run)


@router.post(
    "/{schedule_id}/runs/{run_id}/retry",
    response_model=dict,
    summary="Retry a failed run",
    description="Retry a failed run by creating a new execution. Requires admin or owner role."
)
async def retry_run(
    schedule_id: UUID,
    run_id: UUID,
    auth: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """Retry a failed run."""
    from ..workers.procrastinate_app import defer_task

    service = WorkflowSchedulerService(db)

    # Verify schedule belongs to organization
    schedule = await service.get_schedule(
        schedule_id=schedule_id,
        organization_id=UUID(str(auth.organization_id))
    )

    if not schedule:
        raise HTTPException(status_code=404, detail="Schedule not found")

    # Get the run
    run = await service.get_run(run_id=run_id)

    if not run or run.schedule_id != schedule_id:
        raise HTTPException(status_code=404, detail="Run not found")

    if run.status not in ('failed', 'cancelled'):
        raise HTTPException(
            status_code=400,
            detail=f"Can only retry failed or cancelled runs. Current status: {run.status}"
        )

    # Defer retry task
    await defer_task(
        "retry_scheduled_run",
        original_run_id=str(run_id),
        schedule_id=str(schedule_id)
    )

    return {
        "message": "Retry scheduled",
        "original_run_id": str(run_id)
    }


# ==================== Admin Endpoints ====================

@router.post(
    "/admin/trigger-tick",
    summary="Manually trigger scheduler tick",
    description="Manually trigger the scheduler tick (admin only).",
    include_in_schema=False  # Hide from public docs
)
async def trigger_scheduler_tick(
    auth: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db)
):
    """Manually trigger the scheduler tick."""
    try:
        await defer_scheduler_tick()
        return {"message": "Scheduler tick triggered"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
