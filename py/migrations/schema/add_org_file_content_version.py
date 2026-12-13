"""Add a durable compare-and-swap token for organization file text mutations."""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy import text

from app.core.database import AsyncSessionLocal

logger = logging.getLogger(__name__)


MIGRATION_SQL = (
    """
    ALTER TABLE IF EXISTS organization_files
        ADD COLUMN IF NOT EXISTS content_version BIGINT NOT NULL DEFAULT 1
    """,
    """
    DO $$
    BEGIN
        IF to_regclass('public.organization_files') IS NOT NULL
           AND NOT EXISTS (
               SELECT 1 FROM pg_constraint
               WHERE conname = 'chk_org_file_content_version'
           ) THEN
            ALTER TABLE organization_files
                ADD CONSTRAINT chk_org_file_content_version
                CHECK (content_version >= 1) NOT VALID;
        END IF;
    END
    $$
    """,
    """
    DO $$
    BEGIN
        IF to_regclass('public.organization_files') IS NOT NULL THEN
            ALTER TABLE organization_files
                VALIDATE CONSTRAINT chk_org_file_content_version;
        END IF;
    END
    $$
    """,
)


async def run_migration() -> None:
    async with AsyncSessionLocal() as db:
        for statement in MIGRATION_SQL:
            await db.execute(text(statement))
        await db.commit()
    logger.info("Migration complete: organization file content versions")


if __name__ == "__main__":
    asyncio.run(run_migration())
