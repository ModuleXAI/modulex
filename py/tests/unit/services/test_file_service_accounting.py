"""Files register/finalize accounting invariants (Phase 2b).

Pins the money-critical ordering:
  * claim the row FIRST; ONLY the INSERT winner reserves storage (single charge on a race)
  * a CONFLICT-loser neither reserves nor deletes the object (the winner owns that same key)
  * a QUOTA BREACH does compensating-delete the object (this caller owns it) and raises
  * soft-delete stamps deleted_at and NEVER releases bytes
  * overwrite applies the signed delta and deletes the OLD object only AFTER commit
  * restore is refused while the organization is archived
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy.exc import IntegrityError

import app.services.storage.file_service as file_service_module
from app.models.organization_file import OrganizationFile
from app.services.storage.file_service import (
    FileQuotaExceededError,
    FileService,
    FileValidationError,
    _is_unique_violation,
    _utcnow,
)

_ORG = str(uuid.uuid4())
_FILE = uuid.uuid4()
_KEY = f"{_ORG}/{_FILE}/report.pdf"


class _R:
    """Result stub supporting both access shapes used by the service."""

    def __init__(self, value=None, rowcount=1):
        self._value = value
        self.rowcount = rowcount

    def scalar_one_or_none(self):
        return self._value

    def scalar(self):
        return self._value

    def first(self):
        return self._value


class _FakeDB:
    def __init__(self, results, log):
        self._results = list(results)
        self.log = log
        self.committed = False
        self.rolled_back = False

    async def execute(self, *args, **kwargs):
        self.log.append("execute")
        return self._results.pop(0) if self._results else _R(None)

    async def commit(self):
        self.committed = True
        self.log.append("commit")

    async def rollback(self):
        self.rolled_back = True
        self.log.append("rollback")


class _FakeStorage:
    def __init__(self, log, size=1024):
        self.log = log
        self.size = size
        self.deleted = []

    async def get_blob_properties(self, key):
        return {"size": self.size, "content_type": "application/pdf", "content_md5": None}

    async def delete(self, key):
        self.deleted.append(key)
        self.log.append("delete")
        return True


def _row(deleted_at=None, size=1024, key=_KEY, name="report.pdf"):
    return OrganizationFile(
        id=_FILE,
        organization_id=uuid.UUID(_ORG),
        user_id=None,
        folder_id=None,
        context="files",
        key=key,
        original_name=name,
        content_type="application/pdf",
        size=size,
        deleted_at=deleted_at,
        uploaded_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )


def _service(monkeypatch, results, cap=10 * 1024 ** 3, reserve_ok=True):
    log: list[str] = []
    svc = FileService.__new__(FileService)  # bypass __init__ (no real backend)
    svc.db = _FakeDB(results, log)
    svc.storage = _FakeStorage(log)

    async def _cap(db, organization_id):
        return cap

    calls = {"reserve": [], "release": []}

    async def _reserve(db, organization_id, delta, cap_):
        calls["reserve"].append(delta)
        log.append("reserve")
        return reserve_ok

    async def _release(db, organization_id, delta):
        calls["release"].append(delta)
        log.append("release")

    monkeypatch.setattr(file_service_module, "resolve_storage_cap_bytes", _cap)
    monkeypatch.setattr(file_service_module, "reserve_storage_bytes", _reserve)
    monkeypatch.setattr(file_service_module, "release_storage_bytes", _release)
    return svc, calls, log


# ------------------------------------------------------------------ register

async def test_winner_reserves_exactly_once(monkeypatch):
    # claim -> winner id; then post-commit read-back
    svc, calls, _ = _service(monkeypatch, [_R(_FILE), _R(_row())])
    result = await svc.register_uploaded_file(
        organization_id=_ORG, user_id=None, file_id=_FILE, key=_KEY,
        original_name="report.pdf", content_type="application/pdf",
    )
    assert result["id"] == str(_FILE)
    assert calls["reserve"] == [1024], "winner must reserve the VERIFIED size exactly once"
    assert svc.db.committed is True
    assert svc.storage.deleted == [], "a successful register must not delete the object"


async def test_conflict_loser_does_not_reserve_and_does_not_delete(monkeypatch):
    """The winner's row points at this same key — deleting it would destroy the winner's file."""
    # claim -> no row (conflict); then the existing-row lookup
    svc, calls, _ = _service(monkeypatch, [_R(None), _R(_row())])
    result = await svc.register_uploaded_file(
        organization_id=_ORG, user_id=None, file_id=_FILE, key=_KEY,
        original_name="report.pdf",
    )
    assert result["id"] == str(_FILE)
    assert calls["reserve"] == [], "conflict-loser must NOT reserve (single charge on race)"
    assert svc.storage.deleted == [], "conflict-loser must NOT delete the winner's object"
    assert svc.db.committed is False


async def test_quota_breach_compensating_deletes_and_raises(monkeypatch):
    """A breach is a DIFFERENT path from a conflict: here the object is ours to clean up."""
    # claim -> winner id; then (post-rollback) the usage read that populates the denial's `current`.
    svc, calls, log = _service(monkeypatch, [_R(_FILE), _R(2048)], reserve_ok=False)
    with pytest.raises(FileQuotaExceededError) as excinfo:
        await svc.register_uploaded_file(
            organization_id=_ORG, user_id=None, file_id=_FILE, key=_KEY,
            original_name="report.pdf",
        )
    # The denial must carry current/limit so the API can emit a structured upgrade CTA.
    assert excinfo.value.limit == 10 * 1024 ** 3
    assert excinfo.value.current == 2048
    assert calls["reserve"] == [1024]
    assert svc.db.rolled_back is True
    assert svc.storage.deleted == [_KEY], "quota breach must compensating-delete the object"
    # the object is deleted only AFTER the transaction is undone
    assert log.index("rollback") < log.index("delete")


async def test_register_rejects_foreign_org_key(monkeypatch):
    svc, calls, _ = _service(monkeypatch, [])
    with pytest.raises(FileValidationError):
        await svc.register_uploaded_file(
            organization_id=_ORG, user_id=None, file_id=_FILE,
            key=f"{uuid.uuid4()}/{_FILE}/report.pdf",  # another org's prefix
            original_name="report.pdf",
        )
    assert calls["reserve"] == []


async def test_register_rejects_empty_object(monkeypatch):
    svc, _, _ = _service(monkeypatch, [])
    svc.storage.size = 0
    with pytest.raises(FileValidationError):
        await svc.register_uploaded_file(
            organization_id=_ORG, user_id=None, file_id=_FILE, key=_KEY,
            original_name="report.pdf",
        )


# ------------------------------------------------------------------ lifecycle

async def test_soft_delete_never_releases_bytes(monkeypatch):
    svc, calls, _ = _service(monkeypatch, [_R(None, rowcount=1)])
    await svc.soft_delete_file(_ORG, _FILE)
    assert calls["release"] == [], "soft-delete must NEVER credit the storage counter"
    assert svc.db.committed is True


async def test_restore_refused_when_organization_archived(monkeypatch):
    svc, _, _ = _service(monkeypatch, [_R(False)])  # Organization.is_active -> False
    with pytest.raises(FileValidationError):
        await svc.restore_file(_ORG, _FILE)


# ------------------------------------------------------------------ overwrite

async def test_overwrite_grows_reserves_delta_and_deletes_old_after_commit(monkeypatch):
    new_key = f"{_ORG}/{_FILE}/report-v2.pdf"
    # locked row (old size 400) -> UPDATE -> post-commit read-back
    svc, calls, log = _service(monkeypatch, [_R(_row(size=400)), _R(None), _R(_row(key=new_key))])
    svc.storage.size = 1024  # new object is larger
    result = await svc.overwrite_file(
        organization_id=_ORG, file_id=_FILE, new_key=new_key
    )
    assert result["key"] == new_key
    assert calls["reserve"] == [624], "must reserve the exact signed delta (1024-400)"
    # The OLD object must survive until the commit succeeds.
    assert svc.storage.deleted == [_KEY]
    assert log.index("commit") < log.index("delete")


async def test_timestamps_written_are_timezone_aware():
    """Naive timestamps would break the Phase-7 retention sweep's tz-aware cutoff comparison."""
    now = _utcnow()
    assert now.tzinfo is not None and now.utcoffset() is not None


def test_unique_violation_detected_by_sqlstate_not_message():
    """SQLSTATE 23505, not a substring match — a message mentioning 'unique' must not fool it."""

    class _Orig(Exception):
        def __init__(self, sqlstate):
            self.sqlstate = sqlstate

    assert _is_unique_violation(IntegrityError("s", {}, _Orig("23505"))) is True
    # A different constraint class (e.g. FK violation) must NOT be swallowed as retryable.
    assert _is_unique_violation(IntegrityError("s", {}, _Orig("23503"))) is False
    # A plain error whose text merely mentions "duplicate"/"unique" is not a unique violation.
    assert _is_unique_violation(IntegrityError("duplicate unique", {}, Exception("unique"))) is False


async def test_overwrite_shrinks_releases_delta(monkeypatch):
    new_key = f"{_ORG}/{_FILE}/small.pdf"
    svc, calls, _ = _service(monkeypatch, [_R(_row(size=4096)), _R(None), _R(_row(key=new_key))])
    svc.storage.size = 1024  # new object is smaller
    await svc.overwrite_file(organization_id=_ORG, file_id=_FILE, new_key=new_key)
    assert calls["reserve"] == [], "shrinking must not reserve"
    assert calls["release"] == [3072], "must release the exact signed delta (4096-1024)"


# ------------------------------------------------- review-driven regressions (2c)

async def test_register_rejects_folder_from_another_org(monkeypatch):
    """Cross-tenant FK write: folder_id is client-supplied and the FK is NOT org-composite.

    A foreign folder and an unknown folder must fail IDENTICALLY (404), so the endpoint cannot be
    used as a cross-tenant folder-existence oracle.
    """
    # First execute() is the org-pinned folder probe -> miss (foreign or unknown, indistinguishable)
    svc, calls, _ = _service(monkeypatch, [_R(None)])
    from app.services.storage.file_service import OrgFileNotFoundError

    with pytest.raises(OrgFileNotFoundError):
        await svc.register_uploaded_file(
            organization_id=_ORG, user_id=None, file_id=_FILE, key=_KEY,
            original_name="report.pdf", folder_id=uuid.uuid4(),
        )
    assert calls["reserve"] == [], "must not charge when the folder is rejected"
    assert svc.storage.deleted == [], "folder rejection is not a breach — do not delete the object"


async def test_an_unclaimable_name_deletes_the_object_and_never_charges(monkeypatch):
    """ON CONFLICT covers only the KEY index; the active-name index still raises.

    A name collision is normally absorbed by auto-suffixing (see test_file_name_dedupe.py). This
    pins the terminal case where NO claim ever lands: unlike the key-conflict (loser) case, no
    other row owns this key, so the object IS ours to clean up rather than leaving an orphaned
    blob behind a 500.
    """
    class _Orig23505(Exception):
        sqlstate = "23505"

    class _RaisingDB(_FakeDB):
        async def execute(self, *a, **k):
            self.log.append("execute")
            raise IntegrityError("INSERT", {}, _Orig23505())

    svc, calls, log = _service(monkeypatch, [])
    svc.db = _RaisingDB([], log)
    with pytest.raises(IntegrityError):
        await svc.register_uploaded_file(
            organization_id=_ORG, user_id=None, file_id=_FILE, key=_KEY,
            original_name="report.pdf",
        )
    assert svc.storage.deleted == [_KEY], "name-conflict must compensating-delete the orphan object"
    assert calls["reserve"] == [], "never charge when the claim failed"


async def test_overwrite_quota_breach_carries_limit_and_current(monkeypatch):
    """The structured denial must have real numbers, not nulls, on the overwrite path too."""
    new_key = f"{_ORG}/{_FILE}/big.pdf"
    svc, calls, _ = _service(
        monkeypatch, [_R(_row(size=100)), _R(4096)], reserve_ok=False
    )
    svc.storage.size = 10_000
    with pytest.raises(FileQuotaExceededError) as excinfo:
        await svc.overwrite_file(organization_id=_ORG, file_id=_FILE, new_key=new_key)
    assert excinfo.value.limit == 10 * 1024 ** 3
    assert excinfo.value.current == 4096
    assert svc.storage.deleted == [new_key], "the NEW object is ours to clean on breach"
