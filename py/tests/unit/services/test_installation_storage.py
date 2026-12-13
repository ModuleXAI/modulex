"""Verify both storage modes without reading a user's installation."""
from contextlib import asynccontextmanager
import time

from fastapi import HTTPException
import pytest

from app.core.limit_errors import LimitExceeded
from app.services.knowledge import storage_service as storage
from app.services.knowledge.postgres_storage import PostgresStorageBackend
from app.services.knowledge.upload_token import UploadTokenError, verify_upload_token
from app.services.storage import pending


@pytest.fixture(autouse=True)
def reset_backends(monkeypatch, tmp_path):
    monkeypatch.setenv("KB_FILES_PATH", str(tmp_path / "knowledge"))
    monkeypatch.setenv("ORG_FILES_PATH", str(tmp_path / "files"))
    monkeypatch.delenv("MODULEX_POSTGRES_FILES", raising=False)
    storage.reset_storage_backend()
    storage.reset_files_storage_backend()
    yield
    storage.reset_storage_backend()
    storage.reset_files_storage_backend()


async def stream(*values):
    for data in values:
        yield data


async def test_collections_are_isolated(tmp_path):
    files = storage.get_files_storage_backend()
    knowledge = storage.get_storage_backend()
    assert files is storage.get_files_storage_backend()
    assert knowledge is storage.get_storage_backend()
    key = "org/id/file.txt"
    await files.upload_once(stream(b"a", b"bc"), key, 3)
    assert not await knowledge.exists(key)
    await knowledge.upload_once(stream(b"xyz"), key, 3)
    assert await files.download("local://" + key) == b"abc"
    assert await knowledge.download(key) == b"xyz"
    assert await files.get_url(key) == "local://" + key
    assert await files.delete(key)
    assert not await files.exists(key)
    assert await knowledge.exists(key)


async def test_registration_does_not_replace_an_object():
    files = storage.get_files_storage_backend()
    await files.upload_once(stream(b"first"), "object", 5)
    with pytest.raises(FileExistsError):
        await files.upload_once(stream(b"other"), "object", 5)
    assert await files.download("object") == b"first"


@pytest.mark.parametrize("count", [2, 4])
async def test_incomplete_upload_leaves_no_object(count, tmp_path):
    files = storage.get_files_storage_backend()
    with pytest.raises(ValueError):
        await files.upload_once(stream(b"abc"), "object", count)
    assert not list((tmp_path / "files").iterdir())


async def test_interrupted_stream_cleanup_is_specific_to_one_key():
    files = storage.get_files_storage_backend()
    await files.upload(b"complete", "org/saved")
    first = files._partial_path("org/first")
    second = files._partial_path("org/second")
    first.write_bytes(b"unfinished")
    second.write_bytes(b"unrelated")
    await files.discard_partial("org/first")
    assert not first.exists() and second.exists()
    assert await files.download("org/saved") == b"complete"


def test_database_collections_are_isolated(monkeypatch):
    monkeypatch.setenv("MODULEX_POSTGRES_FILES", "1")
    files = storage.get_files_storage_backend()
    knowledge = storage.get_storage_backend()
    assert isinstance(files, PostgresStorageBackend)
    assert isinstance(knowledge, PostgresStorageBackend)
    assert files.bucket == "files" and knowledge.bucket == "knowledge"
    assert files.persisted_path("local://org/test") == "local://org/test"
    with pytest.raises(ValueError):
        PostgresStorageBackend("unknown")


@pytest.mark.parametrize("path", ["", "/", "../outside", "org/../../outside"])
def test_collection_boundaries(path):
    with pytest.raises(ValueError):
        storage.get_files_storage_backend()._get_full_path(path)
    with pytest.raises(ValueError):
        PostgresStorageBackend("files").persisted_path(path)


async def test_db_stream_is_bounded_before_write(monkeypatch):
    monkeypatch.setenv("MAX_FILE_SIZE_BYTES", "16")
    db = PostgresStorageBackend("files")
    with pytest.raises(ValueError):
        await db.upload_once(stream(b"short"), "object", 8)
    with pytest.raises(ValueError):
        await db.upload_once(stream(b"longer"), "object", 4)
    with pytest.raises(ValueError):
        await db.upload_once(stream(b"short"), "object", 17)


@pytest.mark.parametrize("token", ["", "é.invalid", "a.b.c", "x." + "a" * 16385],
                         ids=["empty", "unicode", "extra-field", "too-long"])
def test_invalid_token_rejected_before_decoding(token):
    with pytest.raises(UploadTokenError):
        verify_upload_token(token)


async def test_expired_upload_is_never_accepted():
    claim = dict(key="org/object", org_id="org", file_size=3, exp=int(time.time()) - 2)
    with pytest.raises(HTTPException) as denied:
        await pending.stage_upload("files", claim, stream(b"abc"))
    assert denied.value.status_code == 400
    with pytest.raises(HTTPException):
        async with pending.registering("files", claim):
            pytest.fail("Expired upload was registered")


async def test_bytes_in_progress_count_against_capacity(monkeypatch):
    class DB:
        @asynccontextmanager
        async def begin(self):
            yield self

        async def execute(self, *_):
            return None

        async def get(self, *_):
            return None

        async def scalar(self, *_):
            return 5

    async def limit(*args):
        return 10

    async def used(*args):
        return 4

    monkeypatch.setattr(pending, "AsyncSessionLocal", DB())
    monkeypatch.setattr(pending, "resolve_storage_cap_bytes", limit)
    monkeypatch.setattr(pending, "advisory_used_bytes", used)
    claim = dict(key="org/object", org_id="org", file_size=2, exp=int(time.time()) + 60)
    with pytest.raises(LimitExceeded):
        await pending.stage_upload("files", claim, stream(b"ab"))
    assert not await storage.get_files_storage_backend().exists("org/object")
