"""Private object storage for stateless app hosts with operator-managed PostgreSQL."""
from __future__ import annotations

import mimetypes
import os
from pathlib import PurePosixPath

from sqlalchemy import text

from app.core.database import AsyncSessionLocal
from .storage_service import StorageBackend


class PostgresStorageBackend(StorageBackend):
    """Keep atomic file revisions and knowledge documents in the installation database."""

    def __init__(self, bucket: str):
        if bucket not in ("files", "knowledge"):
            raise ValueError("Unknown object collection")
        self.bucket = bucket
        self.maximum = min(52_428_800, int(os.getenv("MAX_FILE_SIZE_BYTES", "52428800")))

    def _params(self, path: str) -> dict:
        key = path.removeprefix("local://")
        parsed = PurePosixPath(key)
        if (not parsed.parts or parsed.is_absolute() or ".." in parsed.parts
                or parsed.as_posix() != key or len(key.encode()) > 2048):
            raise ValueError("Invalid storage path")
        return {"bucket": self.bucket, "key": key}

    async def _save(self, path: str, data: bytes, content_type, *, once: bool):
        if len(data) > self.maximum:
            raise ValueError("Object exceeds storage limit")
        query = """
            INSERT INTO modulex_objects (bucket, object_key, body, media_type)
            VALUES (:bucket, :key, :body, :media_type)
            ON CONFLICT (bucket, object_key)
        """
        query += (" DO NOTHING" if once else
                  " DO UPDATE SET body=excluded.body, media_type=excluded.media_type")
        async with AsyncSessionLocal.begin() as db:
            saved = await db.scalar(text(query + " RETURNING 1"), {
                **self._params(path), "body": data,
                "media_type": content_type or mimetypes.guess_type(path)[0],
            })
            if not saved:
                raise FileExistsError("File already uploaded")
        return self.persisted_path(path)

    async def upload(self, file_content: bytes, path: str, content_type=None) -> str:
        return await self._save(path, file_content, content_type, once=False)

    async def upload_once(self, chunks, path: str, size: int) -> None:
        if not 0 <= size <= self.maximum:
            raise ValueError("Object exceeds storage limit")
        data = bytearray()
        async for chunk in chunks:
            if len(data) + len(chunk) > size:
                raise ValueError("Upload exceeds the declared size")
            data.extend(chunk)
        if len(data) != size:
            raise ValueError("Incomplete file upload")
        await self._save(path, bytes(data), None, once=True)

    async def upload_stream(self, file_stream, path: str, content_type=None) -> str:
        data = bytearray()
        while chunk := file_stream.read(65_536):
            if len(data) + len(chunk) > self.maximum:
                raise ValueError("Object exceeds storage limit")
            data.extend(chunk)
        return await self.upload(bytes(data), path, content_type)

    async def chunks(self, path: str, limit: int = 1024 * 1024):
        # Revisions have unique keys. Release the connection between reads so that slow
        # downloads cannot hold database sessions open.
        args = dict(self._params(path), count=limit, position=1)
        while True:
            async with AsyncSessionLocal() as db:
                chunk = await db.scalar(text("""
                    SELECT substr(body, :position, :count) FROM modulex_objects
                    WHERE bucket=:bucket AND object_key=:key
                """), args)
            if chunk is None:
                raise FileNotFoundError("Object unavailable")
            if chunk:
                yield bytes(chunk)
            if len(chunk) < limit:
                break
            args["position"] += len(chunk)

    async def download(self, path: str) -> bytes:
        async with AsyncSessionLocal() as db:
            data = await db.scalar(text("""
                SELECT body FROM modulex_objects WHERE bucket=:bucket AND object_key=:key
            """), self._params(path))
            if data is None:
                raise FileNotFoundError("Object unavailable")
            return bytes(data)

    async def delete(self, path: str) -> bool:
        async with AsyncSessionLocal.begin() as db:
            return bool(await db.scalar(text("""
                DELETE FROM modulex_objects WHERE bucket=:bucket AND object_key=:key RETURNING 1
            """), self._params(path)))

    async def get_blob_properties(self, path: str) -> dict | None:
        async with AsyncSessionLocal() as db:
            row = (await db.execute(text("""
                SELECT octet_length(body), media_type FROM modulex_objects
                WHERE bucket=:bucket AND object_key=:key
            """), self._params(path))).first()
            return {"size": row[0], "content_type": row[1], "content_md5": None} if row else None

    async def exists(self, path: str) -> bool:
        return await self.get_blob_properties(path) is not None

    def persisted_path(self, key: str) -> str:
        # A logical path only. Downloads still go through the authenticated file API.
        return "local://" + self._params(key)["key"]

    async def get_url(self, path: str, expiry_hours: int = 1) -> str:
        return self.persisted_path(path)
