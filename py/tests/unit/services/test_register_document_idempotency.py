"""Register-idempotency under a concurrent race (Phase 2b).

``register_uploaded_document`` mints a DETERMINISTIC document_id (carried in the signed upload
token), so two concurrent registers of the same token collide on the primary key. The contract is:
the race loser returns the winner's existing row (and is not re-charged), never a 500.

This is subtle because the session has autoflush ON: the storage-reserve call issues DB work, which
flushes the pending INSERT, so the duplicate-key IntegrityError surfaces from the RESERVE rather
than from commit(). This test pins that the reserve is inside the guarded block — if someone moves
it back out, the race regresses to an unhandled 500.

A fake session is used deliberately: real autoflush ordering needs Postgres, but the contract under
test is "an IntegrityError raised anywhere in the insert/reserve/commit block yields the winner".
"""
from __future__ import annotations

import uuid

from sqlalchemy.exc import IntegrityError

from app.models.knowledge_base import KBDocument
from app.services.knowledge.document_service import DocumentService

_ORG = str(uuid.uuid4())
_KB = uuid.uuid4()
_DOC = uuid.uuid4()


class _Result:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


class _FakeDB:
    """First execute() = the idempotent existence probe (miss); later = the winner lookup."""

    def __init__(self, winner):
        self._winner = winner
        self.execute_calls = 0
        self.rolled_back = False
        self.committed = False
        self.added = []

    def add(self, obj):
        self.added.append(obj)

    async def execute(self, *args, **kwargs):
        self.execute_calls += 1
        # 1st call: the up-front "already registered?" probe -> miss (so we proceed to insert).
        # Any later call: the post-IntegrityError winner lookup -> the concurrent winner.
        return _Result(None if self.execute_calls == 1 else self._winner)

    async def commit(self):
        self.committed = True

    async def rollback(self):
        self.rolled_back = True

    async def refresh(self, obj):  # pragma: no cover - not reached in this test
        return obj


class _FakeStorage:
    def persisted_path(self, key: str) -> str:
        return f"azure://cont/{key}"

    async def get_blob_properties(self, key):  # pragma: no cover - unused here
        return {"size": 10, "content_type": None, "content_md5": None}

    async def delete(self, path):  # pragma: no cover - unused here
        return True


def _winner_doc() -> KBDocument:
    return KBDocument(
        id=_DOC,
        knowledge_base_id=_KB,
        filename="report.pdf",
        file_type="pdf",
        file_size_bytes=1234,
        file_hash=None,
        storage_path=f"azure://cont/{_ORG}/{_KB}/{_DOC}/report.pdf",
        status="pending",
        chunk_count=0,
        token_count=0,
    )


def _service(monkeypatch, db):
    svc = DocumentService.__new__(DocumentService)  # bypass __init__
    svc.db = db
    svc.storage = _FakeStorage()

    async def _ok_kb(self, knowledge_base_id, organization_id):
        return object()

    async def _ok_limits(self, organization_id, knowledge_base_id, file_size):
        return None

    monkeypatch.setattr(DocumentService, "_validate_knowledge_base_access", _ok_kb)
    monkeypatch.setattr(DocumentService, "_enforce_plan_storage_limits", _ok_limits)
    return svc


async def test_race_loser_returns_winner_when_reserve_raises_integrity_error(monkeypatch):
    """IntegrityError from the RESERVE (autoflush of the pending INSERT) must be handled."""
    winner = _winner_doc()
    db = _FakeDB(winner)
    svc = _service(monkeypatch, db)

    async def _reserve_raises(self, organization_id, file_size, storage_path):
        # Simulates autoflush flushing the pending INSERT into a duplicate-key violation.
        raise IntegrityError("INSERT ...", {}, Exception("duplicate key"))

    monkeypatch.setattr(
        DocumentService, "_reserve_storage_for_new_document", _reserve_raises
    )

    result = await svc.register_uploaded_document(
        knowledge_base_id=_KB,
        organization_id=_ORG,
        document_id=_DOC,
        storage_key=f"{_ORG}/{_KB}/{_DOC}/report.pdf",
        filename="report.pdf",
        verified_size=1234,
        uploaded_by_user_id=str(uuid.uuid4()),
        content_type="application/pdf",
        queue_processing=False,
    )

    # Graceful idempotent outcome — the winner's row, not a propagated 500.
    assert result["id"] == str(_DOC)
    assert result["status"] == "pending"
    assert db.rolled_back is True
    assert db.committed is False


async def test_existing_document_short_circuits_before_any_reserve(monkeypatch):
    """A sequential re-register returns the existing row without reserving again (no re-charge)."""
    winner = _winner_doc()

    class _AlreadyExistsDB(_FakeDB):
        async def execute(self, *args, **kwargs):
            self.execute_calls += 1
            return _Result(self._winner)  # probe HITS immediately

    db = _AlreadyExistsDB(winner)
    svc = _service(monkeypatch, db)

    called = {"reserve": False}

    async def _reserve_spy(self, organization_id, file_size, storage_path):
        called["reserve"] = True

    monkeypatch.setattr(DocumentService, "_reserve_storage_for_new_document", _reserve_spy)

    result = await svc.register_uploaded_document(
        knowledge_base_id=_KB,
        organization_id=_ORG,
        document_id=_DOC,
        storage_key=f"{_ORG}/{_KB}/{_DOC}/report.pdf",
        filename="report.pdf",
        verified_size=1234,
        uploaded_by_user_id=str(uuid.uuid4()),
        queue_processing=False,
    )

    assert result["id"] == str(_DOC)
    assert called["reserve"] is False, "re-register must not reserve storage again"
    assert db.added == [], "re-register must not stage a second INSERT"
