"""Serialize operations that count and mutate workspace resources."""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# The literal advisory-lock SQL. Exposed as a module constant so a unit test can
# assert the emitted statement contains ``pg_advisory_xact_lock(hashtext(`` without
# needing a live database.
ORG_ADVISORY_LOCK_SQL = "SELECT pg_advisory_xact_lock(hashtext(:org_id))"


@asynccontextmanager
async def org_advisory_lock(
    db: AsyncSession, organization_id: Any
) -> AsyncIterator[None]:
    """Hold a per-org advisory lock for the duration of ``db``'s transaction.

    Issues ``SELECT pg_advisory_xact_lock(hashtext(:org_id))`` on the passed
    session. The lock is **transaction-scoped**: Postgres releases it
    automatically on COMMIT or ROLLBACK, so there is no explicit unlock to
    forget. ``hashtext`` maps the UUID (as text) to the integer key the
    advisory-lock API expects (promoted to bigint for the single-arg form).

    Read the resource count and perform the mutation in the same transaction.
    """
    await db.execute(text(ORG_ADVISORY_LOCK_SQL), {"org_id": str(organization_id)})
    yield
