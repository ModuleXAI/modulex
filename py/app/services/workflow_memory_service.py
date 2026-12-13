"""Read and write the cross-run store behind the `memory` node.

Kept out of the engine because the isolation rule is the whole substance of this feature and
belongs somewhere it can be read in one screen: **the organization id always comes from the run,
never from node configuration.** A key is author-controlled text; if it could steer which tenant's
row is read, a workflow would be a cross-tenant read primitive. With no row-level security and a
superuser connection, this function IS the boundary.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from uuid import UUID

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.workflow_memory import MAX_ENTRIES_PER_ORGANIZATION, WorkflowMemory

logger = logging.getLogger(__name__)


class MemoryQuotaExceeded(Exception):
    """The organization has reached its entry ceiling.

    Raised rather than silently dropping the write: a dedup store that quietly stops recording
    would report every item as new, which is worse than failing loudly.
    """


def _scope_filter(organization_id: UUID, workflow_id: Optional[UUID], key: str):
    """The one predicate every operation uses.

    `workflow_id is None` means organization scope, so it is matched with `IS NULL` rather than
    `= NULL` — the latter is never true and would make every organization-scoped read miss.
    """
    scope_clause = (
        WorkflowMemory.workflow_id.is_(None)
        if workflow_id is None
        else WorkflowMemory.workflow_id == workflow_id
    )
    return and_(
        WorkflowMemory.organization_id == organization_id,
        scope_clause,
        WorkflowMemory.key == key,
    )


def _live_clause():
    """Unexpired rows. An expired entry is invisible immediately, without waiting for a sweeper —
    otherwise a TTL would mean "expires whenever cleanup next runs", which is not what an author
    who typed 60 seconds asked for."""
    return or_(
        WorkflowMemory.expires_at.is_(None),
        WorkflowMemory.expires_at > datetime.now(timezone.utc),
    )


async def memory_get(
    db: AsyncSession, *, organization_id: UUID, workflow_id: Optional[UUID], key: str
) -> Dict[str, Any]:
    row = (
        await db.execute(
            select(WorkflowMemory).where(and_(_scope_filter(organization_id, workflow_id, key), _live_clause()))
        )
    ).scalar_one_or_none()
    if row is None:
        return {"found": False, "value": None, "key": key}
    return {"found": True, "value": row.value, "key": key, "updated_at": row.updated_at.isoformat()}


async def memory_set(
    db: AsyncSession,
    *,
    organization_id: UUID,
    workflow_id: Optional[UUID],
    key: str,
    value: Any,
    ttl_seconds: Optional[int] = None,
) -> Dict[str, Any]:
    await _enforce_quota(db, organization_id, workflow_id, key)
    expires_at = (
        datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds) if ttl_seconds else None
    )

    # One statement, so a concurrent write to the same key cannot produce a duplicate row that the
    # unique constraint would then reject on whichever transaction commits second.
    statement = (
        pg_insert(WorkflowMemory.__table__)
        .values(
            organization_id=organization_id,
            workflow_id=workflow_id,
            scope="workflow" if workflow_id else "organization",
            key=key,
            value=value,
            expires_at=expires_at,
        )
        .on_conflict_do_update(
            constraint="uq_workflow_memory_entry",
            set_={"value": value, "expires_at": expires_at, "updated_at": func.now()},
        )
    )
    await db.execute(statement)
    await db.commit()
    return {"stored": True, "key": key}


async def memory_delete(
    db: AsyncSession, *, organization_id: UUID, workflow_id: Optional[UUID], key: str
) -> Dict[str, Any]:
    result = await db.execute(
        delete(WorkflowMemory).where(_scope_filter(organization_id, workflow_id, key))
    )
    await db.commit()
    return {"deleted": bool(result.rowcount), "key": key}


async def memory_claim(
    db: AsyncSession,
    *,
    organization_id: UUID,
    workflow_id: Optional[UUID],
    key: str,
    value: Any = None,
    ttl_seconds: Optional[int] = None,
) -> Dict[str, Any]:
    """Take this key if nobody has, in ONE statement.

    The reason the node type exists. "Have I already processed this?" is only a correct question if
    asking and claiming are the same operation — a `get` followed by a `set` is two round trips, and
    two runs that check simultaneously both see nothing and both proceed. That is not a rare race:
    a parallel foreach loop fanning out over a list of items is exactly the shape that produces it.

    Returns `claimed=True` for the run that took it and `claimed=False` for every other, which is
    the value an `if_else` branches on.
    """
    await _enforce_quota(db, organization_id, workflow_id, key)
    expires_at = (
        datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds) if ttl_seconds else None
    )

    # DO UPDATE rather than DO NOTHING, because DO NOTHING returns no row and the caller could not
    # then tell "somebody else holds it" from "the insert failed". Bumping hit_count on conflict
    # also makes a key that never collides visible — a dedup key built wrong looks identical to a
    # dedup key that is working until you can see it has never been hit.
    statement = (
        pg_insert(WorkflowMemory.__table__)
        .values(
            organization_id=organization_id,
            workflow_id=workflow_id,
            scope="workflow" if workflow_id else "organization",
            key=key,
            value=value,
            expires_at=expires_at,
        )
        .on_conflict_do_update(
            constraint="uq_workflow_memory_entry",
            set_={"hit_count": WorkflowMemory.__table__.c.hit_count + 1},
        )
        .returning(
            WorkflowMemory.__table__.c.hit_count,
            WorkflowMemory.__table__.c.value,
        )
    )
    row = (await db.execute(statement)).one()
    await db.commit()

    claimed = row.hit_count == 0
    logger.info("Memory claim %s: key=%s claimed=%s", organization_id, key, claimed)
    return {"claimed": claimed, "key": key, "value": row.value, "times_seen": row.hit_count}


async def _enforce_quota(
    db: AsyncSession, organization_id: UUID, workflow_id: Optional[UUID], key: str
) -> None:
    """Refuse a write that would take an organization past its ceiling.

    Only counted when the key is NEW: an update to an existing entry adds no rows, and charging it
    against the quota would make a workflow that overwrites one counter stop working once the
    organization happened to be full.
    """
    exists = (
        await db.execute(
            select(WorkflowMemory.id).where(_scope_filter(organization_id, workflow_id, key)).limit(1)
        )
    ).scalar_one_or_none()
    if exists is not None:
        return

    total = (
        await db.execute(
            select(func.count())
            .select_from(WorkflowMemory)
            .where(WorkflowMemory.organization_id == organization_id)
        )
    ).scalar_one()
    if total >= MAX_ENTRIES_PER_ORGANIZATION:
        raise MemoryQuotaExceeded(
            f"This organization already holds {total} memory entries "
            f"(limit {MAX_ENTRIES_PER_ORGANIZATION}). Delete unused keys or set a ttl_seconds."
        )
