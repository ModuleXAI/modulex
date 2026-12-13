"""Duplicate display names are auto-suffixed at register, not rejected.

Uploading ``report.pdf`` into a folder that already has one is an ordinary thing to do — the bytes
are fine and only the LABEL collides — so register takes the next free ``report (n).pdf`` instead of
failing the upload with a 400.

Pinned here:
  * the first collision retries under ``(1)``, and the row is charged exactly ONCE
  * the free number is the first gap, and a SOFT-DELETED namesake does not occupy one
  * LIKE metacharacters in the filename cannot widen the sibling lookup
  * storage-KEY idempotency is untouched: re-registering the same key returns the existing row,
    with no suffix and no second charge
  * every path that leaves the claim without a row cleans up the uploaded object
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.sql.dml import Insert

import app.services.storage.file_service as file_service_module
from app.models.organization_file import OrganizationFile
from app.services.storage.file_service import (
    FILE_NAME_UNIQUE_INDEX,
    FILE_PRIMARY_KEY,
    MAX_DISPLAY_NAME_CHARS,
    MAX_NAME_DEDUPE_ATTEMPTS,
    FileService,
    FileValidationError,
)

_ORG = str(uuid.uuid4())
_FILE = uuid.uuid4()
_KEY = f"{_ORG}/{_FILE}/report.pdf"


class _Orig23505(Exception):
    sqlstate = "23505"
    constraint_name = FILE_NAME_UNIQUE_INDEX


def _row(name="report.pdf", key=_KEY, deleted_at=None):
    return OrganizationFile(
        id=_FILE,
        organization_id=uuid.UUID(_ORG),
        user_id=None,
        folder_id=None,
        context="files",
        key=key,
        original_name=name,
        content_type="application/pdf",
        size=1024,
        deleted_at=deleted_at,
        uploaded_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )


class _Res:
    def __init__(self, row=None, names=()):
        self._row = row
        self._names = list(names)

    def scalar_one_or_none(self):
        return self._row

    def scalar(self):
        return self._row

    def scalars(self):
        return self

    def all(self):
        return self._names


class _ScriptedDB:
    """Session that fails the claim INSERT ``collisions`` times, then lets it through."""

    def __init__(self, *, collisions=0, siblings=(), final_name="report.pdf"):
        self.collisions = collisions
        self.siblings = list(siblings)
        self.final_name = final_name
        self.inserted_names: list[str] = []
        self.like_patterns: list[str] = []
        self.like_sql: list[str] = []
        self.rolled_back = 0
        self.committed = False

    async def execute(self, stmt, *a, **k):
        if isinstance(stmt, Insert):
            self.inserted_names.append(stmt.compile().params["original_name"])
            if self.collisions > 0:
                self.collisions -= 1
                raise IntegrityError("INSERT", {}, _Orig23505())
            return _Res(row=_FILE)
        compiled = stmt.compile()
        if "LIKE" in str(compiled).upper():
            self.like_sql.append(str(compiled))
            self.like_patterns.append(
                next(v for k_, v in compiled.params.items() if "original_name" in k_)
            )
            return _Res(names=self.siblings)
        return _Res(row=_row(name=self.final_name))  # the read-back after commit

    async def commit(self):
        self.committed = True

    async def rollback(self):
        self.rolled_back += 1


class _FakeStorage:
    def __init__(self):
        self.deleted: list[str] = []

    async def get_blob_properties(self, key):
        return {"size": 1024, "content_type": "application/pdf", "content_md5": None}

    async def delete(self, key):
        self.deleted.append(key)
        return True


def _service(monkeypatch, db, *, reserve_ok=True):
    svc = FileService.__new__(FileService)
    svc.db = db
    svc.storage = _FakeStorage()
    calls = {"reserve": []}

    async def _cap(db_, organization_id):
        return 10 * 1024 ** 3

    async def _reserve(db_, organization_id, delta, cap_):
        calls["reserve"].append(delta)
        return reserve_ok

    async def _used(db_, organization_id):
        return 0

    monkeypatch.setattr(file_service_module, "resolve_storage_cap_bytes", _cap)
    monkeypatch.setattr(file_service_module, "reserve_storage_bytes", _reserve)
    monkeypatch.setattr(file_service_module, "advisory_used_bytes", _used)
    return svc, calls


async def _register(svc, name="report.pdf", key=_KEY):
    return await svc.register_uploaded_file(
        organization_id=_ORG, user_id=None, file_id=_FILE, key=key, original_name=name,
    )


# ------------------------------------------------------------------ suffixing

async def test_a_colliding_name_is_suffixed_instead_of_rejected(monkeypatch):
    db = _ScriptedDB(collisions=1, siblings=["report.pdf"], final_name="report (1).pdf")
    svc, calls = _service(monkeypatch, db)

    result = await _register(svc)

    assert db.inserted_names == ["report.pdf", "report (1).pdf"]
    assert result["original_name"] == "report (1).pdf"
    assert calls["reserve"] == [1024], "the retried claim must still charge exactly once"
    assert svc.storage.deleted == [], "a suffixed upload keeps its object"


async def test_the_suffix_goes_before_the_extension(monkeypatch):
    """'report (1).pdf', never 'report.pdf (1)' — the extension has to keep working."""
    db = _ScriptedDB(collisions=1, siblings=["report.pdf"])
    svc, _ = _service(monkeypatch, db)

    await _register(svc)

    assert db.inserted_names[1] == "report (1).pdf"


async def test_the_free_number_is_the_first_gap(monkeypatch):
    db = _ScriptedDB(collisions=1, siblings=["report (1).pdf", "report (3).pdf"])
    svc, _ = _service(monkeypatch, db)

    await _register(svc)

    assert db.inserted_names[1] == "report (2).pdf", "reuse the gap rather than always appending"


async def test_numbers_are_taken_only_from_exact_matches(monkeypatch):
    """LIKE's '%' also matches non-digits; 'report (draft).pdf' must not consume a number."""
    db = _ScriptedDB(collisions=1, siblings=["report (draft).pdf", "report (1).pdf"])
    svc, _ = _service(monkeypatch, db)

    await _register(svc)

    assert db.inserted_names[1] == "report (2).pdf"


async def test_an_extensionless_name_is_still_suffixed(monkeypatch):
    db = _ScriptedDB(collisions=1, siblings=["LICENSE"])
    svc, _ = _service(monkeypatch, db)

    await _register(svc, name="LICENSE")

    assert db.inserted_names[1] == "LICENSE (1)"


async def test_like_metacharacters_in_the_name_are_escaped(monkeypatch):
    """'_' and '%' are legal in filenames and are LIKE wildcards — unescaped, the lookup would
    pull in unrelated siblings and could skip a genuinely free number."""
    db = _ScriptedDB(collisions=1, siblings=[])
    svc, _ = _service(monkeypatch, db)

    await _register(svc, name="my_report%v2.pdf")

    assert db.like_patterns == [r"my\_report\%v2 (%).pdf"]


# ------------------------------------------------------------------ what does NOT get a number

async def test_the_lookup_mirrors_the_partial_unique_index(monkeypatch):
    """It must consider exactly the rows the constraint considers.

    A soft-deleted 'report (1).pdf' does not occupy the index, so it must not occupy a number
    either — counting it would leave a permanent hole. Same for a non-'files' context row and for a
    sibling in a different folder.
    """
    db = _ScriptedDB(collisions=1, siblings=[])
    svc, _ = _service(monkeypatch, db)

    await _register(svc)

    sql = db.like_sql[0]
    assert "deleted_at IS NULL" in sql, "a trashed namesake must not reserve a number"
    assert "context" in sql, "the index is partial on context = 'files'"
    assert "folder_id IS NOT DISTINCT FROM" in sql, "NULL folder participates in uniqueness"
    assert "organization_id" in sql, "never scan another tenant's names"
    assert db.inserted_names[1] == "report (1).pdf"


async def test_registering_the_same_key_twice_returns_the_row_without_suffixing(monkeypatch):
    """KEY idempotency is untouched: a conflict-loser is a returned row, not a collision."""

    class _LoserDB(_ScriptedDB):
        async def execute(self, stmt, *a, **k):
            if isinstance(stmt, Insert):
                self.inserted_names.append(stmt.compile().params["original_name"])
                return _Res(row=None)  # ON CONFLICT DO NOTHING -> zero rows
            return _Res(row=_row())

    db = _LoserDB()
    svc, calls = _service(monkeypatch, db)

    result = await _register(svc)

    assert db.inserted_names == ["report.pdf"], "no retry: the key conflict is not a name conflict"
    assert result["original_name"] == "report.pdf"
    assert calls["reserve"] == [], "the bytes are charged to the winner only"
    assert svc.storage.deleted == [], "the winner's object must survive"


# ------------------------------------------------------------------ failure paths

async def test_exhausting_the_attempts_fails_and_cleans_up(monkeypatch):
    """A pathological race cannot loop forever; the object it could not claim is not orphaned."""
    db = _ScriptedDB(collisions=MAX_NAME_DEDUPE_ATTEMPTS + 1, siblings=[])
    svc, calls = _service(monkeypatch, db)

    with pytest.raises(FileValidationError):
        await _register(svc)

    assert len(db.inserted_names) == MAX_NAME_DEDUPE_ATTEMPTS, "bounded"
    assert svc.storage.deleted == [_KEY]
    assert calls["reserve"] == []


async def test_a_failure_in_the_name_lookup_does_not_orphan_the_object(monkeypatch):
    """The lookup runs INSIDE the collision handler, so its own failure must still clean up."""

    class _BrokenLookupDB(_ScriptedDB):
        async def execute(self, stmt, *a, **k):
            if isinstance(stmt, Insert):
                raise IntegrityError("INSERT", {}, _Orig23505())
            raise RuntimeError("connection lost")

    svc, calls = _service(monkeypatch, _BrokenLookupDB())

    with pytest.raises(RuntimeError):
        await _register(svc)

    assert svc.storage.deleted == [_KEY], "no row claimed the key, so the object is ours to remove"
    assert calls["reserve"] == []


async def test_only_the_name_index_is_retried(monkeypatch):
    """A primary-key clash means a row with this file_id already exists; renaming cannot help, so
    burning the whole budget on it would just be eight round-trips to the same rejection."""

    class _PKViolation(Exception):
        sqlstate = "23505"
        constraint_name = FILE_PRIMARY_KEY

    class _PKDB(_ScriptedDB):
        async def execute(self, stmt, *a, **k):
            if isinstance(stmt, Insert):
                self.inserted_names.append(stmt.compile().params["original_name"])
                raise IntegrityError("INSERT", {}, _PKViolation())
            return _Res()

    svc, _ = _service(monkeypatch, _PKDB())

    with pytest.raises(IntegrityError):
        await _register(svc)

    assert len(db_names := svc.db.inserted_names) == 1, f"no retry, got {db_names}"


async def test_a_primary_key_clash_must_not_delete_the_object(monkeypatch):
    """That row — possibly SOFT-DELETED, which the active-key arbiter cannot see — points at this
    very key. Deleting the object would empty out a file the user can still restore."""

    class _PKViolation(Exception):
        sqlstate = "23505"
        constraint_name = FILE_PRIMARY_KEY

    class _PKDB(_ScriptedDB):
        async def execute(self, stmt, *a, **k):
            if isinstance(stmt, Insert):
                raise IntegrityError("INSERT", {}, _PKViolation())
            return _Res()

    svc, _ = _service(monkeypatch, _PKDB())

    with pytest.raises(IntegrityError):
        await _register(svc)

    assert svc.storage.deleted == [], "the existing row's bytes are not ours to destroy"


async def test_an_unattributed_23505_is_still_treated_as_a_name_clash(monkeypatch):
    """Not every driver reports which index objected; falling back to the old behaviour keeps a
    silent driver from turning every duplicate name into a hard failure."""

    class _Anonymous(Exception):
        sqlstate = "23505"  # no constraint_name

    class _AnonDB(_ScriptedDB):
        async def execute(self, stmt, *a, **k):
            if isinstance(stmt, Insert):
                self.inserted_names.append(stmt.compile().params["original_name"])
                if self.collisions > 0:
                    self.collisions -= 1
                    raise IntegrityError("INSERT", {}, _Anonymous())
                return _Res(row=_FILE)
            return await _ScriptedDB.execute(self, stmt, *a, **k)

    db = _AnonDB(collisions=1, siblings=["report.pdf"])
    svc, _ = _service(monkeypatch, db)

    await _register(svc)

    assert db.inserted_names == ["report.pdf", "report (1).pdf"]


async def test_the_suffix_strictly_increases_within_one_request(monkeypatch):
    """Rival uploads are uncommitted and therefore invisible to the lookup, so it can keep handing
    back the same free number. Without a floor, concurrent uploads would starve the budget."""
    db = _ScriptedDB(collisions=3, siblings=[])  # the lookup never sees a sibling
    svc, _ = _service(monkeypatch, db)

    await _register(svc)

    assert db.inserted_names == [
        "report.pdf", "report (1).pdf", "report (2).pdf", "report (3).pdf",
    ], "each attempt must try a number this request has not tried"


# ------------------------------------------------------------------ name shaping

def test_a_dotfile_is_numbered_after_the_name_not_inside_it():
    """'.env' has no stem to number; ' (1).env' would look like a different file entirely."""
    assert FileService._suffixed_name(".env", 1) == ".env (1)"


def test_the_suffix_never_overflows_the_column():
    """An over-long name raises a DataError, which is NOT an IntegrityError and so escapes the
    retry loop — a clean rename would surface as a 500."""
    name = "a" * (MAX_DISPLAY_NAME_CHARS - 4) + ".pdf"
    assert len(name) == MAX_DISPLAY_NAME_CHARS

    suffixed = FileService._suffixed_name(name, 1)

    assert len(suffixed) <= MAX_DISPLAY_NAME_CHARS
    assert suffixed.endswith(" (1).pdf"), "trimming takes from the stem, not the extension"


def test_trimming_still_leaves_room_for_a_multi_digit_suffix():
    name = "b" * MAX_DISPLAY_NAME_CHARS
    assert len(FileService._suffixed_name(name, 1234)) <= MAX_DISPLAY_NAME_CHARS


async def test_a_non_unique_integrity_error_still_surfaces(monkeypatch):
    """Only 23505 is retryable; an FK violation is a real error and must not be renamed away."""

    class _FKViolation(Exception):
        sqlstate = "23503"

    class _FKDB(_ScriptedDB):
        async def execute(self, stmt, *a, **k):
            if isinstance(stmt, Insert):
                raise IntegrityError("INSERT", {}, _FKViolation())
            return _Res()

    svc, _ = _service(monkeypatch, _FKDB())

    with pytest.raises(IntegrityError):
        await _register(svc)

    assert svc.storage.deleted == [_KEY]
