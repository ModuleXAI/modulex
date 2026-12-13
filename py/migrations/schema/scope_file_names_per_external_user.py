"""Give each external end-user their own file-name space.

``uq_org_files_folder_name_active`` keys on
``(organization_id, COALESCE(folder_id::text,''), original_name)``. Project
files carry no folder, so every external end-user's files landed in the SAME
``''`` bucket as the organization's own root files, and as each other's.

Two consequences, and the first is a correctness bug rather than a leak:

* Two end-users who both save ``notes.md`` collide. The second is auto-suffixed
  to ``notes (1).md`` — their private namespaces interfere, which is precisely
  what the per-end-user scope exists to prevent.
* An admin creating a file whose name an end-user already used gets suffixed
  too, which quietly tells them that name is taken by someone they cannot see.

Adding ``project_external_user_id`` to the key splits the buckets. Organization
files have it NULL and keep today's behaviour exactly — ``COALESCE`` maps them
all to the same ``''`` they already share.

The new index is created BEFORE the old one is dropped: adding a column to a
uniqueness key can only ever split buckets, never merge them, so the build
cannot fail on existing data — but if it somehow did, the old index is still
standing.
"""

from __future__ import annotations

import logging

from sqlalchemy import text

from app.core.database import engine

logger = logging.getLogger(__name__)

# 991006 = project file scope columns. This claims the next free key.
MIGRATION_LOCK_KEY = 991007

_TABLE = "organization_files"
_OLD_INDEX = "uq_org_files_folder_name_active"
_NEW_INDEX = "uq_org_files_scope_name_active"


async def run_migration() -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text("SELECT pg_advisory_xact_lock(:key)"), {"key": MIGRATION_LOCK_KEY}
        )

        columns = set(
            (
                await conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_schema='public' AND table_name = :table"
                    ),
                    {"table": _TABLE},
                )
            ).scalars()
        )
        if not columns:
            logger.info("%s does not exist yet; nothing to rescope", _TABLE)
            return
        if "project_external_user_id" not in columns:
            # add_project_file_scope has not run. Ordering, not an error.
            logger.info("project scope columns are absent; skipping name rescope")
            return

        existing_predicate = (
            await conn.execute(
                text("SELECT indexdef FROM pg_indexes WHERE indexname = :name"),
                {"name": _OLD_INDEX},
            )
        ).scalar_one_or_none()

        await conn.execute(
            text(
                f"CREATE UNIQUE INDEX IF NOT EXISTS {_NEW_INDEX} ON {_TABLE} "
                "(organization_id, "
                " COALESCE(folder_id::text, ''), "
                " COALESCE(project_external_user_id::text, ''), "
                " original_name) "
                "WHERE deleted_at IS NULL AND context = 'files'"
            )
        )
        if existing_predicate is not None:
            await conn.execute(text(f"DROP INDEX IF EXISTS {_OLD_INDEX}"))
            logger.info("file-name uniqueness rescoped per external end-user")
        else:
            logger.info("file-name uniqueness already rescoped; nothing to drop")
