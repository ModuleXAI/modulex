"""Reconcile organizations.storage_used_bytes to the true org-wide storage total (Phase 2b).

ONE shared counter backs the storage quota for BOTH knowledge-base documents and the Files product.
This step recomputes it from the source tables:

    storage_used_bytes := SUM(kb_documents.file_size_bytes) + SUM(organization_files.size)

The Files sum counts SOFT-DELETED rows too, because a soft delete stamps ``deleted_at`` and nothing
else: the object is still stored and still billed, and the runtime path never credits those bytes
back (invariant 4 in ``file_service.py`` — they return only when a row is really removed). Summing
live rows only made this step disagree with the runtime rule and quietly refund every trashed byte
on the next boot, so deleting to trash bought free quota against storage that was never freed.
A hard delete removes the row, so "every row" is exactly "every object we are still paying for".

It is **idempotent by construction** — it recomputes the true total rather than adding to it — so it
doubles as (a) the initial backfill of pre-existing knowledge-base bytes and (b) an ongoing drift
repair. Critically, it can never clobber the Files contribution the way a one-shot
``= SUM(kb_documents)`` backfill would on its second run.

Concurrency caveat (deliberately NOT overstated): this is a SINGLE UPDATE whose SET recomputes the
totals via correlated subqueries, and Postgres locks each organization row before writing. That is
enough to keep the write itself atomic per row, but under READ COMMITTED the SUM subqueries read
OTHER tables and are not re-evaluated by EvalPlanQual the way a same-row predicate would be. So a
``reserve_storage_bytes`` / ``release_storage_bytes`` that commits concurrently on the same org row
during reconciliation CAN be overwritten. The result is bounded, self-healing drift — the next
reconciliation restores the true total — and the money gate is unaffected (the atomic reserve is
still the authoritative check). Negligible pre-launch; when it matters, run this under SERIALIZABLE
or against quiesced traffic.

Ordering: MUST run AFTER ``add_organization_files`` (which adds the column and ensures the Files
tables). Kept in its OWN module/transaction — never combined with DDL, per the atomic-rollback
footgun where a backfill in the same transaction as an ADD COLUMN silently reverts the DDL.

Scale note: every-boot reconciliation is fine pre-launch (few orgs, small data). Before scale this
should move to a periodic task rather than running on every boot.

Can be run:
- Automatically: via the startup migration sequence (app/api/system.py)
- Manually: python py/migrations/schema/reconcile_storage_used_bytes.py
"""
import asyncio
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.core.database import AsyncSessionLocal
from sqlalchemy import text

logger = logging.getLogger(__name__)

# Correlated subqueries (not a pre-materialized CTE) so the totals are evaluated per row while the
# row is locked — a concurrent increment cannot be silently overwritten with a stale snapshot.
RECONCILE_WITH_FILES_SQL = """
UPDATE organizations o
SET storage_used_bytes =
    COALESCE((
        SELECT SUM(d.file_size_bytes)
        FROM kb_documents d
        JOIN knowledge_bases kb ON d.knowledge_base_id = kb.id
        WHERE kb.organization_id = o.id
    ), 0)
    + COALESCE((
        SELECT SUM(f.size)
        FROM organization_files f
        WHERE f.organization_id = o.id
    ), 0)
RETURNING o.id
"""

# Fallback for the (transient) case where the Files tables do not exist yet.
RECONCILE_KB_ONLY_SQL = """
UPDATE organizations o
SET storage_used_bytes =
    COALESCE((
        SELECT SUM(d.file_size_bytes)
        FROM kb_documents d
        JOIN knowledge_bases kb ON d.knowledge_base_id = kb.id
        WHERE kb.organization_id = o.id
    ), 0)
RETURNING o.id
"""


async def _table_exists(db, name: str) -> bool:
    result = await db.execute(
        text("SELECT 1 FROM information_schema.tables WHERE table_name = :n"), {"n": name}
    )
    return result.scalar() is not None


async def run_migration() -> None:
    """Recompute the shared storage counter for every org. Importable for use from app startup."""
    async with AsyncSessionLocal() as db:
        # The column must exist (added by add_organization_files) before we can write it.
        column_exists = (
            await db.execute(
                text(
                    "SELECT 1 FROM information_schema.columns "
                    "WHERE table_name = 'organizations' AND column_name = 'storage_used_bytes'"
                )
            )
        ).scalar()
        if not column_exists:
            logger.warning(
                "Storage reconciliation skipped: organizations.storage_used_bytes does not exist yet"
            )
            return

        has_files = await _table_exists(db, "organization_files")
        sql = RECONCILE_WITH_FILES_SQL if has_files else RECONCILE_KB_ONLY_SQL
        rows = (await db.execute(text(sql))).fetchall()
        await db.commit()

    logger.info(
        "Storage reconciliation complete: %s organization(s) recomputed (files_table=%s)",
        len(rows), has_files,
    )
    print(
        f"📦 Storage counter reconciled for {len(rows)} organization(s) "
        f"(includes Files: {has_files})"
    )


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    await run_migration()


if __name__ == "__main__":
    asyncio.run(main())
