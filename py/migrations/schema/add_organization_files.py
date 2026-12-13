"""Add the Organization Files product schema (Phase 2 — Files + storage quota).

Adds what ``Base.metadata.create_all`` cannot express from the ORM models:
- ``organizations.storage_used_bytes`` — the Files-scoped storage counter (backfilled to 0; Files
  start empty). Enforced against the ``storage.storage_bytes`` plan entitlement.
- Two expression-based partial-unique indexes (coalesce over a nullable folder/parent):
    * ``organization_files``       — one live row per (org, folder, name) for context='files'
    * ``organization_file_folders`` — one live folder per (org, parent, name)

The ``organization_files`` / ``organization_file_folders`` TABLES (+ their plain and single-column
partial-unique indexes) are created by create_all from the models, which runs earlier in the startup
sequence. This module only adds the ALTER + the expression indexes.

Idempotent: ADD COLUMN / CREATE INDEX IF NOT EXISTS. Safe to re-run every boot.

Can be run:
- Automatically: via the startup migration sequence (app/api/system.py)
- Manually: python py/migrations/schema/add_organization_files.py
"""
import asyncio
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.core.database import AsyncSessionLocal
from sqlalchemy import text

logger = logging.getLogger(__name__)

ADD_COUNTER_SQL = (
    "ALTER TABLE organizations "
    "ADD COLUMN IF NOT EXISTS storage_used_bytes BIGINT NOT NULL DEFAULT 0"
)

# One live file per (org, folder, name) — coalesce so a NULL folder participates in uniqueness.
FILE_NAME_UNIQUE_SQL = (
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_org_files_folder_name_active "
    "ON organization_files (organization_id, coalesce(folder_id::text, ''), original_name) "
    "WHERE deleted_at IS NULL AND context = 'files'"
)

# One live folder per (org, parent, name).
FOLDER_NAME_UNIQUE_SQL = (
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_org_file_folders_parent_name_active "
    "ON organization_file_folders (organization_id, coalesce(parent_id::text, ''), name) "
    "WHERE deleted_at IS NULL"
)


# The Files timestamps MUST be TIMESTAMPTZ: the retention sweep compares deleted_at against a
# tz-aware cutoff, and a naive column would raise "can't compare offset-naive and offset-aware".
# create_all builds them correctly from the models; this repairs any table created by an earlier
# revision of this branch. Guarded on the CURRENT type so it never rewrites the table on re-runs.
_TIMESTAMPTZ_COLUMNS = {
    "organization_files": ("deleted_at", "uploaded_at", "updated_at"),
    "organization_file_folders": ("deleted_at", "created_at", "updated_at"),
}


async def _naive_timestamp_columns(db, table: str, columns) -> list:
    result = await db.execute(
        text(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = :t AND column_name = ANY(:cols) "
            "AND data_type = 'timestamp without time zone'"
        ),
        {"t": table, "cols": list(columns)},
    )
    return [row[0] for row in result.fetchall()]


async def _table_exists(db, name: str) -> bool:
    result = await db.execute(
        text("SELECT 1 FROM information_schema.tables WHERE table_name = :n"),
        {"n": name},
    )
    return result.scalar() is not None


async def run_migration() -> None:
    """Apply the migration. Importable for use from app startup."""
    async with AsyncSessionLocal() as db:
        await db.execute(text(ADD_COUNTER_SQL))
        if await _table_exists(db, "organization_files"):
            await db.execute(text(FILE_NAME_UNIQUE_SQL))
        if await _table_exists(db, "organization_file_folders"):
            await db.execute(text(FOLDER_NAME_UNIQUE_SQL))

        # Repair any naive timestamp columns left by an earlier revision of this branch.
        for table, columns in _TIMESTAMPTZ_COLUMNS.items():
            if not await _table_exists(db, table):
                continue
            for column in await _naive_timestamp_columns(db, table, columns):
                await db.execute(
                    text(
                        f"ALTER TABLE {table} ALTER COLUMN {column} "
                        f"TYPE timestamptz USING {column} AT TIME ZONE 'UTC'"
                    )
                )
                logger.info("Converted %s.%s to timestamptz", table, column)

        await db.commit()
    logger.info(
        "Migration complete: organization_files schema (storage_used_bytes + expression unique indexes)"
    )


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    await run_migration()


if __name__ == "__main__":
    asyncio.run(main())
