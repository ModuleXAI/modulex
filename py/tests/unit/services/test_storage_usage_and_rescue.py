"""Storage meter + stranded-ingest rescue.

Two small surfaces that are easy to get subtly wrong:

* ``GET /files/usage`` must keep "unlimited" (null) and "blocked" (0) distinct — collapsing them
  renders an Enterprise org as permanently full.
* the rescue migration must only fail out documents the JOB QUEUE agrees are dead, never live ones.
"""
from __future__ import annotations

import pytest

from app.api import files as files_api


# ------------------------------------------------------------------ GET /files/usage

class _Auth:
    def __init__(self, organization_id="11111111-1111-1111-1111-111111111111"):
        self.current_organization_id = organization_id
        self.user_id = "user_1"


async def _usage(monkeypatch, *, used, cap, auth=None):
    async def fake_used(db, organization_id):
        return used

    async def fake_cap(db, organization_id):
        return cap

    monkeypatch.setattr(files_api, "advisory_used_bytes", fake_used)
    monkeypatch.setattr(files_api, "resolve_storage_cap_bytes", fake_cap)
    return await files_api.get_storage_usage(current_user=auth or _Auth(), db=object())


async def test_usage_reports_counter_and_cap(monkeypatch):
    result = await _usage(monkeypatch, used=1_073_741, cap=1_073_741_824)
    assert result.used_bytes == 1_073_741
    assert result.cap_bytes == 1_073_741_824


async def test_unlimited_cap_stays_null_and_is_not_coerced_to_zero(monkeypatch):
    """None means UNLIMITED. Rendering it as 0 would show an unlimited org as 100% full."""
    result = await _usage(monkeypatch, used=42, cap=None)
    assert result.cap_bytes is None
    assert result.model_dump()["cap_bytes"] is None


async def test_zero_cap_is_preserved_as_zero(monkeypatch):
    """0 is a real value meaning BLOCKED, and must survive as 0 rather than becoming null."""
    result = await _usage(monkeypatch, used=0, cap=0)
    assert result.cap_bytes == 0


async def test_usage_requires_an_active_organization(monkeypatch):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as excinfo:
        await _usage(monkeypatch, used=1, cap=1, auth=_Auth(organization_id=None))
    assert excinfo.value.status_code == 400


async def test_usage_reads_the_same_counter_the_upload_gate_enforces(monkeypatch):
    """The meter must not grow its own accounting — it has to call the shared helpers."""
    seen = {}

    async def fake_used(db, organization_id):
        seen["used_org"] = organization_id
        return 7

    async def fake_cap(db, organization_id):
        seen["cap_org"] = organization_id
        return 9

    monkeypatch.setattr(files_api, "advisory_used_bytes", fake_used)
    monkeypatch.setattr(files_api, "resolve_storage_cap_bytes", fake_cap)
    auth = _Auth()
    await files_api.get_storage_usage(current_user=auth, db=object())
    assert seen["used_org"] == auth.current_organization_id
    assert seen["cap_org"] == auth.current_organization_id


# ------------------------------------------------------------------ stranded-ingest rescue

def test_rescue_requires_both_the_queue_check_and_the_age_guard():
    """Either condition alone has a false positive; the pair is what makes it safe.

    Shape assertions only — that the statement is EXECUTABLE was proven by running it against a
    real database, because SQL text can look correct and still fail type resolution at execute time.
    """
    from migrations.schema.rescue_stranded_kb_documents import RESCUE_SQL

    assert "NOT EXISTS" in RESCUE_SQL
    assert "procrastinate_jobs" in RESCUE_SQL
    assert "'ingest_document'" in RESCUE_SQL
    assert "'todo', 'doing'" in RESCUE_SQL, "only queued/running jobs count as alive"
    assert "args->>'document_id'" in RESCUE_SQL
    assert "CAST(:age AS interval)" in RESCUE_SQL, "an untyped interval parameter breaks resolution"


def test_rescue_only_touches_processing_and_only_marks_failed():
    """It must not requeue, and must not sweep up 'pending' (already handled at enqueue time)."""
    from migrations.schema.rescue_stranded_kb_documents import RESCUE_SQL

    assert "d.status = 'processing'" in RESCUE_SQL
    assert "'pending'" not in RESCUE_SQL
    assert "status = 'failed'" in RESCUE_SQL
    # A rescue that re-enqueued would re-run and re-charge ingests nobody asked for.
    assert "INSERT" not in RESCUE_SQL.upper()


def test_rescue_age_threshold_is_a_timedelta_that_outlasts_the_enqueue_window():
    """A string here type-checks fine in Python and then fails at the driver.

    The CAST in the statement declares the parameter as an interval, so the driver requires a real
    timedelta: passing "15 minutes" raises "'str' object has no attribute 'days'" at execute time.
    """
    from datetime import timedelta

    from migrations.schema.rescue_stranded_kb_documents import STRANDED_AFTER

    assert isinstance(STRANDED_AFTER, timedelta)
    assert STRANDED_AFTER >= timedelta(minutes=5)
