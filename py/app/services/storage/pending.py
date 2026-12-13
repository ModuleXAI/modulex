"""Reserve space for uploads and reclaim unregistered bytes after their tokens expire."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timezone
import logging
import time
from weakref import WeakValueDictionary

from fastapi import HTTPException
from sqlalchemy import delete, func, select

from app.core.concurrency import org_advisory_lock
from app.core.database import AsyncSessionLocal
from app.core.limit_errors import quota_denied
from app.models.organization_file import OrganizationFile, PendingUpload
from app.models.knowledge_base import KBDocument
from app.services.knowledge.storage_service import get_files_storage_backend, get_storage_backend
from app.services.workspace_policy import workspace_policy
from .accounting import advisory_used_bytes
from .quota import resolve_storage_cap_bytes

logger = logging.getLogger(__name__)
# Each installation has a single API process. Keep an operation on one key atomic across
# the object store and service commits without locking unrelated uploads during a request.
_locks: WeakValueDictionary[tuple[str, str], asyncio.Lock] = WeakValueDictionary()


def _lock(bucket, key):
    return _locks.setdefault((bucket, key), asyncio.Lock())


def _storage(bucket):
    if bucket == "knowledge":
        return get_storage_backend()
    if bucket == "files":
        return get_files_storage_backend()
    raise ValueError("Unknown upload bucket")


def _where(bucket, key):
    return PendingUpload.bucket == bucket, PendingUpload.object_key == key


async def _release(bucket, key):
    async with AsyncSessionLocal.begin() as db:
        await db.execute(delete(PendingUpload).where(*_where(bucket, key)))


async def stage_upload(bucket: str, claim: dict, chunks):
    """Persist an expiry record before accepting bytes, including across a power loss."""
    key, org, size = claim["key"], claim["org_id"], claim["file_size"]
    maximum = min(50 * 1024 * 1024, workspace_policy()["storage"]["max_file_size_bytes"])
    if not 0 < size <= maximum:
        raise HTTPException(413, "File exceeds the installation limit")
    async with _lock(bucket, key):
        if time.time() >= claim["exp"]:
            raise HTTPException(400, "Upload authorization expired")
        async with AsyncSessionLocal.begin() as db:
            async with org_advisory_lock(db, org):
                if await db.get(PendingUpload, (bucket, key)) is not None:
                    raise FileExistsError("Upload already received")
                cap = await resolve_storage_cap_bytes(db, org)
                if cap is not None:
                    used = await advisory_used_bytes(db, org)
                    staged = await db.scalar(select(func.sum(PendingUpload.size)).where(
                        PendingUpload.organization_id == org,
                    ))
                    if used + (staged or 0) + size > cap:
                        raise quota_denied(key="storage_bytes", current=used, limit=cap)
                db.add(PendingUpload(bucket=bucket, object_key=key, organization_id=org, size=size,
                                     expires_at=datetime.fromtimestamp(claim["exp"], tz=timezone.utc)))
        try:
            await _storage(bucket).upload_once(chunks, key, size)
        except (FileExistsError, ValueError):
            # No new object was committed. A corrected request may retry.
            await _release(bucket, key)
            raise


@asynccontextmanager
async def registering(bucket: str, claim: dict):
    """Serialize registration, overwrite and cleanup for this server-generated object."""
    key = claim["key"]
    async with _lock(bucket, key):
        if time.time() >= claim["exp"]:
            raise HTTPException(400, "Upload authorization expired")
        yield
        # Service methods have committed the durable metadata by this point. An interrupted
        # release is safe because cleanup also checks the metadata, including archived rows.
        await _release(bucket, key)


async def reclaim_expired():
    async with AsyncSessionLocal() as db:
        candidates = (await db.execute(
            select(PendingUpload.bucket, PendingUpload.object_key)
            .where(PendingUpload.expires_at <= func.now()).order_by(PendingUpload.expires_at).limit(100)
        )).all()
    for bucket, key in candidates:
        try:
            async with _lock(bucket, key):
                async with AsyncSessionLocal() as db:
                    expired = await db.scalar(select(PendingUpload.object_key).where(
                        *_where(bucket, key), PendingUpload.expires_at <= func.now(),
                    ))
                    if not expired:
                        continue
                    references = (select(OrganizationFile.id).where(OrganizationFile.key == key)
                                  if bucket == "files" else
                                  select(KBDocument.id).where(KBDocument.storage_path.in_((key, "local://" + key))))
                    referenced = await db.scalar(references.limit(1))
                storage = _storage(bucket)
                await storage.discard_partial(key)
                if not referenced:
                    await storage.delete(key)
                await _release(bucket, key)
        except Exception:
            logger.warning("An expired upload could not be released")


@asynccontextmanager
async def upload_cleanup():
    async def run():
        while True:
            try:
                await reclaim_expired()
            except Exception:
                logger.warning("Upload cleanup will retry")
            await asyncio.sleep(300)

    task = asyncio.create_task(run())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
