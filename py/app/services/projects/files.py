"""File tools scoped to ONE external end-user of ONE project.

The organization owns the storage, but the caller is one of the customer's own
end-users — a person with no ModuleX account, known only by a verified JWT. So
these tools are not the organization's file tools with a filter bolted on; they
are a different surface with a different subject, and they are written that way:

* **No folder parameter, and no folder concept.** The namespace IS the scope.
  There is nothing for a caller to name, so there is nothing to escape through.
* **Every tool re-derives the scope from the trusted context**, never from an
  argument. A file id is the only thing the model supplies, and it is checked
  against the scope before anything is read or written.
* **Named from the end-user's point of view** (``read_my_file``, not
  ``read_org_file``), because the model is answering that person and should not
  learn to talk about "the organization's files" to someone outside it.

Deny-by-default like every other capability here: nothing is built unless the
endpoint's admin turned files on.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any, Optional

from sqlalchemy import func, select

from app.models.organization_file import OrganizationFile

logger = logging.getLogger(__name__)

# What one call may return. Enough to be useful, small enough that a caller with
# a large namespace cannot flood the model's context in one turn.
MAX_LIST_LIMIT = 100


def _size_label(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.1f} MB"


async def _used_bytes(db, *, project_id: uuid.UUID, external_user_id: Optional[uuid.UUID]) -> int:
    """LIVE bytes in scope. Deleting a file frees the space, which is what a
    quota means to the person hitting it."""
    query = select(func.coalesce(func.sum(OrganizationFile.size), 0)).where(
        OrganizationFile.project_id == project_id,
        OrganizationFile.deleted_at.is_(None),
    )
    if external_user_id is not None:
        query = query.where(OrganizationFile.project_external_user_id == external_user_id)
    return int((await db.execute(query)).scalar_one() or 0)


def create_file_tools(
    *,
    organization_id: str,
    project_id: uuid.UUID,
    external_user_id: uuid.UUID,
    project_limit: Optional[int],
    per_user_limit: int,
    db_session_maker: Any,
) -> list:
    """Build the four scoped tools for one caller.

    Limits arrive already parsed, from the resolved host. Re-reading the raw
    settings blob here would be a second place that decides what a limit means.
    """

    async def _owned_file(db, file_id: str):
        """The caller's file, or None. Scope is checked in the WHERE clause.

        Deliberately indistinguishable from "no such file": telling a caller that
        a file exists but belongs to someone else is itself a disclosure, and on
        this surface the other someone is a stranger to them.
        """
        try:
            parsed = uuid.UUID(str(file_id))
        except (ValueError, AttributeError, TypeError):
            return None
        return (
            await db.execute(
                select(OrganizationFile).where(
                    OrganizationFile.id == parsed,
                    OrganizationFile.project_id == project_id,
                    OrganizationFile.project_external_user_id == external_user_id,
                    OrganizationFile.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()

    async def list_my_files(limit: int = 50) -> dict:
        """List the files belonging to the person you are talking to.

        Returns id, name and size for each. Use the id with read_my_file or
        append_my_file — never guess one.
        """
        capped = max(1, min(int(limit or 50), MAX_LIST_LIMIT))
        async with db_session_maker() as db:
            rows = (
                await db.execute(
                    select(
                        OrganizationFile.id,
                        OrganizationFile.original_name,
                        OrganizationFile.size,
                        OrganizationFile.updated_at,
                    )
                    .where(
                        OrganizationFile.project_id == project_id,
                        OrganizationFile.project_external_user_id == external_user_id,
                        OrganizationFile.deleted_at.is_(None),
                    )
                    .order_by(OrganizationFile.updated_at.desc())
                    .limit(capped)
                )
            ).all()
        return {
            "status": "ok",
            "files": [
                {
                    "file_id": str(row[0]),
                    "name": row[1],
                    "size_bytes": int(row[2] or 0),
                    "updated_at": row[3].isoformat() if row[3] else None,
                }
                for row in rows
            ],
            "count": len(rows),
        }

    async def read_my_file(file_id: str) -> dict:
        """Read the text content of one of this person's files.

        Get the id from list_my_files first.
        """
        from app.services.storage.file_service import FileService

        async with db_session_maker() as db:
            row = await _owned_file(db, file_id)
            if row is None:
                return {"status": "error", "error": "No such file."}
            try:
                content = await FileService(db).read_text_content(
                    organization_id=organization_id, file_id=row.id
                )
            except Exception as exc:  # noqa: BLE001 - surfaced to the model, not raised
                logger.info("Project file read failed: %s", type(exc).__name__)
                return {"status": "error", "error": str(exc)[:300]}
        return {"status": "ok", "file_id": str(row.id), "name": row.original_name,
                "content": content}

    async def write_my_file(file_name: str, content: str) -> dict:
        """Save a NEW file for the person you are talking to.

        Only they can read it afterwards. There are no folders on this surface.
        """
        from app.services.storage.file_service import FileService

        size = len(content.encode("utf-8"))
        async with db_session_maker() as db:
            # Checked BEFORE the bytes are written, so a doomed write costs no
            # storage traffic. The organization-wide cap is enforced separately
            # and authoritatively inside FileService; these two are the project's
            # own ceilings, which it knows nothing about.
            if per_user_limit is not None:
                used = await _used_bytes(
                    db, project_id=project_id, external_user_id=external_user_id
                )
                if used + size > per_user_limit:
                    return {
                        "status": "error",
                        "error": (
                            f"That would take you over your {_size_label(per_user_limit)} "
                            f"storage limit ({_size_label(used)} used). Delete a file first."
                        ),
                    }
            if project_limit is not None:
                total = await _used_bytes(db, project_id=project_id, external_user_id=None)
                if total + size > project_limit:
                    return {
                        "status": "error",
                        "error": (
                            "This service is out of storage space. Please tell the "
                            "site's owner."
                        ),
                    }

            try:
                row = await FileService(db).create_text_file(
                    organization_id=organization_id,
                    # No ModuleX user authored this. The column is FK-constrained
                    # to `users`, and an external end-user is not one.
                    user_id=None,
                    name=file_name,
                    content=content,
                    project_id=project_id,
                    project_external_user_id=external_user_id,
                )
            except Exception as exc:  # noqa: BLE001
                logger.info("Project file write failed: %s", type(exc).__name__)
                return {"status": "error", "error": str(exc)[:300]}

        return {
            "status": "ok",
            "file_id": row["id"],
            "name": row["original_name"],
            "size_bytes": row["size"],
        }

    async def append_my_file(file_id: str, content: str) -> dict:
        """Add text to the end of one of this person's existing files."""
        from app.services.storage.file_service import FileService

        size = len(content.encode("utf-8"))
        async with db_session_maker() as db:
            row = await _owned_file(db, file_id)
            if row is None:
                return {"status": "error", "error": "No such file."}
            if per_user_limit is not None:
                used = await _used_bytes(
                    db, project_id=project_id, external_user_id=external_user_id
                )
                if used + size > per_user_limit:
                    return {
                        "status": "error",
                        "error": (
                            f"That would take you over your {_size_label(per_user_limit)} "
                            f"storage limit. Delete a file first."
                        ),
                    }
            try:
                result = await FileService(db).append_text_content(
                    organization_id=organization_id, file_id=row.id, content=content
                )
            except Exception as exc:  # noqa: BLE001
                logger.info("Project file append failed: %s", type(exc).__name__)
                return {"status": "error", "error": str(exc)[:300]}

        return {"status": "ok", "file_id": str(row.id), "size_bytes": result.get("size")}

    return [list_my_files, read_my_file, write_my_file, append_my_file]
