"""Three node types that each add something no existing type could express.

`evaluator` is the only node whose output TYPE is known before the run — numbers, one per named
criterion. That is what lets `if_else` compare `{{n.scores.accuracy}} >= 7` and a `loop` run
`while` on it; neither can be written against a free-form LLM answer, which is why the
generate/evaluate/revise loop is hand-built with a structured-output schema in every workflow that
wants one.

`wait` is bounded on purpose. The run is held alive for the whole pause, and
`DEFAULT_WORKFLOW_TIMEOUT` is 3600s, so an unbounded wait turns a mis-typed number into a run that
dies at the timeout having produced nothing and cost everything.

`memory` is the first node whose output can depend on a PREVIOUS run. Its reason for existing is
`claim`: "have I already processed this?" is only a correct question if asking and claiming are one
operation. A get-then-set is two round trips, and two runs that check simultaneously both see
nothing and both proceed — which is exactly the shape a parallel container fanning out over a list
produces.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.workflow_schemas import NodeDefinition, WorkflowDefinition
from app.services.workflow_engine import NodeFunctionFactory


def _factory(db=None, session_maker=None):
    return NodeFunctionFactory(
        db=db if db is not None else SimpleNamespace(bind=None),
        organization_id="11111111-1111-1111-1111-111111111111",
        user_id="22222222-2222-2222-2222-222222222222",
        run_id=None,
        redis_service=None,
        db_session_maker=session_maker,
    )


def _node(node_id, node_type, **extra) -> NodeDefinition:
    return WorkflowDefinition.model_validate({
        "metadata": {"name": "t"}, "state_schema": {"fields": {}},
        "nodes": [{"id": node_id, "type": node_type, "x": 0, "y": 0, **extra}],
        "edges": [],
    }).nodes[0]


# --------------------------------------------------------------------------- wait

@pytest.mark.asyncio
async def test_a_wait_actually_pauses_and_reports_what_it_did():
    node = _node("w", "wait", wait_config={"seconds": 0.05, "reason": "rate limit"})
    started = asyncio.get_running_loop().time()

    result = await _factory()._create_wait_node(node)({})

    assert asyncio.get_running_loop().time() - started >= 0.05
    assert result["w"] == {"waited_seconds": 0.05, "reason": "rate limit"}


@pytest.mark.parametrize("seconds", [0, -1, 301, 3600])
def test_a_wait_that_could_consume_the_run_budget_is_refused_at_save(seconds):
    """The ceiling is the whole design. The run is held alive for the pause and the timeout is
    3600s, so an unbounded wait is a run that dies having produced nothing and cost everything."""
    with pytest.raises(Exception):
        _node("w", "wait", wait_config={"seconds": seconds})


# --------------------------------------------------------------------------- memory

class _FakeSession:
    """Records what reached the database, because the isolation rule IS the feature."""

    def __init__(self, row=None):
        self.executed = []
        self._row = row
        self.committed = False

    async def execute(self, statement):
        self.executed.append(statement)
        result = MagicMock()
        result.scalar_one_or_none.return_value = self._row
        result.scalar_one.return_value = 0
        result.one.return_value = SimpleNamespace(hit_count=0, value=None)
        result.rowcount = 1
        return result

    async def commit(self):
        self.committed = True

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


@pytest.mark.asyncio
async def test_a_claim_is_one_statement_not_a_read_then_a_write():
    """Two runs asking simultaneously must not both be told the key is free. A get-then-set cannot
    promise that; a single INSERT ... ON CONFLICT can."""
    from app.services.workflow_memory_service import memory_claim
    import uuid

    session = _FakeSession()
    result = await memory_claim(
        session,
        organization_id=uuid.uuid4(),
        workflow_id=uuid.uuid4(),
        key="seen:42",
        value=None,
    )

    assert result["claimed"] is True
    # One quota probe, one count, one upsert — the claim itself is a single statement.
    upserts = [s for s in session.executed if "INSERT" in str(s).upper()]
    assert len(upserts) == 1


@pytest.mark.asyncio
async def test_a_second_claim_of_the_same_key_reports_it_taken():
    from app.services.workflow_memory_service import memory_claim
    import uuid

    session = _FakeSession()

    async def execute(statement):
        session.executed.append(statement)
        result = MagicMock()
        result.scalar_one_or_none.return_value = None
        result.scalar_one.return_value = 0
        result.one.return_value = SimpleNamespace(hit_count=3, value={"by": "earlier run"})
        return result

    session.execute = execute
    result = await memory_claim(
        session, organization_id=uuid.uuid4(), workflow_id=uuid.uuid4(), key="seen:42"
    )

    assert result["claimed"] is False
    assert result["times_seen"] == 3


@pytest.mark.asyncio
async def test_an_organization_scoped_read_matches_null_not_equals_null():
    """`workflow_id = NULL` is never true, so an organization-scoped entry would never be found."""
    from app.services.workflow_memory_service import memory_get
    import uuid

    session = _FakeSession(row=None)
    await memory_get(session, organization_id=uuid.uuid4(), workflow_id=None, key="k")

    rendered = str(session.executed[0])
    assert "IS NULL" in rendered.upper()


@pytest.mark.asyncio
async def test_the_quota_refuses_a_new_key_rather_than_dropping_the_write():
    """A dedup store that quietly stops recording reports every item as new — worse than failing."""
    from app.services.workflow_memory_service import MemoryQuotaExceeded, memory_set
    from app.models.workflow_memory import MAX_ENTRIES_PER_ORGANIZATION
    import uuid

    session = _FakeSession()

    async def execute(statement):
        result = MagicMock()
        result.scalar_one_or_none.return_value = None       # key does not exist yet
        result.scalar_one.return_value = MAX_ENTRIES_PER_ORGANIZATION
        return result

    session.execute = execute
    with pytest.raises(MemoryQuotaExceeded):
        await memory_set(
            session, organization_id=uuid.uuid4(), workflow_id=None, key="new", value=1
        )


@pytest.mark.asyncio
async def test_updating_an_existing_key_is_not_charged_against_the_quota():
    """Otherwise a workflow that overwrites one counter stops working the moment the organization
    happens to be full — a failure with no relation to what the workflow does."""
    from app.services.workflow_memory_service import memory_set
    from app.models.workflow_memory import MAX_ENTRIES_PER_ORGANIZATION
    import uuid

    session = _FakeSession()

    async def execute(statement):
        result = MagicMock()
        result.scalar_one_or_none.return_value = uuid.uuid4()   # key already exists
        result.scalar_one.return_value = MAX_ENTRIES_PER_ORGANIZATION
        return result

    session.execute = execute
    assert (await memory_set(
        session, organization_id=uuid.uuid4(), workflow_id=None, key="existing", value=2
    ))["stored"] is True


@pytest.mark.asyncio
async def test_the_key_cannot_choose_which_tenant_is_read():
    """The whole isolation story. There is no row-level security and the connection is superuser,
    so a key — author-controlled text — reaching the organization filter would make a workflow a
    cross-tenant read primitive."""
    import uuid

    org = uuid.uuid4()
    session = _FakeSession()
    node = _node("m", "memory", memory_config={
        "operation": "get", "key": "{{evil.key}}", "scope": "organization"})

    factory = _factory(session_maker=lambda: session)
    factory.organization_id = str(org)
    await (await factory._create_memory_node(node))({"evil": {"key": "../other-org/secret"}})

    rendered = str(session.executed[0].compile(compile_kwargs={"literal_binds": True}))
    # UUIDs render as bare hex, without dashes.
    assert org.hex in rendered, rendered
    # And the author's key reached only the key filter, never the tenant predicate.
    assert "../other-org/secret" in rendered
    assert rendered.index(org.hex) < rendered.index("../other-org/secret")


# --------------------------------------------------------------------------- evaluator

@pytest.mark.asyncio
async def test_an_evaluator_emits_a_number_per_criterion_and_a_weighted_overall(monkeypatch):
    """The output shape is the reason the type exists: if_else and loop both need a number at a
    known path, and neither can be written against a free-form answer."""
    from app.services import workflow_engine as engine

    structured = MagicMock()
    structured.ainvoke = AsyncMock(return_value={
        "parsed": {"scores": {"accuracy": 9, "tone": 4}, "reasoning": "ok"},
        "raw": SimpleNamespace(usage_metadata=None),
    })
    llm = MagicMock()
    llm.with_structured_output.return_value = structured

    monkeypatch.setattr(engine, "initialize_llm", AsyncMock(return_value=(llm, {})))
    monkeypatch.setattr(engine, "record_llm_usage", AsyncMock())

    node = _node("e", "evaluator", evaluator_config={
        "source": "{{draft.text}}",
        "criteria": [
            {"name": "accuracy", "description": "factually right", "weight": 3},
            {"name": "tone", "description": "friendly", "weight": 1},
        ],
        "llm": {"integration_name": "i", "provider_id": "p", "model_id": "m"},
    })

    result = (await _factory()._create_evaluator_node(node))
    output = (await result({"draft": {"text": "hello"}}))["e"]

    assert output["scores"] == {"accuracy": 9, "tone": 4}
    assert output["overall"] == pytest.approx((9 * 3 + 4 * 1) / 4)
    assert output["scale_max"] == 10


@pytest.mark.asyncio
async def test_an_evaluator_records_the_tokens_it_spends(monkeypatch):
    """It makes a real model call. A structured-output wrapper returns only the parsed object, so
    without asking for the raw message the tokens would go unrecorded and unbilled."""
    from app.services import workflow_engine as engine

    structured = MagicMock()
    structured.ainvoke = AsyncMock(return_value={
        "parsed": {"scores": {"q": 5}}, "raw": SimpleNamespace(usage_metadata={"input_tokens": 10}),
    })
    llm = MagicMock()
    llm.with_structured_output.return_value = structured
    recorded = AsyncMock()

    monkeypatch.setattr(engine, "initialize_llm", AsyncMock(return_value=(llm, {})))
    monkeypatch.setattr(engine, "record_llm_usage", recorded)

    node = _node("e", "evaluator", evaluator_config={
        "source": "x",
        "criteria": [{"name": "q", "description": "quality"}],
        "llm": {"integration_name": "i", "provider_id": "p", "model_id": "m"},
    })
    await (await _factory()._create_evaluator_node(node))({})

    assert recorded.await_count == 1
    assert llm.with_structured_output.call_args.kwargs["include_raw"] is True


@pytest.mark.asyncio
async def test_a_model_that_returns_nothing_parseable_fails_by_name(monkeypatch):
    """Rather than emitting an evaluation of zeros that an if_else would then branch on."""
    from app.services import workflow_engine as engine

    structured = MagicMock()
    structured.ainvoke = AsyncMock(return_value={"parsed": None, "raw": None})
    llm = MagicMock()
    llm.with_structured_output.return_value = structured

    monkeypatch.setattr(engine, "initialize_llm", AsyncMock(return_value=(llm, {})))

    node = _node("e", "evaluator", evaluator_config={
        "source": "x",
        "criteria": [{"name": "q", "description": "quality"}],
        "llm": {"integration_name": "i", "provider_id": "p", "model_id": "m"},
    })
    with pytest.raises(ValueError, match="no parseable scores"):
        await (await _factory()._create_evaluator_node(node))({})
