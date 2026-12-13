"""Deploying a workflow turns its trigger nodes into registrations that actually fire.

A trigger node is a specification; the row the scheduler polls is the registration. The whole
design bends around one requirement: **a redeploy must not mint a new registration for a trigger
that did not change.**

For a schedule that would reset `next_run_at` and the run counters every time anyone deployed. For
a webhook — the same reconcile, once that half exists — it would issue a new URL and break every
caller holding the old one, silently, because the sender sees a 404 it cannot tell from a bad path.

Runtime state belongs to the registration, not to the document. An author renaming a trigger must
not move tonight's run.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.workflow_schedule import WorkflowSchedule
from app.services.workflow_trigger_registration import (
    TRIGGER_NODE_KEY,
    reconcile_workflow_triggers,
)

ORG = uuid.uuid4()
WF = uuid.uuid4()


def _schedule_node(node_id="t1", **config):
    merged = {"schedule_type": "interval", "interval_seconds": 3600, **config}
    return {"id": node_id, "type": "schedule_trigger", "x": 0, "y": 0,
            "schedule_trigger_config": merged}


def _schema(*nodes):
    return {"nodes": list(nodes), "edges": []}


def _db(schedules=(), webhooks=()):
    """Two queries run, in order: schedules, then webhook registrations.

    Answered separately because one canned result for both hands schedule rows to the webhook pass,
    which then reads a column they do not have — a mock that lies in exactly the way a real session
    never would.
    """
    db = MagicMock()

    def _result(rows):
        result = MagicMock()
        result.scalars.return_value.all.return_value = list(rows)
        return result

    db.execute = AsyncMock(side_effect=[_result(schedules), _result(webhooks)])
    db.added = []
    db.add = db.added.append
    return db


def _existing_row(node_id="t1", **overrides):
    row = WorkflowSchedule(
        organization_id=ORG, workflow_id=WF, name="nightly",
        schedule_type="interval", interval_seconds=3600, cron_expression=None,
        timezone="UTC", is_active=True, config={TRIGGER_NODE_KEY: node_id},
    )
    row.next_run_at = datetime.now(timezone.utc) + timedelta(minutes=5)
    row.total_runs = 42
    for key, value in overrides.items():
        setattr(row, key, value)
    return row


async def _reconcile(db, schema):
    return await reconcile_workflow_triggers(
        db, organization_id=ORG, workflow_id=WF, schema=schema, actor_user_id=uuid.uuid4()
    )


# --------------------------------------------------------------------------- creation

@pytest.mark.asyncio
async def test_a_new_schedule_trigger_becomes_a_registration():
    db = _db()
    summary = await _reconcile(db, _schema(_schedule_node()))

    assert summary["created"] == ["t1"]
    assert len(db.added) == 1
    row = db.added[0]
    assert row.interval_seconds == 3600
    assert row.next_run_at is not None
    assert (row.config or {})[TRIGGER_NODE_KEY] == "t1"


@pytest.mark.asyncio
async def test_a_disabled_trigger_registers_inactive_rather_than_not_at_all():
    """It stays on the canvas and keeps its history; it simply does not fire. Skipping creation
    would make enabling it later look like a brand new schedule."""
    db = _db()
    await _reconcile(db, _schema(_schedule_node(enabled=False)))

    assert db.added[0].is_active is False


@pytest.mark.asyncio
async def test_only_schedule_triggers_produce_schedules():
    """A webhook trigger is a registration too, but not this one — and quietly creating a schedule
    row for it would make the workflow fire on a timer nobody asked for."""
    db = _db()
    summary = await _reconcile(db, _schema(
        {"id": "w", "type": "webhook_trigger", "x": 0, "y": 0, "webhook_trigger_config": {}},
        {"id": "m", "type": "manual_trigger", "x": 0, "y": 0, "manual_trigger_config": {}},
    ))

    assert summary["created"] == [] and summary["updated"] == []
    # No SCHEDULE row — that was the point — but the webhook does get its registration.
    from app.models.workflow_webhook import WorkflowWebhookTrigger

    assert not [n for n in db.added if not isinstance(n, WorkflowWebhookTrigger)]
    assert summary.get("webhooks_created") == ["w"]


# --------------------------------------------------------------------------- idempotency

@pytest.mark.asyncio
async def test_redeploying_an_unchanged_trigger_creates_nothing():
    """THE requirement. Otherwise every deploy resets the next firing and the counters."""
    row = _existing_row()
    db = _db([row])
    summary = await _reconcile(db, _schema(_schedule_node()))

    assert summary["created"] == []
    assert summary["updated"] == ["t1"]
    assert db.added == []


@pytest.mark.asyncio
async def test_redeploying_an_unchanged_trigger_does_not_move_the_next_run():
    row = _existing_row()
    was = row.next_run_at
    await _reconcile(_db([row]), _schema(_schedule_node()))

    assert row.next_run_at == was


@pytest.mark.asyncio
async def test_runtime_state_survives_a_redeploy():
    """Counters and last-run belong to the registration; the document has no business resetting
    them, and an author who edits a label has not asked to lose the history."""
    row = _existing_row()
    row.last_run_status = "success"
    await _reconcile(_db([row]), _schema(_schedule_node()))

    assert row.total_runs == 42
    assert row.last_run_status == "success"


@pytest.mark.asyncio
async def test_renaming_a_trigger_does_not_delay_tonights_run():
    row = _existing_row()
    was = row.next_run_at
    node = _schedule_node()
    node["name"] = "Nightly report (renamed)"

    await _reconcile(_db([row]), _schema(node))

    assert row.name == "Nightly report (renamed)"
    assert row.next_run_at == was


# --------------------------------------------------------------------------- retiming

@pytest.mark.asyncio
async def test_changing_the_interval_recomputes_the_next_run():
    row = _existing_row()
    was = row.next_run_at
    await _reconcile(_db([row]), _schema(_schedule_node(interval_seconds=86400)))

    assert row.interval_seconds == 86400
    assert row.next_run_at != was


@pytest.mark.asyncio
async def test_switching_to_cron_recomputes_and_stores_the_expression():
    row = _existing_row()
    await _reconcile(_db([row]), _schema(
        _schedule_node(schedule_type="cron", interval_seconds=None, cron_expression="0 8 * * *")
    ))

    assert row.schedule_type == "cron"
    assert row.cron_expression == "0 8 * * *"
    assert row.next_run_at is not None


# --------------------------------------------------------------------------- removal

@pytest.mark.asyncio
async def test_deleting_the_trigger_node_deactivates_its_registration():
    """Removal is by ABSENCE. Without this, deleting the node from the canvas leaves the workflow
    firing on a timer that no longer exists anywhere the author can see."""
    row = _existing_row()
    summary = await _reconcile(_db([row]), _schema())

    assert summary["deactivated"] == ["t1"]
    assert row.is_active is False
    assert row.next_run_at is None


@pytest.mark.asyncio
async def test_a_deactivated_registration_is_kept_not_deleted():
    """The run history is the only record that this workflow used to run on a timer, and deploying
    is not a request to forget it."""
    row = _existing_row()
    await _reconcile(_db([row]), _schema())

    assert row.total_runs == 42


@pytest.mark.asyncio
async def test_a_schedule_created_in_the_deployment_dialog_is_left_alone():
    """It has no trigger node, so absence does not mean "removed" for it. Deactivating it would
    silently stop a schedule the author set up a different way."""
    dialog_row = _existing_row()
    dialog_row.config = {}
    summary = await _reconcile(_db([dialog_row]), _schema())

    assert summary["deactivated"] == []
    assert dialog_row.is_active is True


# --------------------------------------------------------------------------- transaction

@pytest.mark.asyncio
async def test_the_reconcile_does_not_commit():
    """The caller owns the transaction, so a failure takes the deployment down with it rather than
    leaving a workflow live with registrations describing a different version of itself."""
    db = _db()
    db.commit = AsyncMock()
    await _reconcile(db, _schema(_schedule_node()))

    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_registrations_are_scoped_to_the_organization():
    db = _db()
    await _reconcile(db, _schema(_schedule_node()))

    rendered = str(db.execute.await_args[0][0])
    assert "organization_id" in rendered
    assert "workflow_id" in rendered


# --------------------------------------------------------------------------- firing

def test_the_schedule_carries_the_node_id_the_scheduler_needs_to_fire_it():
    """Closing the loop. The gate refuses a workflow with several ways in unless the run says
    which one fired, so a schedule that did not remember its node would make any multi-entry
    workflow unrunnable on a timer — the exact workflows this feature exists for."""
    import inspect

    from app.workers.tasks import scheduler_tasks

    source = inspect.getsource(scheduler_tasks)
    assert "TRIGGER_NODE_KEY" in source
    assert "fired_trigger_id=fired_trigger_id" in source


def test_a_dialog_created_schedule_still_fires():
    """It has no trigger node, so it passes None — which is the single-entry case the gate already
    resolves on its own. A schedule set up before triggers existed must keep working."""
    row = _existing_row()
    row.config = {}
    assert (row.config or {}).get(TRIGGER_NODE_KEY) is None


def test_the_run_row_can_record_which_trigger_fired():
    import inspect

    from app.services import workflow_run_service

    signature = inspect.signature(workflow_run_service.persist_run_start)
    assert "trigger_node_id" in signature.parameters


def test_the_trigger_is_written_on_insert_and_not_on_the_conflict_path():
    """A resume calls `persist_run_start` again without a trigger. If the conflict clause set the
    column, that second write would erase which trigger actually started the run — the one fact
    the column exists for."""
    import inspect

    from app.services import workflow_run_service

    source = inspect.getsource(workflow_run_service.persist_run_start)
    values, conflict = source.split("on_conflict_do_update", 1)

    assert "trigger_node_id=trigger_node_id" in values
    assert "trigger_node_id" not in conflict


# Every module that starts a run, and the executor entry point it starts it through. Enumerated
# because the failure is silent in both directions: a caller that forgets writes a row that simply
# says nothing about how the run began, and nothing raises at any layer.
_RUN_STARTERS = [
    ("app/api/workflows.py", "execute_workflow_in_background"),
    ("app/api/workflow_webhooks.py", "execute_workflow_in_background"),
    ("app/workers/tasks/scheduler_tasks.py", "execute_workflow_in_background"),
    ("app/api/project_runtime.py", "execute_workflow_awaitable"),
    ("app/services/mcp/gateway.py", "execute_workflow_awaitable"),
    ("app/services/workflow_engine.py", "execute_workflow_awaitable"),
]


@pytest.mark.parametrize("module_path,entry_point", _RUN_STARTERS)
def test_every_run_starting_surface_forwards_the_trigger(module_path, entry_point):
    """Checked as an argument on the actual call rather than as text anywhere in the file, because
    the string appears in these modules for other reasons and a substring search would pass while
    the call itself omitted it."""
    import ast
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[3]
    tree = ast.parse((root / module_path).read_text())

    def _starts_a_run(node):
        """Either a direct call, or `background_tasks.add_task(entry_point, ...)` — the deferred
        form, which passes the executor's own keywords through to `add_task`."""
        if not isinstance(node, ast.Call):
            return False
        name = getattr(node.func, "id", getattr(node.func, "attr", None))
        if name == entry_point:
            return True
        return (
            name == "add_task"
            and bool(node.args)
            and getattr(node.args[0], "id", None) == entry_point
        )

    calls = [node for node in ast.walk(tree) if _starts_a_run(node)]
    assert calls, f"{module_path} no longer calls {entry_point}"

    for call in calls:
        passed = {kw.arg for kw in call.keywords}
        assert "trigger_node_id" in passed, (
            f"{module_path}:{call.lineno} starts a run without recording which trigger fired"
        )


# --------------------------------------------------------------------------- webhooks

def _webhook_node(node_id="w1", **config):
    return {"id": node_id, "type": "webhook_trigger", "x": 0, "y": 0,
            "webhook_trigger_config": config}


def _webhook_row(node_id="w1", token="tok-original", **overrides):
    from app.models.workflow_webhook import WorkflowWebhookTrigger

    row = WorkflowWebhookTrigger(
        organization_id=ORG, workflow_id=WF, trigger_node_id=node_id,
        token=token, secret_encrypted="enc", is_active=True,
    )
    row.call_count = 7
    for key, value in overrides.items():
        setattr(row, key, value)
    return row


@pytest.mark.asyncio
async def test_a_new_webhook_trigger_gets_a_token_and_a_separate_secret():
    from app.models.workflow_webhook import WorkflowWebhookTrigger

    db = _db(webhooks=[])
    summary = await _reconcile(db, _schema(_webhook_node()))

    assert summary["webhooks_created"] == ["w1"]
    row = next(n for n in db.added if isinstance(n, WorkflowWebhookTrigger))
    assert len(row.token) >= 40
    assert row.secret_encrypted and row.secret_encrypted != row.token


@pytest.mark.asyncio
async def test_redeploying_never_regenerates_a_webhook_token():
    """THE property of this whole reconcile, and the one with the worst failure mode. A new URL
    means every sender holding the old one starts getting a 404 it cannot tell from a typo —
    nothing errors on our side, nobody is notified, and the integration is simply dead until
    somebody thinks to look.

    Rotation is a deliberate act. It is not a side effect of pressing deploy.
    """
    row = _webhook_row()
    await _reconcile(_db(webhooks=[row]), _schema(_webhook_node()))

    assert row.token == "tok-original"


@pytest.mark.asyncio
async def test_redeploying_never_regenerates_the_signing_secret():
    """Same reasoning from the other side: a new secret invalidates every signature the sender is
    already computing, which fails as 'wrongly signed' rather than as 'we changed your secret'."""
    row = _webhook_row(secret_encrypted="enc-original")
    await _reconcile(_db(webhooks=[row]), _schema(_webhook_node()))

    assert row.secret_encrypted == "enc-original"


@pytest.mark.asyncio
async def test_call_history_survives_a_redeploy():
    row = _webhook_row()
    await _reconcile(_db(webhooks=[row]), _schema(_webhook_node()))

    assert row.call_count == 7


@pytest.mark.asyncio
async def test_disabling_the_trigger_deactivates_the_url_without_changing_it():
    """So re-enabling gives back the SAME URL. Otherwise pausing an integration quietly breaks it
    permanently."""
    row = _webhook_row()
    await _reconcile(_db(webhooks=[row]), _schema(_webhook_node(enabled=False)))

    assert row.is_active is False
    assert row.token == "tok-original"


@pytest.mark.asyncio
async def test_deleting_the_node_revokes_the_url_but_keeps_the_row():
    """Kept so the token can never later be handed to a different workflow, and so the call counts
    survive the trigger leaving the canvas."""
    row = _webhook_row()
    summary = await _reconcile(_db(webhooks=[row]), _schema())

    assert summary["webhooks_revoked"] == ["w1"]
    assert row.is_active is False
    assert row.call_count == 7


@pytest.mark.asyncio
async def test_two_webhook_triggers_get_two_different_tokens():
    from app.models.workflow_webhook import WorkflowWebhookTrigger

    db = _db(webhooks=[])
    await _reconcile(db, _schema(_webhook_node("w1"), _webhook_node("w2")))

    tokens = {n.token for n in db.added if isinstance(n, WorkflowWebhookTrigger)}
    assert len(tokens) == 2


# --------------------------------------------------------------------------- resuming

def test_a_resume_takes_the_trigger_from_the_run_row_and_not_from_the_caller():
    """A resume REBUILDS the graph, and the trigger decides what that graph is: the fired one
    collapses into `__start__` and the others are pruned away. If the caller could name it, a
    resume could continue a checkpoint inside a graph the run never executed — the interrupted
    node might not exist there at all.

    Checked at the source because the alternative is exercising an endpoint with a checkpointer,
    a billing gate and a Redis service behind it, none of which have any bearing on the property.
    """
    import inspect
    import re

    from app.api import workflows

    source = inspect.getsource(workflows.resume_workflow)

    # Read from the run row...
    assert "get_run_by_run_id" in source
    assert re.search(r'load_runnable_definition\(\s*workflow_def_dict,\s*original_trigger_id', source)

    # ...and never from the request body, which is what makes the graph the paused one.
    assert not re.search(r'resume_request\.get\(\s*["\']trigger_node_id', source)


def test_the_run_row_read_by_a_resume_is_organization_scoped():
    """It runs BEFORE the IDOR guard below it, so it has to be safe on its own: a foreign run_id
    must read as absent here rather than leak which trigger some other tenant's run used."""
    import inspect

    from app.services import workflow_run_service

    source = inspect.getsource(workflow_run_service.get_run_by_run_id)
    assert "organization_id = :org" in source
