"""
Workflow Scheduler Tasks

Background tasks for scheduled workflow execution.
Handles: Scheduler tick -> Process due schedules -> Execute workflows

Author: ModuleX Team
Date: 2026-01-09
"""
import logging
import asyncio
from datetime import datetime, timezone
from uuid import UUID
from typing import Optional

from ..procrastinate_app import app, defer_task

logger = logging.getLogger(__name__)


# ==================== Configuration ====================
SCHEDULER_BATCH_SIZE = 100  # Max schedules per tick
SCHEDULER_TICK_INTERVAL = 30  # Seconds between ticks


# ==================== Periodic Task ====================
# This task runs automatically every 30 seconds when worker is started
@app.periodic(cron="* * * * *")  # Every minute
@app.task(
    name="scheduler_tick",
    retry=2,
    pass_context=True,
)
async def scheduler_tick_task(context, timestamp=None):
    """
    Main scheduler tick task.

    Runs periodically to find and process due schedules.
    Uses SELECT FOR UPDATE SKIP LOCKED for distributed safety.

    Pipeline:
    1. Get due schedules (locked to prevent double-processing)
    2. For each schedule, create a pending run
    3. Defer workflow execution task for each run
    4. Update next_run_at for each schedule
    """
    from ...core.database import async_session_maker
    from ...services.workflow_scheduler_service import WorkflowSchedulerService

    job_id = context.job.id if context.job else "unknown"
    tick_time = datetime.now(timezone.utc).isoformat()

    logger.info(f"[Job {job_id}] Scheduler tick started at {tick_time}")

    processed = 0
    errors = 0

    async with async_session_maker() as db:
        try:
            service = WorkflowSchedulerService(db)

            # Get due schedules with distributed lock
            due_schedules = await service.get_due_schedules(limit=SCHEDULER_BATCH_SIZE)

            logger.info(f"[Job {job_id}] Found {len(due_schedules)} due schedules")

            # Process each schedule
            for schedule in due_schedules:
                try:
                    # Create pending run record
                    run = await service.process_schedule(schedule)

                    if run.status == 'pending':
                        # Defer workflow execution
                        await defer_task(
                            "execute_scheduled_workflow",
                            schedule_id=str(schedule.id),
                            run_id=str(run.id),
                            workflow_id=str(schedule.workflow_id),
                            organization_id=str(schedule.organization_id)
                        )
                        processed += 1
                        logger.debug(
                            f"[Job {job_id}] Deferred execution for schedule {schedule.id}, "
                            f"run {run.id}"
                        )
                    else:
                        # Run was skipped (e.g., workflow not found)
                        logger.warning(
                            f"[Job {job_id}] Schedule {schedule.id} run skipped: {run.error_message}"
                        )

                except Exception as e:
                    errors += 1
                    logger.error(
                        f"[Job {job_id}] Error processing schedule {schedule.id}: {e}",
                        exc_info=True
                    )

            logger.info(
                f"[Job {job_id}] Scheduler tick completed: "
                f"processed={processed}, errors={errors}"
            )

            return {
                "status": "success",
                "tick_time": tick_time,
                "due_schedules": len(due_schedules),
                "processed": processed,
                "errors": errors
            }

        except Exception as e:
            logger.error(f"[Job {job_id}] Scheduler tick failed: {e}", exc_info=True)
            raise


@app.task(
    name="execute_scheduled_workflow",
    retry=2,
    pass_context=True,
)
async def execute_scheduled_workflow_task(
    context,
    schedule_id: str,
    run_id: str,
    workflow_id: str,
    organization_id: str
):
    """
    Execute a scheduled workflow.

    1. Get workflow and deployment
    2. Build workflow schema from deployment
    3. Execute workflow using existing executor
    4. Update run status on completion

    Args:
        schedule_id: Schedule UUID
        run_id: Schedule run UUID
        workflow_id: Workflow UUID
        organization_id: Organization UUID
    """
    from ...core.database import async_session_maker, AsyncSessionLocal
    from ...services.workflow_scheduler_service import WorkflowSchedulerService
    from ...services.workflow_executor_service import execute_workflow_in_background
    from ...models.workflow import Workflow
    from ...models.workflow_deployment import WorkflowDeployment
    from ...models.workflow_schedule import WorkflowSchedule, WorkflowScheduleRun
    from ...services.workflow_compile import load_runnable_entry
    import uuid as uuid_module

    job_id = context.job.id if context.job else "unknown"
    logger.info(
        f"[Job {job_id}] Executing scheduled workflow: "
        f"schedule={schedule_id}, run={run_id}"
    )

    async with async_session_maker() as db:
        try:
            service = WorkflowSchedulerService(db)

            # Get schedule and run
            schedule = await db.get(WorkflowSchedule, UUID(schedule_id))
            run = await db.get(WorkflowScheduleRun, UUID(run_id))

            if not schedule or not run:
                logger.error(f"[Job {job_id}] Schedule or run not found")
                return {"status": "error", "message": "Schedule or run not found"}

            # Get workflow
            workflow = await db.get(Workflow, UUID(workflow_id))
            if not workflow:
                await service.update_run_completed(
                    run_id=UUID(run_id),
                    status='failed',
                    error_message="Workflow not found"
                )
                return {"status": "error", "message": "Workflow not found"}

            # Get live deployment
            if not workflow.live_deployment_id:
                await service.update_run_completed(
                    run_id=UUID(run_id),
                    status='failed',
                    error_message="Workflow has no live deployment"
                )
                return {"status": "error", "message": "No live deployment"}

            deployment = await db.get(WorkflowDeployment, workflow.live_deployment_id)
            if not deployment:
                await service.update_run_completed(
                    run_id=UUID(run_id),
                    status='failed',
                    error_message="Deployment not found"
                )
                return {"status": "error", "message": "Deployment not found"}

            # Build workflow definition from deployment
            # Handle both direct schema and nested 'workflow' key structures
            try:
                schema_data = deployment.workflow_schema

                # Check if schema is nested inside 'workflow' key
                if 'workflow' in schema_data and 'metadata' not in schema_data:
                    schema_data = schema_data['workflow']
                    logger.debug(f"[Job {job_id}] Using nested workflow schema")

                # Gated on the compile boundary so `last_run_status` records which node is
                # broken. A schedule fires unattended, so the stored message is the only thing
                # anyone will ever see about the failure.
                #
                # The schedule names WHICH trigger node it came from, and passing it is what makes
                # a workflow with more than one way in runnable on a timer: without it the gate
                # cannot tell a schedule firing from a webhook firing, and refuses rather than
                # guessing. Schedules created in the deployment dialog have no node and pass None,
                # which is the single-entry case the gate already resolves on its own.
                from ...services.workflow_trigger_registration import TRIGGER_NODE_KEY

                fired_trigger_id = (schedule.config or {}).get(TRIGGER_NODE_KEY)
                # Take the RESOLVED id back rather than reusing the requested one: a schedule
                # created in the deployment dialog carries no node id, and the gate resolves the
                # workflow's single trigger on its own. Recording what we asked for would leave
                # those runs claiming no entry point when they plainly had one.
                workflow_def, fired_trigger_id = load_runnable_entry(
                    schema_data, fired_trigger_id=fired_trigger_id
                )
            except Exception as e:
                await service.update_run_completed(
                    run_id=UUID(run_id),
                    status='failed',
                    error_message=f"Invalid workflow schema: {e}"
                )
                return {"status": "error", "message": f"Invalid schema: {e}"}

            # Merge input: deployment defaults < schedule input
            # Normalize nested input format ({"key": {"type": "string", "value": "x"}} -> {"key": "x"})
            def normalize_input(inp):
                if not inp or not isinstance(inp, dict):
                    return inp or {}
                normalized = {}
                for k, v in inp.items():
                    if isinstance(v, dict) and "value" in v and "type" in v:
                        normalized[k] = v["value"]
                    else:
                        normalized[k] = v
                return normalized

            input_data = {
                **normalize_input(deployment.input),
                **normalize_input(schedule.input)
            }

            # Generate execution IDs
            workflow_run_id = f"sched_{run_id}_{uuid_module.uuid4().hex[:8]}"

            # A schedule trigger's `input_mapping` is authored on the canvas and served in the
            # builder palette like every other field, so a run that ignored it would present an
            # editor that does nothing. The event is the firing itself — the only facts a static
            # configured input cannot express, and the reason a mapping exists here at all.
            from ...services.workflow_triggers import apply_trigger_mapping

            input_data = apply_trigger_mapping(
                schema_data,
                fired_trigger_id,
                {
                    "fired_at": datetime.now(timezone.utc).isoformat(),
                    "schedule_id": str(schedule.id),
                    "schedule_name": schedule.name,
                    "run_id": workflow_run_id,
                },
                input_data,
            )
            thread_id = f"sched_thread_{schedule_id}_{uuid_module.uuid4().hex[:8]}"

            # Merge config: deployment defaults < schedule config
            # Structure config properly for LangGraph executor
            merged_config = {
                **deployment.config,
                **schedule.config
            }
            config = {
                "configurable": {
                    "thread_id": thread_id
                },
                "recursion_limit": merged_config.get(
                    "recursion_limit",
                    workflow_def.config.recursion_limit
                )
            }

            # Update run as started
            await service.update_run_started(
                run_id=UUID(run_id),
                workflow_run_id=workflow_run_id,
                thread_id=thread_id
            )

            logger.info(
                f"[Job {job_id}] Starting workflow execution: "
                f"run_id={workflow_run_id}, thread_id={thread_id}"
            )

            # Execute workflow
            try:
                await execute_workflow_in_background(
                    workflow_def=workflow_def,
                    input_data=input_data,
                    config=config,
                    run_id=workflow_run_id,
                    thread_id=thread_id,
                    organization_id=organization_id,
                    user_id=str(schedule.created_by) if schedule.created_by else organization_id,
                    db_session_maker=async_session_maker,
                    timeout=merged_config.get('timeout', 3600),  # Default 1 hour
                    enable_token_streaming=False,
                    chat_id=None,  # Scheduled runs don't create chat records by default
                    # Durable run-record context (Track C workflow_runs)
                    trigger_type="scheduled",
                    trigger_node_id=fired_trigger_id,
                    workflow_id=str(schedule.workflow_id),
                    schedule_id=schedule_id,
                    deployment_id=str(deployment.id),
                )

                # Update run as succeeded
                await service.update_run_completed(
                    run_id=UUID(run_id),
                    status='succeeded'
                )

                logger.info(f"[Job {job_id}] Workflow execution completed successfully")

                return {
                    "status": "success",
                    "run_id": workflow_run_id,
                    "thread_id": thread_id
                }

            except Exception as e:
                logger.error(
                    f"[Job {job_id}] Workflow execution failed: {e}",
                    exc_info=True
                )

                await service.update_run_completed(
                    run_id=UUID(run_id),
                    status='failed',
                    error_message=str(e)
                )

                return {"status": "error", "message": str(e)}

        except Exception as e:
            logger.error(
                f"[Job {job_id}] Execute scheduled workflow task failed: {e}",
                exc_info=True
            )
            raise


@app.task(
    name="retry_scheduled_run",
    retry=1,
    pass_context=True,
)
async def retry_scheduled_run_task(
    context,
    original_run_id: str,
    schedule_id: str
):
    """
    Retry a failed scheduled run.

    Creates a new run record and defers execution.

    Args:
        original_run_id: Original failed run UUID (for reference)
        schedule_id: Schedule UUID
    """
    from ...core.database import async_session_maker
    from ...services.workflow_scheduler_service import WorkflowSchedulerService
    from ...models.workflow_schedule import WorkflowSchedule, WorkflowScheduleRun
    from datetime import datetime, timezone
    import uuid as uuid_module

    job_id = context.job.id if context.job else "unknown"
    logger.info(
        f"[Job {job_id}] Retrying scheduled run: "
        f"original_run={original_run_id}, schedule={schedule_id}"
    )

    async with async_session_maker() as db:
        try:
            # Get schedule
            schedule = await db.get(WorkflowSchedule, UUID(schedule_id))
            if not schedule:
                logger.error(f"[Job {job_id}] Schedule {schedule_id} not found")
                return {"status": "error", "message": "Schedule not found"}

            # Get original run for reference
            original_run = await db.get(WorkflowScheduleRun, UUID(original_run_id))

            # Create new retry run
            now = datetime.now(timezone.utc)
            retry_run = WorkflowScheduleRun(
                schedule_id=UUID(schedule_id),
                workflow_id=schedule.workflow_id,
                scheduled_at=now,
                status='pending',
                input_snapshot=schedule.input,
                triggered_by='retry'
            )

            db.add(retry_run)
            await db.commit()
            await db.refresh(retry_run)

            # Defer execution
            await defer_task(
                "execute_scheduled_workflow",
                schedule_id=schedule_id,
                run_id=str(retry_run.id),
                workflow_id=str(schedule.workflow_id),
                organization_id=str(schedule.organization_id)
            )

            logger.info(
                f"[Job {job_id}] Retry run created: {retry_run.id}"
            )

            return {
                "status": "success",
                "new_run_id": str(retry_run.id),
                "original_run_id": original_run_id
            }

        except Exception as e:
            logger.error(
                f"[Job {job_id}] Retry task failed: {e}",
                exc_info=True
            )
            raise


# ==================== Scheduler Ticker Starter ====================

async def start_scheduler_ticker():
    """
    Start the scheduler ticker loop.

    This should be called during application startup.
    It defers a scheduler_tick task every SCHEDULER_TICK_INTERVAL seconds.

    Usage:
        # In FastAPI startup
        asyncio.create_task(start_scheduler_ticker())
    """
    logger.info(
        f"Starting scheduler ticker (interval: {SCHEDULER_TICK_INTERVAL}s)"
    )

    while True:
        try:
            await defer_task("scheduler_tick")
            logger.debug("Scheduler tick deferred")
        except Exception as e:
            logger.error(f"Failed to defer scheduler tick: {e}")

        await asyncio.sleep(SCHEDULER_TICK_INTERVAL)


async def defer_scheduler_tick():
    """Defer a single scheduler tick (for manual triggering)."""
    await defer_task("scheduler_tick")
