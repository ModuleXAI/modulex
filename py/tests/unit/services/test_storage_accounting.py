"""Unit tests for the shared org storage counter primitives (Phase 2b).

ONE ``organizations.storage_used_bytes`` counter backs the storage quota for BOTH knowledge-base
documents and the Files product. These tests pin the load-bearing behaviors without a live Postgres:
the cap check and increment are a SINGLE statement, an over-cap reserve leaves the counter untouched,
an unlimited cap increments unconditionally, and a release that would underflow clamps at 0 but
raises a loud drift ALERT (it must never fail the delete).
"""
import logging
import uuid

import pytest

from app.services.storage.accounting import (
    _RELEASE_SQL,
    _RESERVE_CAPPED_SQL,
    _RESERVE_UNLIMITED_SQL,
    advisory_used_bytes,
    release_storage_bytes,
    reserve_storage_bytes,
)

_ORG = str(uuid.uuid4())


class _Row:
    def __init__(self, before_value=None, after_value=None):
        self.before_value = before_value
        self.after_value = after_value


class _Result:
    def __init__(self, row=None, scalar=None):
        self._row = row
        self._scalar = scalar

    def first(self):
        return self._row

    def scalar(self):
        return self._scalar


class _FakeDB:
    """Records executed statements and returns a scripted result."""

    def __init__(self, result=None):
        self.result = result if result is not None else _Result(row=_Row())
        self.statements = []
        self.params = []

    async def execute(self, stmt, params=None):
        self.statements.append(str(stmt))
        self.params.append(params)
        return self.result


# ------------------------------------------------------------------ reserve

async def test_reserve_uses_single_statement_with_cap_predicate():
    db = _FakeDB(_Result(row=_Row()))
    ok = await reserve_storage_bytes(db, _ORG, 100, cap=1000)
    assert ok is True
    # ONE statement that both checks the cap and increments — not a read-then-write.
    assert len(db.statements) == 1
    assert "storage_used_bytes + :delta <= :cap" in db.statements[0]
    assert db.params[0]["delta"] == 100 and db.params[0]["cap"] == 1000


async def test_reserve_over_cap_returns_false_and_leaves_counter_untouched():
    # 0 rows returned => the WHERE predicate rejected the increment.
    db = _FakeDB(_Result(row=None))
    ok = await reserve_storage_bytes(db, _ORG, 500, cap=100)
    assert ok is False


async def test_reserve_unlimited_cap_increments_unconditionally():
    db = _FakeDB(_Result(row=_Row()))
    ok = await reserve_storage_bytes(db, _ORG, 100, cap=None)
    assert ok is True
    assert "<= :cap" not in db.statements[0]
    assert "cap" not in (db.params[0] or {})


async def test_reserve_zero_or_negative_is_a_noop():
    db = _FakeDB()
    assert await reserve_storage_bytes(db, _ORG, 0, cap=10) is True
    assert await reserve_storage_bytes(db, _ORG, -5, cap=10) is True
    assert db.statements == []  # never touches the DB


# ------------------------------------------------------------------ release

async def test_release_decrements_without_alert_when_sufficient(caplog):
    db = _FakeDB(_Result(row=_Row(before_value=1000, after_value=900)))
    with caplog.at_level(logging.ERROR):
        await release_storage_bytes(db, _ORG, 100)
    assert len(db.statements) == 1
    assert "GREATEST(0" in db.statements[0]
    assert "[STORAGE][DRIFT]" not in caplog.text


async def test_release_underflow_clamps_but_alerts(caplog):
    """Drift must be surfaced loudly — but a delete is never failed over it."""
    db = _FakeDB(_Result(row=_Row(before_value=10, after_value=0)))
    with caplog.at_level(logging.ERROR):
        await release_storage_bytes(db, _ORG, 500)  # release more than held
    assert "[STORAGE][DRIFT]" in caplog.text
    assert "underflow" in caplog.text.lower()


async def test_release_missing_org_warns_and_returns(caplog):
    db = _FakeDB(_Result(row=None))
    with caplog.at_level(logging.WARNING):
        await release_storage_bytes(db, _ORG, 100)
    assert "release skipped" in caplog.text


async def test_release_zero_is_a_noop():
    db = _FakeDB()
    await release_storage_bytes(db, _ORG, 0)
    assert db.statements == []


# ------------------------------------------------------------------ read

async def test_advisory_used_bytes_reads_counter():
    db = _FakeDB(_Result(scalar=4096))
    assert await advisory_used_bytes(db, _ORG) == 4096


async def test_advisory_used_bytes_defaults_to_zero():
    db = _FakeDB(_Result(scalar=None))
    assert await advisory_used_bytes(db, _ORG) == 0


# ------------------------------------------------------------------ SQL shape

def test_sql_statements_are_single_atomic_updates():
    # The capped reserve must check and increment in one UPDATE (no separate SELECT).
    assert _RESERVE_CAPPED_SQL.strip().startswith("UPDATE organizations")
    assert "RETURNING" in _RESERVE_CAPPED_SQL
    assert _RESERVE_UNLIMITED_SQL.strip().startswith("UPDATE organizations")
    # Release must clamp and expose the PRE value so underflow is detectable.
    assert "GREATEST(0" in _RELEASE_SQL
    assert "before_value" in _RELEASE_SQL
    assert "FOR UPDATE" in _RELEASE_SQL
