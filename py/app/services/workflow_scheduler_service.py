"""
Workflow Scheduler Service

Manages scheduled workflow executions with cron/interval support.
Handles schedule CRUD, next_run_at calculation, and execution triggering.
"""
import logging
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone, timedelta
from uuid import UUID
import pytz

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, and_, func
from sqlalchemy.orm import selectinload

from croniter import croniter

from ..models.workflow_schedule import WorkflowSchedule, WorkflowScheduleRun
from ..models.workflow import Workflow
from ..models.workflow_deployment import WorkflowDeployment

logger = logging.getLogger(__name__)


class WorkflowSchedulerService:
    """Service for managing workflow schedules and triggering executions."""

    def __init__(self, db: AsyncSession):
        self.db = db

    # ==================== Schedule CRUD ====================

    async def create_schedule(
        self,
        workflow_id: UUID,
        organization_id: UUID,
        user_id: UUID,
        name: str,
        schedule_type: str,
        interval_seconds: Optional[int] = None,
        cron_expression: Optional[str] = None,
        timezone: str = "UTC",
        description: Optional[str] = None,
        input: Optional[Dict[str, Any]] = None,
        config: Optional[Dict[str, Any]] = None
    ) -> WorkflowSchedule:
        """
        Create a new workflow schedule.

        Args:
            workflow_id: ID of the workflow to schedule
            organization_id: Organization ID
            user_id: Creating user ID
            name: Schedule name
            schedule_type: 'interval' or 'cron'
            interval_seconds: Seconds between runs (for interval type, min 60)
            cron_expression: Cron expression (for cron type)
            timezone: Timezone for cron evaluation (default: UTC)
            description: Optional description
            input: Optional input override for workflow
            config: Optional config override

        Returns:
            Created WorkflowSchedule

        Raises:
            ValueError: If schedule configuration is invalid
        """
        # Validate workflow exists, belongs to the caller's organization, and has
        # a live deployment. Loading by primary key alone would let a caller attach
        # a schedule to — and thereby repeatedly execute — another organization's
        # workflow (cross-tenant IDOR). Treat a foreign workflow as "not found" so
        # its existence is not leaked.
        workflow = await self.db.get(Workflow, workflow_id)
        if not workflow or workflow.organization_id != organization_id:
            raise ValueError(f"Workflow {workflow_id} not found")

        if not workflow.live_deployment_id:
            raise ValueError(
                f"Workflow {workflow_id} has no live deployment. "
                "Deploy the workflow before creating a schedule."
            )

        # Validate schedule type
        if schedule_type not in ('interval', 'cron'):
            raise ValueError(f"Invalid schedule_type: {schedule_type}")

        # Validate interval
        if schedule_type == 'interval':
            if not interval_seconds or interval_seconds < 60:
                raise ValueError("interval_seconds must be >= 60")

        # Validate cron expression
        if schedule_type == 'cron':
            if not cron_expression:
                raise ValueError("cron_expression is required for cron schedule")
            try:
                # Validate cron expression
                croniter(cron_expression)
            except Exception as e:
                raise ValueError(f"Invalid cron expression: {e}")

        # Validate timezone
        try:
            pytz.timezone(timezone)
        except Exception:
            raise ValueError(f"Invalid timezone: {timezone}")

        # Calculate first next_run_at
        next_run_at = self._calculate_next_run(
            schedule_type=schedule_type,
            interval_seconds=interval_seconds,
            cron_expression=cron_expression,
            timezone=timezone,
            last_run_at=None
        )

        # Create schedule
        schedule = WorkflowSchedule(
            workflow_id=workflow_id,
            organization_id=organization_id,
            created_by=user_id,
            name=name,
            description=description,
            schedule_type=schedule_type,
            interval_seconds=interval_seconds,
            cron_expression=cron_expression,
            timezone=timezone,
            input=input or {},
            config=config or {},
            is_active=True,
            next_run_at=next_run_at
        )

        self.db.add(schedule)
        await self.db.commit()
        await self.db.refresh(schedule)

        logger.info(
            f"Created schedule {schedule.id} for workflow {workflow_id}, "
            f"next_run_at: {next_run_at}"
        )

        return schedule

    async def get_schedule(
        self,
        schedule_id: UUID,
        organization_id: Optional[UUID] = None
    ) -> Optional[WorkflowSchedule]:
        """Get a schedule by ID, optionally filtered by organization."""
        query = select(WorkflowSchedule).where(WorkflowSchedule.id == schedule_id)

        if organization_id:
            query = query.where(WorkflowSchedule.organization_id == organization_id)

        result = await self.db.execute(query)
        return result.scalar_one_or_none()

    async def list_schedules(
        self,
        organization_id: UUID,
        workflow_id: Optional[UUID] = None,
        is_active: Optional[bool] = None,
        limit: int = 50,
        offset: int = 0
    ) -> List[WorkflowSchedule]:
        """List schedules for an organization."""
        query = select(WorkflowSchedule).where(
            WorkflowSchedule.organization_id == organization_id
        )

        if workflow_id:
            query = query.where(WorkflowSchedule.workflow_id == workflow_id)

        if is_active is not None:
            query = query.where(WorkflowSchedule.is_active == is_active)

        query = query.order_by(WorkflowSchedule.created_at.desc())
        query = query.limit(limit).offset(offset)

        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def update_schedule(
        self,
        schedule_id: UUID,
        organization_id: UUID,
        **updates
    ) -> Optional[WorkflowSchedule]:
        """Update a schedule."""
        schedule = await self.get_schedule(schedule_id, organization_id)
        if not schedule:
            return None

        # Validate updates
        if 'schedule_type' in updates:
            schedule_type = updates['schedule_type']
            if schedule_type not in ('interval', 'cron'):
                raise ValueError(f"Invalid schedule_type: {schedule_type}")

        if 'interval_seconds' in updates:
            if updates['interval_seconds'] and updates['interval_seconds'] < 60:
                raise ValueError("interval_seconds must be >= 60")

        if 'cron_expression' in updates:
            cron_expr = updates['cron_expression']
            if cron_expr:
                try:
                    croniter(cron_expr)
                except Exception as e:
                    raise ValueError(f"Invalid cron expression: {e}")

        if 'timezone' in updates:
            try:
                pytz.timezone(updates['timezone'])
            except Exception:
                raise ValueError(f"Invalid timezone: {updates['timezone']}")

        # Apply updates
        for key, value in updates.items():
            if hasattr(schedule, key):
                setattr(schedule, key, value)

        # Recalculate next_run_at if schedule config changed
        recalc_fields = {'schedule_type', 'interval_seconds', 'cron_expression', 'timezone'}
        if recalc_fields.intersection(updates.keys()):
            schedule.next_run_at = self._calculate_next_run(
                schedule_type=schedule.schedule_type,
                interval_seconds=schedule.interval_seconds,
                cron_expression=schedule.cron_expression,
                timezone=schedule.timezone,
                last_run_at=schedule.last_run_at
            )

        schedule.updated_at = datetime.now(timezone.utc)
        await self.db.commit()
        await self.db.refresh(schedule)

        return schedule

    async def delete_schedule(
        self,
        schedule_id: UUID,
        organization_id: UUID
    ) -> bool:
        """Delete a schedule."""
        schedule = await self.get_schedule(schedule_id, organization_id)
        if not schedule:
            return False

        await self.db.delete(schedule)
        await self.db.commit()

        logger.info(f"Deleted schedule {schedule_id}")
        return True

    async def pause_schedule(
        self,
        schedule_id: UUID,
        organization_id: UUID
    ) -> Optional[WorkflowSchedule]:
        """Pause a schedule (set is_active=False)."""
        return await self.update_schedule(
            schedule_id,
            organization_id,
            is_active=False
        )

    async def resume_schedule(
        self,
        schedule_id: UUID,
        organization_id: UUID
    ) -> Optional[WorkflowSchedule]:
        """Resume a paused schedule and recalculate next_run_at."""
        schedule = await self.get_schedule(schedule_id, organization_id)
        if not schedule:
            return None

        # Recalculate next_run_at from now
        schedule.next_run_at = self._calculate_next_run(
            schedule_type=schedule.schedule_type,
            interval_seconds=schedule.interval_seconds,
            cron_expression=schedule.cron_expression,
            timezone=schedule.timezone,
            last_run_at=None  # Calculate from now
        )
        schedule.is_active = True
        schedule.updated_at = datetime.now(timezone.utc)

        await self.db.commit()
        await self.db.refresh(schedule)

        return schedule

    # ==================== Execution ====================

    async def get_due_schedules(
        self,
        limit: int = 100
    ) -> List[WorkflowSchedule]:
        """
        Get schedules that are due for execution.

        Uses SELECT FOR UPDATE SKIP LOCKED for distributed locking.
        This ensures multiple workers can safely process schedules
        without double-execution.

        Args:
            limit: Maximum number of schedules to return (batch size)

        Returns:
            List of due schedules (locked for update)
        """
        now = datetime.now(timezone.utc)

        query = (
            select(WorkflowSchedule)
            .where(
                and_(
                    WorkflowSchedule.is_active == True,
                    WorkflowSchedule.next_run_at <= now
                )
            )
            .order_by(WorkflowSchedule.next_run_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )

        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def process_schedule(
        self,
        schedule: WorkflowSchedule
    ) -> WorkflowScheduleRun:
        """
        Process a single due schedule.

        Creates a run record, gets deployment schema, and prepares for execution.
        Does NOT execute the workflow - that's done by Procrastinate task.

        Args:
            schedule: The schedule to process

        Returns:
            Created WorkflowScheduleRun (status: pending)
        """
        now = datetime.now(timezone.utc)

        # Get workflow
        workflow = await self.db.get(Workflow, schedule.workflow_id)
        if not workflow:
            logger.error(f"Workflow {schedule.workflow_id} not found for schedule {schedule.id}")
            # Create skipped run
            return await self._create_run(
                schedule=schedule,
                status='skipped',
                error_message=f"Workflow {schedule.workflow_id} not found"
            )

        # Check live deployment
        if not workflow.live_deployment_id:
            logger.error(f"Workflow {schedule.workflow_id} has no live deployment")
            return await self._create_run(
                schedule=schedule,
                status='skipped',
                error_message="Workflow has no live deployment"
            )

        # Create pending run record
        run = await self._create_run(
            schedule=schedule,
            status='pending',
            deployment_id=workflow.live_deployment_id
        )

        # Update schedule state
        schedule.last_run_at = now
        schedule.total_runs += 1
        schedule.next_run_at = self._calculate_next_run(
            schedule_type=schedule.schedule_type,
            interval_seconds=schedule.interval_seconds,
            cron_expression=schedule.cron_expression,
            timezone=schedule.timezone,
            last_run_at=now
        )

        await self.db.commit()

        logger.info(
            f"Processed schedule {schedule.id}, created run {run.id}, "
            f"next_run_at: {schedule.next_run_at}"
        )

        return run

    async def update_run_started(
        self,
        run_id: UUID,
        workflow_run_id: str,
        thread_id: str,
        chat_id: Optional[UUID] = None
    ) -> None:
        """Mark a run as started with workflow execution details."""
        await self.db.execute(
            update(WorkflowScheduleRun)
            .where(WorkflowScheduleRun.id == run_id)
            .values(
                status='running',
                started_at=datetime.now(timezone.utc),
                run_id=workflow_run_id,
                thread_id=thread_id,
                chat_id=chat_id
            )
        )
        await self.db.commit()

    async def update_run_completed(
        self,
        run_id: UUID,
        status: str,
        error_message: Optional[str] = None,
        output_summary: Optional[Dict[str, Any]] = None
    ) -> None:
        """Mark a run as completed (succeeded/failed/cancelled)."""
        now = datetime.now(timezone.utc)

        # Get run to calculate duration
        run = await self.db.get(WorkflowScheduleRun, run_id)
        if not run:
            return

        duration = None
        if run.started_at:
            duration = (now - run.started_at).total_seconds()

        await self.db.execute(
            update(WorkflowScheduleRun)
            .where(WorkflowScheduleRun.id == run_id)
            .values(
                status=status,
                completed_at=now,
                duration_seconds=duration,
                error_message=error_message,
                output_summary=output_summary
            )
        )

        # Update schedule statistics
        if run.schedule_id:
            schedule = await self.db.get(WorkflowSchedule, run.schedule_id)
            if schedule:
                schedule.last_run_status = status
                schedule.last_run_id = run.run_id
                if status == 'succeeded':
                    schedule.successful_runs += 1
                elif status == 'failed':
                    schedule.failed_runs += 1

        await self.db.commit()

    # ==================== Run History ====================

    async def list_runs(
        self,
        schedule_id: UUID,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0
    ) -> List[WorkflowScheduleRun]:
        """List runs for a schedule."""
        query = (
            select(WorkflowScheduleRun)
            .where(WorkflowScheduleRun.schedule_id == schedule_id)
        )

        if status:
            query = query.where(WorkflowScheduleRun.status == status)

        query = query.order_by(WorkflowScheduleRun.scheduled_at.desc())
        query = query.limit(limit).offset(offset)

        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def get_run(
        self,
        run_id: UUID
    ) -> Optional[WorkflowScheduleRun]:
        """Get a specific run by ID."""
        return await self.db.get(WorkflowScheduleRun, run_id)

    async def get_run_stats(
        self,
        schedule_id: UUID,
        days: int = 7
    ) -> Dict[str, Any]:
        """Get execution statistics for a schedule."""
        since = datetime.now(timezone.utc) - timedelta(days=days)

        # Total runs in period
        total_result = await self.db.execute(
            select(func.count(WorkflowScheduleRun.id))
            .where(
                and_(
                    WorkflowScheduleRun.schedule_id == schedule_id,
                    WorkflowScheduleRun.scheduled_at >= since
                )
            )
        )
        total_runs = total_result.scalar() or 0

        # Successful runs
        success_result = await self.db.execute(
            select(func.count(WorkflowScheduleRun.id))
            .where(
                and_(
                    WorkflowScheduleRun.schedule_id == schedule_id,
                    WorkflowScheduleRun.scheduled_at >= since,
                    WorkflowScheduleRun.status == 'succeeded'
                )
            )
        )
        successful_runs = success_result.scalar() or 0

        # Failed runs
        failed_result = await self.db.execute(
            select(func.count(WorkflowScheduleRun.id))
            .where(
                and_(
                    WorkflowScheduleRun.schedule_id == schedule_id,
                    WorkflowScheduleRun.scheduled_at >= since,
                    WorkflowScheduleRun.status == 'failed'
                )
            )
        )
        failed_runs = failed_result.scalar() or 0

        # Average duration (successful runs only)
        duration_result = await self.db.execute(
            select(
                func.avg(WorkflowScheduleRun.duration_seconds),
                func.min(WorkflowScheduleRun.duration_seconds),
                func.max(WorkflowScheduleRun.duration_seconds)
            )
            .where(
                and_(
                    WorkflowScheduleRun.schedule_id == schedule_id,
                    WorkflowScheduleRun.scheduled_at >= since,
                    WorkflowScheduleRun.status == 'succeeded',
                    WorkflowScheduleRun.duration_seconds.isnot(None)
                )
            )
        )
        duration_row = duration_result.fetchone()

        success_rate = (successful_runs / total_runs * 100) if total_runs > 0 else 0

        return {
            "period_days": days,
            "total_runs": total_runs,
            "successful_runs": successful_runs,
            "failed_runs": failed_runs,
            "success_rate": round(success_rate, 2),
            "avg_duration_seconds": round(duration_row[0], 2) if duration_row[0] else None,
            "min_duration_seconds": round(duration_row[1], 2) if duration_row[1] else None,
            "max_duration_seconds": round(duration_row[2], 2) if duration_row[2] else None
        }

    # ==================== Private Methods ====================

    def _calculate_next_run(
        self,
        schedule_type: str,
        interval_seconds: Optional[int],
        cron_expression: Optional[str],
        timezone: str,
        last_run_at: Optional[datetime]
    ) -> datetime:
        """Calculate the next run time based on schedule configuration."""
        from datetime import timezone as dt_timezone
        now = datetime.now(dt_timezone.utc)
        base_time = last_run_at or now

        if schedule_type == 'interval':
            # Simple interval: add seconds to last run (or now)
            next_run = base_time + timedelta(seconds=interval_seconds)

            # If next_run is in the past (e.g., schedule was paused), calculate from now
            if next_run < now:
                next_run = now + timedelta(seconds=interval_seconds)

            return next_run

        elif schedule_type == 'cron':
            # Cron-based: use croniter
            tz = pytz.timezone(timezone)

            # Convert base_time to user's timezone for cron evaluation
            if base_time.tzinfo is None:
                base_time = base_time.replace(tzinfo=dt_timezone.utc)

            base_time_local = base_time.astimezone(tz)

            # Get next occurrence
            cron = croniter(cron_expression, base_time_local)
            next_run_local = cron.get_next(datetime)

            # Convert back to UTC
            next_run_utc = next_run_local.astimezone(dt_timezone.utc)

            return next_run_utc

        else:
            raise ValueError(f"Unknown schedule_type: {schedule_type}")

    async def _create_run(
        self,
        schedule: WorkflowSchedule,
        status: str,
        error_message: Optional[str] = None,
        deployment_id: Optional[UUID] = None
    ) -> WorkflowScheduleRun:
        """Create a new run record."""
        now = datetime.now(timezone.utc)

        run = WorkflowScheduleRun(
            schedule_id=schedule.id,
            workflow_id=schedule.workflow_id,
            scheduled_at=schedule.next_run_at or now,
            status=status,
            error_message=error_message,
            input_snapshot=schedule.input,
            deployment_id=deployment_id,
            triggered_by='scheduler'
        )

        self.db.add(run)
        await self.db.flush()  # Get the ID without committing

        return run
