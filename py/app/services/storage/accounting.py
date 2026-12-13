"""Shared org storage accounting (Phase 2b).

ONE org-wide counter — ``organizations.storage_used_bytes`` — is the single source of truth for
storage consumed by BOTH the knowledge-base documents and the Files product. Every write path
reserves against it; every delete path releases from it; a boot-time reconciliation recomputes it
from the source tables so drift self-heals.

Design notes:
- ``reserve_storage_bytes`` does the cap CHECK and the INCREMENT in ONE statement, so two concurrent
  uploads cannot both slip past the limit. It runs inside the CALLER's transaction — the caller
  commits (or rolls back and compensates by deleting the just-uploaded object).
- ``release_storage_bytes`` clamps at 0 but ALERTS on underflow rather than silently swallowing it
  (a negative delta means real drift). A delete is never failed over drift.
"""
import logging
from typing import Optional

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

# Check + increment in one statement (unlimited cap => unconditional increment).
_RESERVE_CAPPED_SQL = (
    "UPDATE organizations SET storage_used_bytes = storage_used_bytes + :delta "
    "WHERE id = CAST(:org AS uuid) AND storage_used_bytes + :delta <= :cap "
    "RETURNING storage_used_bytes"
)
_RESERVE_UNLIMITED_SQL = (
    "UPDATE organizations SET storage_used_bytes = storage_used_bytes + :delta "
    "WHERE id = CAST(:org AS uuid) "
    "RETURNING storage_used_bytes"
)

# Clamp at 0, but return the PRE value so the caller can detect (and alert on) underflow.
_RELEASE_SQL = (
    "WITH prev AS ("
    "  SELECT storage_used_bytes AS before_value FROM organizations "
    "  WHERE id = CAST(:org AS uuid) FOR UPDATE"
    ") "
    "UPDATE organizations o "
    "SET storage_used_bytes = GREATEST(0, o.storage_used_bytes - :delta) "
    "FROM prev "
    "WHERE o.id = CAST(:org AS uuid) "
    "RETURNING prev.before_value AS before_value, o.storage_used_bytes AS after_value"
)

_READ_SQL = "SELECT storage_used_bytes FROM organizations WHERE id = CAST(:org AS uuid)"


async def reserve_storage_bytes(
    db: AsyncSession,
    organization_id: str,
    delta: int,
    cap: Optional[int],
) -> bool:
    """Atomically reserve ``delta`` bytes against the org's shared storage counter.

    Args:
        cap: effective cap in bytes; ``None`` => unlimited (unconditional increment).

    Returns:
        True when the bytes fit (counter incremented), False when the cap would be exceeded
        (counter untouched — the caller should deny and compensate).

    Runs inside the caller's transaction; the caller owns commit/rollback.
    """
    delta = int(delta)
    if delta <= 0:
        return True

    params = {"org": str(organization_id), "delta": delta}
    if cap is None:
        sql = _RESERVE_UNLIMITED_SQL
    else:
        params["cap"] = int(cap)
        sql = _RESERVE_CAPPED_SQL

    row = (await db.execute(text(sql), params)).first()
    return row is not None


async def release_storage_bytes(
    db: AsyncSession,
    organization_id: str,
    delta: int,
) -> None:
    """Release ``delta`` bytes back to the org's counter (on delete / compensating rollback).

    Clamps at 0 so the counter stays valid, but logs a loud drift ALERT when the release would
    have driven it negative. Deliberately never raises: a delete must not fail because the counter
    drifted (the boot reconciliation repairs the true value).
    """
    delta = int(delta)
    if delta <= 0:
        return

    row = (
        await db.execute(
            text(_RELEASE_SQL), {"org": str(organization_id), "delta": delta}
        )
    ).first()
    if row is None:
        logger.warning(
            "[STORAGE] release skipped: organization %s not found (delta=%s)",
            organization_id, delta,
        )
        return

    before_value = int(row.before_value or 0)
    if before_value < delta:
        # Drift: we were asked to release more than the counter held. Clamped to 0, but surface it.
        logger.error(
            "[STORAGE][DRIFT] underflow releasing %s bytes for organization %s "
            "(counter was %s, clamped to 0) — reconciliation will repair the true total",
            delta, organization_id, before_value,
        )


async def advisory_used_bytes(db: AsyncSession, organization_id: str) -> int:
    """Read the org's current counter (single-column read) for a reject-before-upload pre-check."""
    value = (
        await db.execute(text(_READ_SQL), {"org": str(organization_id)})
    ).scalar()
    return int(value or 0)
