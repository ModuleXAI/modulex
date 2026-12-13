"""Turn the trigger nodes on a deployed workflow into real registrations.

A trigger node is a SPECIFICATION. Its external effect — a row the scheduler polls, a URL somebody
can call — is a REGISTRATION. Deploying is where the two are reconciled, which is the same
relationship deployment already has with the workflow itself: an authoring record on one side, a
frozen consequence on the other.

Idempotency is the requirement everything else bends around
-----------------------------------------------------------
A redeploy must not mint a new registration for a trigger that did not change. For a schedule that
would reset `next_run_at` and the run counters on every deploy; for a webhook it would issue a new
URL and **break every caller that already has the old one** — silently, because the old URL simply
stops matching and the sender sees a 404 it cannot distinguish from a bad path.

So registrations are matched to trigger nodes by node id, and an existing one is UPDATED in place.
Runtime state — `next_run_at`, `last_run_at`, the counters — belongs to the registration and is
never overwritten by a specification that did not change the timing.

Removal is by absence: a registration whose trigger node is gone from the deployed document is
deactivated. Deactivated rather than deleted, because a schedule's history is the only record that
a workflow used to run on a timer, and a deploy is not a request to forget that.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.workflow_schedule import WorkflowSchedule
from app.services.workflow_graph_projection import node_config
from app.services.workflow_triggers import trigger_nodes

logger = logging.getLogger(__name__)

# Where a schedule records which trigger node it came from. Stored inside the existing `config`
# JSONB rather than as a new column: the link is only meaningful for schedules that came from a
# node, and a column would be NULL for every schedule created through the deployment dialog.
TRIGGER_NODE_KEY = "trigger_node_id"


def _schedule_spec(node: Dict[str, Any]) -> Dict[str, Any]:
    config = node_config(node)
    return {
        "schedule_type": config.get("schedule_type") or "interval",
        "interval_seconds": config.get("interval_seconds"),
        "cron_expression": config.get("cron_expression"),
        "timezone": config.get("timezone") or "UTC",
        "is_active": config.get("enabled") is not False,
    }


def _timing_changed(row: WorkflowSchedule, spec: Dict[str, Any]) -> bool:
    """Whether the next run has to be recomputed.

    Only the fields that decide WHEN. A rename, or a change to the input mapping, must not move a
    schedule's next firing — an author editing a label should not silently delay tonight's run.
    """
    return (
        row.schedule_type != spec["schedule_type"]
        or row.interval_seconds != spec["interval_seconds"]
        or row.cron_expression != spec["cron_expression"]
        or row.timezone != spec["timezone"]
    )


async def reconcile_workflow_triggers(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    workflow_id: uuid.UUID,
    schema: Optional[Dict[str, Any]],
    actor_user_id: Optional[uuid.UUID] = None,
) -> Dict[str, List[str]]:
    """Bring registrations in line with the trigger nodes of a just-deployed document.

    Does NOT commit — the caller owns the transaction, so a failed reconcile takes the deployment
    down with it rather than leaving a workflow live with registrations that describe a different
    version of itself.

    Returns what changed, so a deploy response can tell the author that their schedule was created
    or paused. A registration change nobody is told about is how a workflow ends up running on a
    timer its author forgot they set.
    """
    nodes = [n for n in trigger_nodes(schema) if (n.get("type") or "") == "schedule_trigger"]
    by_node_id = {n.get("id"): n for n in nodes if n.get("id")}

    existing = (
        (
            await db.execute(
                select(WorkflowSchedule).where(
                    and_(
                        WorkflowSchedule.workflow_id == workflow_id,
                        WorkflowSchedule.organization_id == organization_id,
                    )
                )
            )
        )
        .scalars()
        .all()
    )
    from_nodes = {
        (row.config or {}).get(TRIGGER_NODE_KEY): row
        for row in existing
        if (row.config or {}).get(TRIGGER_NODE_KEY)
    }

    summary: Dict[str, List[str]] = {"created": [], "updated": [], "deactivated": []}

    for node_id, node in by_node_id.items():
        spec = _schedule_spec(node)
        row = from_nodes.get(node_id)

        if row is None:
            row = WorkflowSchedule(
                organization_id=organization_id,
                workflow_id=workflow_id,
                created_by=actor_user_id,
                name=node.get("name") or f"Trigger {node_id}",
                config={TRIGGER_NODE_KEY: node_id},
                **spec,
            )
            row.next_run_at = _next_run(spec)
            db.add(row)
            summary["created"].append(node_id)
            continue

        if _timing_changed(row, spec):
            # Recomputed only when the timing itself moved, so an unrelated edit does not reset a
            # schedule that was about to fire.
            row.next_run_at = _next_run(spec)
        for field, value in spec.items():
            setattr(row, field, value)
        row.name = node.get("name") or row.name
        summary["updated"].append(node_id)

    for node_id, row in from_nodes.items():
        if node_id not in by_node_id and row.is_active:
            # Deactivated, not deleted: the run history is the only record that this workflow used
            # to run on a timer, and deploying is not a request to forget that.
            row.is_active = False
            row.next_run_at = None
            summary["deactivated"].append(node_id)

    await _reconcile_webhooks(
        db,
        organization_id=organization_id,
        workflow_id=workflow_id,
        schema=schema,
        summary=summary,
    )

    if any(summary.values()):
        logger.info(
            "Reconciled triggers for workflow %s: %s", workflow_id, summary
        )
    return summary


async def _reconcile_webhooks(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    workflow_id: uuid.UUID,
    schema: Optional[Dict[str, Any]],
    summary: Dict[str, List[str]],
) -> None:
    """Mint, keep or revoke the callable URLs.

    Idempotency matters more here than anywhere else in this module. A schedule that is
    re-registered loses its next-run time; a webhook that is re-registered loses its URL, and every
    sender holding the old one starts getting a 404 it cannot tell from a typo. Nobody is notified,
    nothing errors on our side, and the integration is simply dead until someone thinks to look.

    So a registration is matched by trigger node id and its token is NEVER regenerated. Rotation is
    a deliberate act with its own endpoint, not a side effect of pressing deploy.
    """
    from app.core.encryption import encrypt_oauth_provider_value
    from app.models.workflow_webhook import WorkflowWebhookTrigger, new_secret, new_token

    nodes = {
        n.get("id"): n
        for n in trigger_nodes(schema)
        if (n.get("type") or "") == "webhook_trigger" and n.get("id")
    }

    existing = (
        (
            await db.execute(
                select(WorkflowWebhookTrigger).where(
                    and_(
                        WorkflowWebhookTrigger.workflow_id == workflow_id,
                        WorkflowWebhookTrigger.organization_id == organization_id,
                    )
                )
            )
        )
        .scalars()
        .all()
    )
    by_node = {row.trigger_node_id: row for row in existing}

    for node_id, node in nodes.items():
        enabled = node_config(node).get("enabled") is not False
        row = by_node.get(node_id)
        if row is None:
            db.add(
                WorkflowWebhookTrigger(
                    organization_id=organization_id,
                    workflow_id=workflow_id,
                    trigger_node_id=node_id,
                    token=new_token(),
                    secret_encrypted=encrypt_oauth_provider_value(new_secret()),
                    is_active=enabled,
                )
            )
            summary.setdefault("webhooks_created", []).append(node_id)
            continue

        # Only the enabled flag is reconciled. The token and the secret are deliberately left
        # alone — this branch runs on every deploy.
        if row.is_active != enabled:
            row.is_active = enabled
            summary.setdefault("webhooks_updated", []).append(node_id)

    for node_id, row in by_node.items():
        if node_id not in nodes and row.is_active:
            # Revoked by absence. The row stays so the token can never be handed to a different
            # workflow later, and so the call counts survive.
            row.is_active = False
            summary.setdefault("webhooks_revoked", []).append(node_id)


def _next_run(spec: Dict[str, Any]):
    """First firing for a newly created or retimed schedule.

    Delegates to the scheduler's own calculation so a node-authored schedule and a
    dialog-authored one cannot disagree about what "every hour" means.
    """
    from app.services.workflow_scheduler_service import WorkflowSchedulerService

    return WorkflowSchedulerService._calculate_next_run(
        None,
        spec["schedule_type"],
        spec["interval_seconds"],
        spec["cron_expression"],
        spec["timezone"],
        None,
    )
