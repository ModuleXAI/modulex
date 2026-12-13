"""Running another workflow as a step, and the three guards that make it safe.

This is the node that turns a run into a TREE. No other node type touches "which run is executing",
so it brings its own depth question, its own cycle question and its own usage attribution.

The cycle guard is the one that matters most, and it is checked BEFORE the child starts rather than
discovered on the way down. A → B → A caught late has already spent a level's worth of model calls,
and because the timeout is per-run it produces one slowly-dying run per level instead of one clean
failure — the bill arrives before the error does.

The chain travels with the child's INPUT, not in the parent's state, because a chain that lived
only in the parent would be invisible one level down — which is exactly where a cycle closes.
"""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.workflow_schemas import WorkflowDefinition
from app.services.workflow_engine import CALL_CHAIN_KEY, NodeFunctionFactory

ORG = str(uuid.uuid4())
CHILD = str(uuid.uuid4())


def _node(**config):
    merged = {"workflow_id": CHILD, **config}
    return WorkflowDefinition.model_validate({
        "metadata": {"name": "t"}, "state_schema": {"fields": {}},
        "nodes": [{"id": "sub", "type": "workflow", "x": 0, "y": 0,
                   "sub_workflow_config": merged}],
        "edges": [],
    }).nodes[0]


def _factory(db=None):
    return NodeFunctionFactory(
        db=db if db is not None else MagicMock(),
        organization_id=ORG, user_id=str(uuid.uuid4()),
        run_id=None, redis_service=None,
    )


def _db_returning(*rows):
    """A session whose successive executes return the given rows."""
    db = MagicMock()
    results = []
    for row in rows:
        result = MagicMock()
        result.scalar_one_or_none.return_value = row
        results.append(result)
    db.execute = AsyncMock(side_effect=results)
    return db


# --------------------------------------------------------------------------- the cycle guard

@pytest.mark.asyncio
async def test_a_workflow_that_is_already_in_the_chain_is_refused_before_it_starts():
    """Not a depth counter that eventually trips — the specific id is checked, so a two-workflow
    cycle is caught on the first repeat rather than after max_depth levels of spending."""
    node = await _factory()._create_sub_workflow_node(_node())

    with pytest.raises(ValueError, match="already running in this chain"):
        await node({CALL_CHAIN_KEY: [CHILD]})


@pytest.mark.asyncio
async def test_an_indirect_cycle_is_caught_too():
    """A → B → A. The chain is inherited across every hop, so B sees A in it."""
    node = await _factory()._create_sub_workflow_node(_node())
    other = str(uuid.uuid4())

    with pytest.raises(ValueError, match="already running in this chain"):
        await node({CALL_CHAIN_KEY: [CHILD, other]})


@pytest.mark.asyncio
async def test_the_depth_limit_stops_a_long_chain_that_never_repeats():
    """Distinct workflows can still nest forever. Depth is the second guard, not the same one."""
    node = await _factory()._create_sub_workflow_node(_node(max_depth=3))

    with pytest.raises(ValueError, match="depth limit of 3"):
        await node({CALL_CHAIN_KEY: [str(uuid.uuid4()) for _ in range(3)]})


@pytest.mark.asyncio
async def test_a_chain_under_the_limit_proceeds_to_resolution():
    """Reaches the lookup rather than being refused, which is what proves the guards are bounds
    and not a blanket refusal."""
    db = _db_returning(None)  # workflow not found — past both guards
    node = await _factory(db)._create_sub_workflow_node(_node(max_depth=5))

    with pytest.raises(ValueError, match="no workflow"):
        await node({CALL_CHAIN_KEY: [str(uuid.uuid4())]})


# --------------------------------------------------------------------------- tenancy & version

@pytest.mark.asyncio
async def test_the_child_is_looked_up_scoped_to_the_running_organization():
    """A child id is authored text. Checking it against anything in config rather than against the
    RUN's organization would let a workflow reach into another tenant."""
    db = _db_returning(None)
    node = await _factory(db)._create_sub_workflow_node(_node())
    with pytest.raises(ValueError):
        await node({})

    rendered = str(db.execute.await_args[0][0])
    assert "organization_id" in rendered


@pytest.mark.asyncio
async def test_a_child_with_no_live_deployment_is_refused_by_name():
    """The child runs its DEPLOYED version. Falling back to the draft would mean editing a child
    silently changes every parent, and deployment immutability would mean nothing."""
    child = SimpleNamespace(id=uuid.UUID(CHILD), name="enrich", live_deployment_id=None)
    node = await _factory(_db_returning(child))._create_sub_workflow_node(_node())

    with pytest.raises(ValueError, match="no live deployment"):
        await node({})


@pytest.mark.asyncio
async def test_a_dangling_deployment_reference_is_refused_by_name():
    child = SimpleNamespace(id=uuid.UUID(CHILD), name="enrich", live_deployment_id=uuid.uuid4())
    node = await _factory(_db_returning(child, None))._create_sub_workflow_node(_node())

    with pytest.raises(ValueError, match="no longer exists"):
        await node({})


# --------------------------------------------------------------------------- attribution

@pytest.mark.asyncio
async def test_a_child_will_not_run_without_usage_attribution():
    """A child that executes and bills nobody is worse than one that does not start: the work
    happens, the credits are spent, and nothing records which organization spent them."""
    child = SimpleNamespace(id=uuid.UUID(CHILD), name="enrich", live_deployment_id=uuid.uuid4())
    deployment = SimpleNamespace(
        id=uuid.uuid4(),
        workflow_schema={
            "metadata": {"name": "child"}, "state_schema": {"fields": {}},
            "nodes": [{"id": "a", "type": "transformer", "x": 0, "y": 0,
                       "transformer_config": {"source": "{{x}}", "operations": []}}],
            "edges": [{"source": "__start__", "target": "a"}],
        },
    )
    factory = _factory(_db_returning(child, deployment))
    assert factory.execution_context is None

    node = await factory._create_sub_workflow_node(_node())
    with pytest.raises(ValueError, match="usage attribution"):
        await node({})


# --------------------------------------------------------------------------- config

def test_the_depth_ceiling_is_bounded_by_the_schema():
    """Depth is a design smell long before it is a limit — a workflow needing five levels usually
    wants a loop."""
    with pytest.raises(Exception):
        _node(max_depth=50)


def test_a_workflow_node_must_name_a_child():
    with pytest.raises(Exception):
        WorkflowDefinition.model_validate({
            "metadata": {"name": "t"}, "state_schema": {"fields": {}},
            "nodes": [{"id": "sub", "type": "workflow", "x": 0, "y": 0,
                       "sub_workflow_config": {}}],
            "edges": [],
        })


# --------------------------------------------------------------------------- deleting a callee

def test_deleting_a_called_workflow_is_refused():
    """A gap this node type created. A `workflow` node pins its child's DEPLOYED version, so the
    reference lives in a deployment snapshot rather than in any draft — nothing in the delete path
    was looking there. Deleting the child left every caller failing mid-run with "no workflow <id>
    in this organization", after they had already spent whatever it took to reach that node."""
    import inspect

    from app.api import workflows as api

    source = inspect.getsource(api)
    guard = source[source.index("async def delete_workflow"):]
    guard = guard[: guard.index("\n@router")]

    assert "WORKFLOW_CALLED_BY_ANOTHER_WORKFLOW" in guard
    # Live deployments only: a superseded snapshot still names the child but will never run again,
    # and refusing on it would make a workflow undeletable forever because something once called it.
    assert "live_deployment_id" in guard


def test_the_refusal_names_the_callers():
    """"This is in use" is not actionable. The author has to know WHERE to go and remove it."""
    import inspect

    from app.api import workflows as api

    source = inspect.getsource(api)
    assert '"callers": list(callers)' in source
    assert "Remove the sub-workflow node there" in source


# --------------------------------------------------------------------------- the context arrives

# The refusal above is correct and was, for a while, the ONLY thing that ever happened. Nothing
# assigned `execution_context` anywhere in the codebase and the builder never handed its own to the
# factory, so the node refused on every run path — the type could be authored, validated, deployed
# and never once execute. These pin the two links that were missing.

def test_the_builder_hands_its_context_to_the_factory():
    """They are separate objects with the same attribute name, which is exactly how the link went
    unnoticed: a caller could set it on the only object it can reach and change nothing."""
    import inspect

    from app.services.workflow_engine import WorkflowBuilder

    source = inspect.getsource(WorkflowBuilder.build_workflow)
    assert "self.node_factory.execution_context = self.execution_context" in source


@pytest.mark.parametrize("builder_source", ["_execute_workflow_core", "_resume_workflow_core"])
def test_an_in_app_run_builds_with_a_context(builder_source):
    """Both halves matter. A start without one cannot call a sub-workflow at all; a RESUME without
    one refuses after an interrupt, on a run that had been executing happily until somebody
    answered a question."""
    import inspect

    from app.services import workflow_executor_service as executor

    source = inspect.getsource(getattr(executor, builder_source))
    assert "execution_context" in source


def test_an_in_app_context_reports_no_mcp_identity():
    """Several usage paths read `mcp_request_identity is not None` to mean "no human is
    attributable: bill the identity and fail closed". An in-app run is the opposite case, so this
    must keep answering None or those branches change behaviour for every ordinary run."""
    from app.services.workflow_execution_context import PlatformExecutionContext

    context = PlatformExecutionContext(organization_id=ORG, user_id="u-1")

    assert context.request_identity() is None
    assert context.execution_subject_id == "u-1"
    assert context.trigger_source == "manual"


@pytest.mark.asyncio
async def test_a_child_runs_once_the_context_is_present():
    """The whole point: with a context the node stops refusing and actually starts the child."""
    child = SimpleNamespace(id=uuid.UUID(CHILD), name="enrich", live_deployment_id=uuid.uuid4())
    deployment = SimpleNamespace(
        id=uuid.uuid4(),
        workflow_schema={
            "metadata": {"name": "child"}, "state_schema": {"fields": {}},
            "nodes": [{"id": "a", "type": "transformer", "x": 0, "y": 0,
                       "transformer_config": {"source": "{{x}}", "operations": []}}],
            "edges": [{"source": "__start__", "target": "a"}],
        },
    )
    from app.services.workflow_execution_context import PlatformExecutionContext

    factory = _factory(_db_returning(child, deployment))
    factory.execution_context = PlatformExecutionContext(organization_id=ORG, user_id="u-1")

    started = {}

    async def _fake_run(**kwargs):
        started.update(kwargs)
        return SimpleNamespace(status="succeeded", output={"ok": True}, final_node="a")

    import app.services.workflow_executor_service as executor

    original = executor.execute_workflow_awaitable
    executor.execute_workflow_awaitable = _fake_run
    try:
        node = await factory._create_sub_workflow_node(_node())
        await node({})
    finally:
        executor.execute_workflow_awaitable = original

    assert started, "the child never started"
    assert started["execution_context"] is factory.execution_context
