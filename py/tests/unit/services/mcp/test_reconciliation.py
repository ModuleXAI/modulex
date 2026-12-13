from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.services.mcp import reconciliation


class _Result:
    def __init__(self, *, rows=None, scalar=None):
        self._rows = rows or []
        self._scalar = scalar

    def scalars(self):
        return self

    def all(self):
        return self._rows

    def scalar_one_or_none(self):
        return self._scalar


class _Session:
    def __init__(self, invocation):
        self.invocation = invocation
        self.execute_count = 0
        self.commit_count = 0

    async def execute(self, _statement):
        self.execute_count += 1
        if self.execute_count == 2:
            return _Result(rows=[self.invocation])
        return _Result(scalar=None)

    async def commit(self):
        self.commit_count += 1


class _SessionContext:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, *_args):
        return None


class _PublicationSession:
    def __init__(self, results):
        self.results = iter(results)
        self.statements: list[str] = []
        self.raw_statements: list[object] = []
        self.commit_count = 0

    async def execute(self, statement):
        self.raw_statements.append(statement)
        self.statements.append(str(statement))
        return next(self.results)

    async def commit(self):
        self.commit_count += 1


class _PublicationSessionMaker:
    def __init__(self, sessions):
        self.sessions = iter(sessions)

    def __call__(self):
        return _SessionContext(next(self.sessions))


@pytest.mark.asyncio
async def test_expired_invocation_is_terminalized_and_audited(monkeypatch) -> None:
    now = datetime.now(UTC)
    invocation = SimpleNamespace(
        id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        server_id=uuid.uuid4(),
        mcp_service_principal_id=None,
        workflow_tool_id=uuid.uuid4(),
        builtin_tool_id=None,
        actor_user_id=None,
        mcp_key_id=uuid.uuid4(),
        mcp_oauth_grant_id=None,
        correlation_id=uuid.uuid4(),
        lease_owner="replica",
        lease_expires_at=now - timedelta(seconds=1),
    )
    invocation.mcp_service_principal_id = invocation.server_id
    session = _Session(invocation)
    audit_events: list[dict] = []

    class Audit:
        def __init__(self, _db):
            pass

        async def log_mcp_event(self, **kwargs):
            audit_events.append(kwargs)

    monkeypatch.setattr(reconciliation, "AuditService", Audit)

    reconciled = await reconciliation.reconcile_expired_mcp_invocations(
        session_maker=lambda: _SessionContext(session),
        now=now,
    )

    assert reconciled == 1
    assert invocation.status == "indeterminate"
    assert invocation.error_code == "prior_invocation_indeterminate"
    assert invocation.retryable is True
    assert invocation.lease_owner is None
    assert invocation.lease_expires_at is None
    assert audit_events[0]["mcp_invocation_id"] == invocation.id
    assert audit_events[0]["mcp_server_id"] == invocation.server_id
    assert session.commit_count == 1


@pytest.mark.asyncio
async def test_publication_repair_is_bounded_skip_locked_and_counts_changes(
    monkeypatch,
) -> None:
    organization_id = uuid.uuid4()
    changed_server = SimpleNamespace(
        id=uuid.uuid4(),
        organization_id=organization_id,
        owner_user_id=None,
        created_by_user_id=None,
        version=3,
    )
    healthy_server = SimpleNamespace(
        id=uuid.uuid4(),
        organization_id=organization_id,
        owner_user_id=None,
        created_by_user_id=None,
        version=7,
    )
    candidate_session = _PublicationSession(
        [_Result(rows=[organization_id])]
    )
    organization_session = _PublicationSession(
        [_Result(rows=[changed_server, healthy_server])]
    )
    maker = _PublicationSessionMaker([candidate_session, organization_session])
    locked: list[uuid.UUID] = []
    reconciled: list[uuid.UUID] = []

    async def lock_scope(_db, current_organization_id):
        locked.append(current_organization_id)

    class Service:
        def __init__(self, _db):
            pass

        async def reconcile_server_workflow_scope(self, **kwargs):
            assert kwargs["actor_user_id"] is None
            reconciled.append(kwargs["server_id"])
            if kwargs["server_id"] == changed_server.id:
                changed_server.version += 1
            return SimpleNamespace()

    monkeypatch.setattr(reconciliation, "lock_mcp_publication_scope", lock_scope)
    monkeypatch.setattr(reconciliation, "McpControlPlaneService", Service)

    repaired = await reconciliation.reconcile_mcp_workflow_publications(
        session_maker=maker,
        batch_size=2,
    )

    assert repaired == 1
    assert locked == [organization_id]
    assert reconciled == [changed_server.id, healthy_server.id]
    assert organization_session.commit_count == 1
    assert organization_session.raw_statements[0]._for_update_arg.skip_locked is True


@pytest.mark.asyncio
async def test_publication_repair_rejects_unbounded_batches_and_ignores_redis(
    monkeypatch,
) -> None:
    with pytest.raises(ValueError, match="between 1 and 100"):
        await reconciliation.reconcile_mcp_workflow_publications(batch_size=0)

    class RedisMustNotBeRead:
        def __getattr__(self, _name):
            raise AssertionError("publication repair must not depend on Redis")

    monkeypatch.setattr(reconciliation, "redis_client", RedisMustNotBeRead(), raising=False)
    candidate_session = _PublicationSession([_Result(rows=[])])
    repaired = await reconciliation.reconcile_mcp_workflow_publications(
        session_maker=_PublicationSessionMaker([candidate_session]),
        batch_size=1,
    )
    assert repaired == 0
