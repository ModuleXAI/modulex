"""Server-side TEXT content for org files: save, create, read, append.

The editor (and now a workflow node or agent) sends a string; the SERVER writes the bytes. That
makes these the content paths where the backend is inside the byte path, so they have to reach the
SAME accounting transaction the client-upload path uses rather than growing a second,
subtly-different one.

Pinned here:
  * the exact signed delta reaches the counter (grow, shrink, and no-op)
  * bytes land on a NEW object and the OLD one is deleted only AFTER the commit
  * a quota breach compensating-deletes the object it refused to charge for
  * a non-quota failure after the write does NOT leak the object
  * content_type survives a text edit (a .md stays markdown)
  * the org-pinned lookup happens BEFORE anything is written
  * create charges exactly the bytes it wrote, and gives them back on a quota breach
  * create mints a FRESH object key — never a key that could already be in use
  * read refuses an oversized file BEFORE downloading it
  * append is read-modify-write over the same accounting-safe save
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone

import pytest

import app.services.storage.file_service as file_service_module
from app.models.organization_file import OrganizationFile
from app.services.storage.file_service import (
    MAX_TEXT_CONTENT_BYTES,
    MAX_TEXT_READ_BYTES,
    FileNotTextError,
    FileContentConflictError,
    FileQuotaExceededError,
    FileService,
    FileTooLargeError,
    FileValidationError,
    OrgFileNotFoundError,
)


async def _async(value):
    return value

_ORG = str(uuid.uuid4())
_FILE = uuid.uuid4()
_KEY = f"{_ORG}/{_FILE}/notes.md"


class _R:
    def __init__(self, value=None, rowcount=1):
        self._value = value
        self.rowcount = rowcount

    def scalar_one_or_none(self):
        return self._value

    def scalar(self):
        return self._value


class _FakeDB:
    def __init__(self, results, log):
        self._results = list(results)
        self.log = log
        self.committed = False
        self.rolled_back = False

    async def execute(self, *a, **k):
        self.log.append("execute")
        return self._results.pop(0) if self._results else _R(None)

    async def commit(self):
        self.committed = True
        self.log.append("commit")

    async def rollback(self):
        self.rolled_back = True
        self.log.append("rollback")


class _FakeStorage:
    def __init__(self, log):
        self.log = log
        self.uploaded: list[tuple[str, bytes, str | None]] = []
        self.deleted: list[str] = []
        # What `download` hands back, per key. A key with no entry behaves like a missing blob.
        self.objects: dict[str, bytes] = {}

    async def upload(self, content, path, content_type=None):
        self.uploaded.append((path, content, content_type))
        self.objects[path] = content
        self.log.append("upload")
        return path

    async def download(self, path):
        self.log.append("download")
        if path not in self.objects:
            raise FileNotFoundError(f"File not found: {path}")
        return self.objects[path]

    async def delete(self, key):
        self.deleted.append(key)
        self.objects.pop(key, None)
        self.log.append("delete")
        return True


def _row(size=100, key=_KEY, name="notes.md", content_type="text/markdown"):
    return OrganizationFile(
        id=_FILE,
        organization_id=uuid.UUID(_ORG),
        user_id=None,
        folder_id=None,
        context="files",
        key=key,
        original_name=name,
        content_type=content_type,
        size=size,
        content_version=1,
        deleted_at=None,
        uploaded_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )


def _service(monkeypatch, results, *, cap=10 * 1024 ** 3, reserve_ok=True):
    log: list[str] = []
    calls: dict[str, list] = {"reserve": [], "release": []}
    svc = FileService.__new__(FileService)
    svc.db = _FakeDB(results, log)
    svc.storage = _FakeStorage(log)

    async def _cap(db, organization_id):
        return cap

    async def _reserve(db, organization_id, delta, cap_):
        calls["reserve"].append(delta)
        return reserve_ok

    async def _release(db, organization_id, delta):
        calls["release"].append(delta)

    async def _used(db, organization_id):
        return 999

    monkeypatch.setattr(file_service_module, "resolve_storage_cap_bytes", _cap)
    monkeypatch.setattr(file_service_module, "reserve_storage_bytes", _reserve)
    monkeypatch.setattr(file_service_module, "release_storage_bytes", _release)
    monkeypatch.setattr(file_service_module, "advisory_used_bytes", _used)
    return svc, calls, log


# ------------------------------------------------------------------ accounting

async def test_growing_text_reserves_the_exact_delta(monkeypatch):
    content = "x" * 500                       # 500 bytes, old row is 100
    svc, calls, log = _service(
        monkeypatch, [_R(_row(size=100)), _R(_row(size=100)), _R(None), _R(_row(size=500))]
    )

    result = await svc.save_text_content(
        organization_id=_ORG, file_id=_FILE, content=content
    )

    assert calls["reserve"] == [400], "must reserve exactly new_size - old_size"
    assert calls["release"] == []
    assert result["size"] == 500


async def test_shrinking_text_releases_the_exact_delta(monkeypatch):
    svc, calls, log = _service(
        monkeypatch, [_R(_row(size=500)), _R(_row(size=500)), _R(None), _R(_row(size=10))]
    )

    await svc.save_text_content(organization_id=_ORG, file_id=_FILE, content="x" * 10)

    assert calls["release"] == [490]
    assert calls["reserve"] == []


async def test_cancelled_text_save_deletes_only_an_uncommitted_revision(monkeypatch):
    svc, _, _ = _service(monkeypatch, [_R(_row()), _R(None)])
    revision_key = f"{_ORG}/{_FILE}/revision.md"
    monkeypatch.setattr(
        file_service_module,
        "build_file_revision_key",
        lambda *_args: revision_key,
    )

    async def cancel_swap(**_kwargs):
        raise asyncio.CancelledError

    monkeypatch.setattr(svc, "_swap_file_object", cancel_swap)

    with pytest.raises(asyncio.CancelledError):
        await svc.save_text_content(
            organization_id=_ORG,
            file_id=_FILE,
            content="append this",
        )

    assert revision_key in svc.storage.deleted


async def test_cancelled_text_save_never_deletes_a_committed_revision(monkeypatch):
    revision_key = f"{_ORG}/{_FILE}/committed-revision.md"
    svc, _, _ = _service(monkeypatch, [_R(_row()), _R(revision_key)])
    monkeypatch.setattr(
        file_service_module,
        "build_file_revision_key",
        lambda *_args: revision_key,
    )

    async def cancel_after_ambiguous_commit(**_kwargs):
        raise asyncio.CancelledError

    monkeypatch.setattr(svc, "_swap_file_object", cancel_after_ambiguous_commit)

    with pytest.raises(asyncio.CancelledError):
        await svc.save_text_content(
            organization_id=_ORG,
            file_id=_FILE,
            content="committed",
        )

    assert revision_key not in svc.storage.deleted


async def test_generic_swap_failure_never_deletes_a_durably_committed_revision(monkeypatch):
    revision_key = f"{_ORG}/{_FILE}/committed-generic-revision.md"
    svc, _, _ = _service(monkeypatch, [_R(_row()), _R(revision_key)])
    monkeypatch.setattr(
        file_service_module,
        "build_file_revision_key",
        lambda *_args: revision_key,
    )

    async def fail_after_ambiguous_commit(**_kwargs):
        raise RuntimeError("connection reset after commit")

    monkeypatch.setattr(svc, "_swap_file_object", fail_after_ambiguous_commit)

    with pytest.raises(RuntimeError, match="connection reset"):
        await svc.save_text_content(
            organization_id=_ORG,
            file_id=_FILE,
            content="committed",
        )

    assert revision_key not in svc.storage.deleted


async def test_cancelled_revision_upload_is_compensated(monkeypatch):
    svc, _, _ = _service(monkeypatch, [_R(_row()), _R(None)])

    async def cancel_after_object_write(content, path, content_type=None):
        await _FakeStorage.upload(svc.storage, content, path, content_type)
        raise asyncio.CancelledError

    svc.storage.upload = cancel_after_object_write

    with pytest.raises(asyncio.CancelledError):
        await svc.save_text_content(
            organization_id=_ORG,
            file_id=_FILE,
            content="not committed",
        )

    assert svc.storage.deleted == [svc.storage.uploaded[0][0]]


async def test_same_size_touches_the_counter_at_all(monkeypatch):
    """A no-op delta must not move the counter in either direction."""
    svc, calls, _ = _service(
        monkeypatch, [_R(_row(size=4)), _R(_row(size=4)), _R(None), _R(_row(size=4))]
    )

    await svc.save_text_content(organization_id=_ORG, file_id=_FILE, content="abcd")

    assert calls["reserve"] == [] and calls["release"] == []


async def test_multibyte_content_is_measured_in_BYTES_not_characters(monkeypatch):
    """A naive len(content) would under-charge every non-ASCII document."""
    content = "ş" * 100                       # 2 bytes each in UTF-8
    svc, calls, _ = _service(
        monkeypatch, [_R(_row(size=0)), _R(_row(size=0)), _R(None), _R(_row(size=200))]
    )

    await svc.save_text_content(organization_id=_ORG, file_id=_FILE, content=content)

    assert calls["reserve"] == [200], "UTF-8 byte length, not character count"


# ------------------------------------------------------------------ object lifecycle

async def test_writes_a_new_object_and_deletes_the_old_only_after_commit(monkeypatch):
    svc, _, log = _service(
        monkeypatch, [_R(_row(size=100)), _R(_row(size=100)), _R(None), _R(_row(size=3))]
    )

    await svc.save_text_content(organization_id=_ORG, file_id=_FILE, content="new")

    new_key = svc.storage.uploaded[0][0]
    assert new_key != _KEY, "a save must not overwrite the live object in place"
    assert new_key.startswith(f"{_ORG}/"), "the org prefix is the tenancy anchor"
    assert svc.storage.deleted == [_KEY]
    assert log.index("commit") < log.index("delete"), "old bytes must outlive the transaction"


async def test_uploaded_bytes_are_the_encoded_content(monkeypatch):
    svc, _, _ = _service(
        monkeypatch, [_R(_row()), _R(_row()), _R(None), _R(_row())]
    )

    await svc.save_text_content(organization_id=_ORG, file_id=_FILE, content="héllo")

    assert svc.storage.uploaded[0][1] == "héllo".encode("utf-8")


async def test_a_text_edit_does_not_change_what_the_file_is(monkeypatch):
    """Editing a .md must leave content_type as text/markdown, not retype it."""
    svc, _, _ = _service(
        monkeypatch,
        [_R(_row(content_type="text/markdown")), _R(_row(content_type="text/markdown")),
         _R(None), _R(_row(content_type="text/markdown"))],
    )

    result = await svc.save_text_content(organization_id=_ORG, file_id=_FILE, content="# hi")

    assert svc.storage.uploaded[0][2] == "text/markdown"
    assert result["content_type"] == "text/markdown"


async def test_empty_content_is_allowed(monkeypatch):
    """Clearing a file is a legitimate edit, unlike a zero-byte client upload."""
    svc, calls, _ = _service(
        monkeypatch, [_R(_row(size=50)), _R(_row(size=50)), _R(None), _R(_row(size=0))]
    )

    await svc.save_text_content(organization_id=_ORG, file_id=_FILE, content="")

    assert calls["release"] == [50]
    assert svc.storage.uploaded[0][1] == b""


# ------------------------------------------------------------------ refusals

async def test_content_over_the_ceiling_is_refused_before_anything_is_written(monkeypatch):
    svc, calls, _ = _service(monkeypatch, [])

    with pytest.raises(FileTooLargeError) as excinfo:
        await svc.save_text_content(
            organization_id=_ORG, file_id=_FILE, content="x" * (MAX_TEXT_CONTENT_BYTES + 1)
        )

    assert excinfo.value.limit == MAX_TEXT_CONTENT_BYTES
    assert excinfo.value.size == MAX_TEXT_CONTENT_BYTES + 1
    assert svc.storage.uploaded == [], "nothing may be written before the ceiling check"
    assert calls["reserve"] == []


async def test_foreign_or_missing_file_is_refused_before_anything_is_written(monkeypatch):
    """The org-pinned lookup returns None for another org's id — same as a missing one."""
    svc, calls, _ = _service(monkeypatch, [_R(None)])

    with pytest.raises(OrgFileNotFoundError):
        await svc.save_text_content(organization_id=_ORG, file_id=_FILE, content="hello")

    assert svc.storage.uploaded == [], "a foreign id must not cause a write"
    assert calls["reserve"] == []


async def test_quota_breach_deletes_the_object_it_refused_to_charge_for(monkeypatch):
    svc, calls, _ = _service(
        monkeypatch, [_R(_row(size=0)), _R(_row(size=0)), _R(None), _R(_row())], reserve_ok=False
    )

    with pytest.raises(FileQuotaExceededError) as excinfo:
        await svc.save_text_content(organization_id=_ORG, file_id=_FILE, content="x" * 900)

    new_key = svc.storage.uploaded[0][0]
    assert svc.storage.deleted == [new_key], "the just-written object must not orphan"
    assert _KEY not in svc.storage.deleted, "the file must still point at readable bytes"
    assert svc.db.rolled_back and not svc.db.committed
    assert excinfo.value.limit is not None and excinfo.value.current is not None


async def test_a_failure_after_the_write_does_not_leak_the_object(monkeypatch):
    """If the row disappears between the read and the lock, the new bytes must be cleaned up."""
    svc, _, _ = _service(monkeypatch, [_R(_row()), _R(None)])  # locked row -> None

    with pytest.raises(OrgFileNotFoundError):
        await svc.save_text_content(organization_id=_ORG, file_id=_FILE, content="hello")

    new_key = svc.storage.uploaded[0][0]
    assert svc.storage.deleted == [new_key]


# ------------------------------------------------------------------ read

async def test_read_returns_the_stored_text(monkeypatch):
    svc, _, _ = _service(monkeypatch, [_R(_row(size=5))])
    svc.storage.objects[_KEY] = "merhaba".encode("utf-8")

    assert await svc.read_text_content(organization_id=_ORG, file_id=_FILE) == "merhaba"


async def test_read_refuses_an_oversized_file_BEFORE_downloading_it(monkeypatch):
    """The point of the ceiling is to not buffer the object at all — checking after the download
    would already have spent the memory it exists to protect."""
    svc, _, log = _service(monkeypatch, [_R(_row(size=MAX_TEXT_READ_BYTES + 1))])

    with pytest.raises(FileTooLargeError) as excinfo:
        await svc.read_text_content(organization_id=_ORG, file_id=_FILE)

    assert "download" not in log, "the refusal must precede any storage traffic"
    assert excinfo.value.limit == MAX_TEXT_READ_BYTES
    assert excinfo.value.code == "file_too_large"


async def test_read_re_checks_the_size_of_the_bytes_it_actually_got(monkeypatch):
    """`size` is a counter, and counters drift. The downloaded length is the authoritative one."""
    svc, _, _ = _service(monkeypatch, [_R(_row(size=10))])  # row UNDER-reports
    svc.storage.objects[_KEY] = b"x" * (MAX_TEXT_READ_BYTES + 1)

    with pytest.raises(FileTooLargeError):
        await svc.read_text_content(organization_id=_ORG, file_id=_FILE)


async def test_read_of_a_foreign_or_missing_file_is_one_indistinguishable_error(monkeypatch):
    svc, _, _ = _service(monkeypatch, [_R(None)])

    with pytest.raises(OrgFileNotFoundError):
        await svc.read_text_content(organization_id=_ORG, file_id=_FILE)


async def test_a_missing_object_does_not_surface_as_a_transport_error(monkeypatch):
    """The engine's retry test substring-scans the message, so a raw storage error mentioning an
    https URL would be retried as if it were transient. Translate it at the boundary."""
    svc, _, _ = _service(monkeypatch, [_R(_row())])  # row exists, object does not

    with pytest.raises(OrgFileNotFoundError) as excinfo:
        await svc.read_text_content(organization_id=_ORG, file_id=_FILE)

    assert "http" not in str(excinfo.value).lower()


async def test_read_decodes_invalid_bytes_instead_of_raising(monkeypatch):
    """A text accessor's caller cannot act on a UnicodeDecodeError; it can act on U+FFFD."""
    svc, _, _ = _service(monkeypatch, [_R(_row(size=4))])
    svc.storage.objects[_KEY] = b"ok\xff\xfe"

    assert await svc.read_text_content(organization_id=_ORG, file_id=_FILE) == "ok��"


# ------------------------------------------------------------------ create

async def test_create_charges_exactly_the_bytes_it_wrote(monkeypatch):
    new_id = uuid.uuid4()
    svc, calls, _ = _service(monkeypatch, [_R(new_id), _R(_row(size=6, name="new.md"))])

    result = await svc.create_text_file(
        organization_id=_ORG, user_id=None, name="new.md", content="ş" * 3
    )

    assert calls["reserve"] == [6], "UTF-8 byte length of the content it encoded"
    assert result["original_name"] == "new.md"


async def test_create_mints_a_fresh_key_that_cannot_collide(monkeypatch):
    """The key must be derived from a NEW file id. Reusing a revision-style key for a create — or
    a deterministic key for a rewrite — is how a write deletes the bytes it just wrote."""
    svc, _, _ = _service(
        monkeypatch, [_R(uuid.uuid4()), _R(_row()), _R(uuid.uuid4()), _R(_row())]
    )

    for _ in range(2):
        await svc.create_text_file(
            organization_id=_ORG, user_id=None, name="new.md", content="hi"
        )

    first, second = svc.storage.uploaded[0][0], svc.storage.uploaded[1][0]
    assert first.startswith(f"{_ORG}/"), "the org prefix is the tenancy anchor"
    assert str(_FILE) not in first, "must not reuse an existing file's id"
    assert first != second, "two creates of the same name must not target the same object"


async def test_create_refuses_before_uploading_when_the_org_is_already_full(monkeypatch):
    """The advisory pre-check exists to avoid paying for a write that is going to be refused."""
    svc, calls, log = _service(monkeypatch, [], cap=100)
    monkeypatch.setattr(
        file_service_module, "advisory_used_bytes", lambda db, organization_id: _async(99)
    )

    with pytest.raises(FileQuotaExceededError):
        await svc.create_text_file(
            organization_id=_ORG, user_id=None, name="new.md", content="too much"
        )

    assert "upload" not in log, "a doomed write must not reach storage at all"
    assert calls["reserve"] == []


async def test_cancelled_create_upload_is_compensated(monkeypatch):
    svc, _, _ = _service(monkeypatch, [_R(None)])

    async def cancel_after_object_write(content, path, content_type=None):
        await _FakeStorage.upload(svc.storage, content, path, content_type)
        raise asyncio.CancelledError

    svc.storage.upload = cancel_after_object_write

    with pytest.raises(asyncio.CancelledError):
        await svc.create_text_file(
            organization_id=_ORG,
            user_id=None,
            name="cancelled.md",
            content="not committed",
        )

    assert svc.storage.deleted == [svc.storage.uploaded[0][0]]


async def test_a_failed_commit_does_not_leave_the_object_behind(monkeypatch):
    """A leaked blob is invisible to the reconciler, which sums rows rather than objects — it would
    accrue cost forever with nothing pointing at it."""
    svc, _, _ = _service(monkeypatch, [_R(uuid.uuid4())])

    async def _boom():
        raise RuntimeError("connection reset")

    svc.db.commit = _boom

    with pytest.raises(RuntimeError):
        await svc.create_text_file(
            organization_id=_ORG, user_id=None, name="new.md", content="hi"
        )

    assert svc.storage.deleted == [svc.storage.uploaded[0][0]]


async def test_create_rolls_back_and_deletes_the_object_on_a_quota_breach(monkeypatch):
    svc, _, log = _service(monkeypatch, [_R(uuid.uuid4())], reserve_ok=False)

    with pytest.raises(FileQuotaExceededError) as excinfo:
        await svc.create_text_file(
            organization_id=_ORG, user_id=None, name="new.md", content="hi"
        )

    assert svc.storage.deleted == [svc.storage.uploaded[0][0]], "we own the object, so we clean it"
    assert svc.db.rolled_back and not svc.db.committed
    assert excinfo.value.limit is not None and excinfo.value.current is not None
    assert excinfo.value.code == "storage_quota_exceeded"


async def test_create_allows_empty_content(monkeypatch):
    """Unlike a client upload, where zero bytes means the upload did not happen, a server-written
    empty file is just an empty file."""
    svc, calls, _ = _service(monkeypatch, [_R(uuid.uuid4()), _R(_row(size=0))])

    await svc.create_text_file(
        organization_id=_ORG, user_id=None, name="empty.md", content=""
    )

    assert calls["reserve"] == [0]


async def test_create_refuses_content_over_the_write_ceiling(monkeypatch):
    svc, _, log = _service(monkeypatch, [])

    with pytest.raises(FileTooLargeError):
        await svc.create_text_file(
            organization_id=_ORG,
            user_id=None,
            name="big.md",
            content="x" * (MAX_TEXT_CONTENT_BYTES + 1),
        )

    assert "upload" not in log, "nothing may be written before the ceiling is checked"


@pytest.mark.parametrize("bad", ["", "   ", ".", "..", "a/b.md", "a\\b.md"])
async def test_create_rejects_an_unusable_display_name(monkeypatch, bad):
    """The name can be LLM-authored on the workflow path, so it gets the same vetting a rename
    does rather than the upload path's length bound alone."""
    svc, _, log = _service(monkeypatch, [])

    with pytest.raises(FileValidationError):
        await svc.create_text_file(
            organization_id=_ORG, user_id=None, name=bad, content="hi"
        )

    assert "upload" not in log


# ------------------------------------------------------------------ append

async def test_append_concatenates_onto_the_existing_content(monkeypatch):
    svc, _, _ = _service(
        monkeypatch,
        [_R(_row(size=5)), _R(_row(size=5)), _R(_row(size=5)), _R(None), _R(_row(size=11))],
    )
    svc.storage.objects[_KEY] = b"line1"

    await svc.append_text_content(organization_id=_ORG, file_id=_FILE, content="\nline2")

    written = svc.storage.uploaded[0][1]
    assert written == b"line1\nline2", "append must preserve the original bytes verbatim"


async def test_append_retries_a_lost_version_race_without_losing_text(monkeypatch):
    svc = FileService.__new__(FileService)
    reads = iter([("base", 3), ("base+other", 4)])
    saved: list[tuple[str, int]] = []

    async def fake_read(**_kwargs):
        return next(reads)

    async def fake_save(*, content, expected_content_version, **_kwargs):
        saved.append((content, expected_content_version))
        if len(saved) == 1:
            raise FileContentConflictError("race")
        return {"content_version": expected_content_version + 1}

    monkeypatch.setattr(svc, "_read_text_content_and_version", fake_read)
    monkeypatch.setattr(svc, "save_text_content", fake_save)

    result = await svc.append_text_content(
        organization_id=_ORG, file_id=_FILE, content="+mine"
    )

    assert saved == [("base+mine", 3), ("base+other+mine", 4)]
    assert result["content_version"] == 5


async def test_append_rides_the_versioned_key_swap(monkeypatch):
    """It must not write back over the object it just read — that self-deletes the content."""
    svc, _, log = _service(
        monkeypatch,
        [_R(_row(size=5)), _R(_row(size=5)), _R(_row(size=5)), _R(None), _R(_row(size=6))],
    )
    svc.storage.objects[_KEY] = b"line1"

    await svc.append_text_content(organization_id=_ORG, file_id=_FILE, content="!")

    assert svc.storage.uploaded[0][0] != _KEY
    assert log.index("commit") < log.index("delete"), "old bytes must outlive the transaction"


async def test_append_refuses_a_file_that_is_not_utf8_text(monkeypatch):
    """THE destructive case. Append rewrites the whole object, so a lossy decode would persist the
    replacement characters and then delete the original — a PDF appended to would be gone, and the
    org billed for the ~3x mojibake that replaced it."""
    svc, calls, log = _service(monkeypatch, [_R(_row(size=4))])
    svc.storage.objects[_KEY] = b"%PDF\xff\xfe\x00"

    with pytest.raises(FileNotTextError) as excinfo:
        await svc.append_text_content(organization_id=_ORG, file_id=_FILE, content="!")

    assert "upload" not in log, "nothing may be written"
    assert svc.storage.deleted == [], "the original object must survive untouched"
    assert calls["reserve"] == [] and calls["release"] == [], "and nothing may be billed"
    assert excinfo.value.code == "file_not_text"


async def test_reading_the_same_bytes_is_still_lossy_and_safe(monkeypatch):
    """Strictness is scoped to the rewrite path — a read-only caller still gets its best-effort
    string rather than an error it cannot act on."""
    svc, _, _ = _service(monkeypatch, [_R(_row(size=4))])
    svc.storage.objects[_KEY] = b"%PDF\xff"

    assert await svc.read_text_content(organization_id=_ORG, file_id=_FILE) == "%PDF�"


async def test_append_refuses_a_file_too_big_to_hold_in_memory(monkeypatch):
    """Append is read-modify-write, so it inherits the read ceiling by construction."""
    svc, _, log = _service(monkeypatch, [_R(_row(size=MAX_TEXT_READ_BYTES + 1))])

    with pytest.raises(FileTooLargeError):
        await svc.append_text_content(organization_id=_ORG, file_id=_FILE, content="!")

    assert "upload" not in log, "a refused append must not touch storage"


# ------------------------------------------------------------------ shared accounting

def test_every_content_path_goes_through_one_accounting_transaction():
    """If these ever diverge, the paths can drift into different money behaviour."""
    import inspect

    swap = inspect.getsource(FileService._swap_file_object)
    assert "with_for_update" in swap
    assert "reserve_storage_bytes" in swap and "release_storage_bytes" in swap

    for name in ("overwrite_file", "save_text_content", "append_text_content"):
        source = inspect.getsource(getattr(FileService, name))
        assert "_swap_file_object" in source or "save_text_content" in source, name

    # create is the one write that does NOT swap an existing object, so it mirrors the OTHER
    # accounting transaction instead — the register path's claim-then-reserve.
    create = inspect.getsource(FileService.create_text_file)
    assert "reserve_storage_bytes" in create and "_compensating_delete" in create


def test_the_error_codes_are_a_stable_contract():
    """These strings are published on node_error and switched on by the frontend."""
    assert OrgFileNotFoundError.code == "file_not_found"
    assert FileQuotaExceededError.code == "storage_quota_exceeded"
    assert FileTooLargeError.code == "file_too_large"
    assert FileValidationError.code == "file_invalid"
    assert FileNotTextError.code == "file_not_text"
    assert FileContentConflictError.code == "file_content_conflict"


async def test_a_write_that_committed_is_never_reported_as_a_failure(monkeypatch):
    """Post-commit, a raise would be actively destructive: every caller's handler reads it as "the
    new object is an orphan" and deletes bytes the committed row now points at."""
    svc, _, _ = _service(
        monkeypatch,
        # #4 is the post-commit read-back; None simulates a concurrent soft-delete landing.
        [_R(_row(size=5)), _R(_row(size=5)), _R(None), _R(None)],
    )

    result = await svc.save_text_content(
        organization_id=_ORG, file_id=_FILE, content="hello!"
    )

    new_key = svc.storage.uploaded[0][0]
    assert new_key not in svc.storage.deleted, "the committed object must not be deleted"
    assert result["size"] == 6 and result["key"] == new_key
