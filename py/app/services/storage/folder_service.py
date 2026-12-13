"""Organization file-folder tree (Phase 2c).

A self-referential folder tree over ``organization_file_folders``. Design decisions worth knowing:

* **Paths are materialized on READ**, walked from the ``parent_id`` chain — there is deliberately no
  stored ``path`` column, so a rename or re-parent can never leave a denormalized path to drift.
* **Mutations hold a per-org advisory lock** (``file_folders:{org}``) for the duration of the
  transaction, so a concurrent create/move cannot interleave between the cycle/uniqueness check and
  the write. Following the primitive's contract, the lock is entered, the work is done, the context
  is exited, and only THEN is the transaction committed — the commit is what releases the lock. The
  lock is never held across a commit.
* **Re-parenting is cycle-checked**: a folder may not move into itself or into any of its
  descendants, which would orphan a whole subtree into an unreachable ring.
* **Archiving cascades** to descendant folders and their files. It only ever STAMPS ``deleted_at``,
  which removes rows from the partial-unique active-name indexes rather than colliding with them,
  and it never touches the storage counter (bytes return only via the retention sweep).
"""
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.concurrency import org_advisory_lock
from app.models.organization_file import OrganizationFile, OrganizationFileFolder
from app.services.storage.file_service import (
    FileValidationError,
    OrgFileNotFoundError,
    _is_unique_violation,
)

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _lock_key(organization_id: str) -> str:
    """Namespaced advisory-lock key so folder mutations don't contend with other per-org locks."""
    return f"file_folders:{organization_id}"


class FolderConflictError(FileValidationError):
    """Raised when a folder name collides with a live sibling, or a move would create a cycle."""


class FolderService:
    def __init__(self, db: AsyncSession):
        self.db = db

    # ------------------------------------------------------------------ reads

    async def _load_folders(
        self, organization_id: str, include_deleted: bool = False
    ) -> List[OrganizationFileFolder]:
        stmt = select(OrganizationFileFolder).where(
            OrganizationFileFolder.organization_id == uuid.UUID(str(organization_id))
        )
        if not include_deleted:
            stmt = stmt.where(OrganizationFileFolder.deleted_at.is_(None))
        return list((await self.db.execute(stmt)).scalars().all())

    async def _get(
        self, organization_id: str, folder_id: uuid.UUID, include_deleted: bool = True
    ) -> Optional[OrganizationFileFolder]:
        """Org-pinned fetch — the tenancy guard for every folder operation."""
        stmt = select(OrganizationFileFolder).where(
            OrganizationFileFolder.id == folder_id,
            OrganizationFileFolder.organization_id == uuid.UUID(str(organization_id)),
        )
        if not include_deleted:
            stmt = stmt.where(OrganizationFileFolder.deleted_at.is_(None))
        return (await self.db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    def _materialize_path(
        folder: OrganizationFileFolder, by_id: Dict[uuid.UUID, OrganizationFileFolder]
    ) -> str:
        """Build "a/b/c" by walking parents. Guarded against a corrupted parent ring."""
        parts: List[str] = []
        seen: Set[uuid.UUID] = set()
        current: Optional[OrganizationFileFolder] = folder
        while current is not None and current.id not in seen:
            seen.add(current.id)
            parts.append(current.name)
            current = by_id.get(current.parent_id) if current.parent_id else None
        return "/".join(reversed(parts))

    def _to_dict(
        self, row: OrganizationFileFolder, by_id: Dict[uuid.UUID, OrganizationFileFolder]
    ) -> Dict[str, Any]:
        return {
            "id": str(row.id),
            "organization_id": str(row.organization_id),
            "name": row.name,
            "parent_id": str(row.parent_id) if row.parent_id else None,
            "path": self._materialize_path(row, by_id),
            "sort_order": row.sort_order,
            "deleted_at": row.deleted_at.isoformat() if row.deleted_at else None,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    async def list_folders(self, organization_id: str, scope: str = "active") -> List[Dict[str, Any]]:
        """List folders with paths materialized from the parent chain."""
        include_deleted = scope in ("all", "archived")
        rows = await self._load_folders(organization_id, include_deleted=include_deleted)
        if scope == "archived":
            rows = [r for r in rows if r.deleted_at is not None]
        # Path resolution always walks the FULL set so an archived parent still yields a path.
        every = await self._load_folders(organization_id, include_deleted=True)
        by_id = {r.id: r for r in every}
        return [self._to_dict(r, by_id) for r in rows]

    async def _descendant_ids(
        self, organization_id: str, folder_id: uuid.UUID, include_deleted: bool = False
    ) -> Set[uuid.UUID]:
        """All folder ids beneath ``folder_id`` (exclusive). Used for cycle checks and cascades."""
        rows = await self._load_folders(organization_id, include_deleted=include_deleted)
        children: Dict[Optional[uuid.UUID], List[uuid.UUID]] = {}
        for row in rows:
            children.setdefault(row.parent_id, []).append(row.id)

        found: Set[uuid.UUID] = set()
        queue = list(children.get(folder_id, []))
        while queue:
            current = queue.pop()
            if current in found:  # defensive: never loop on a corrupted ring
                continue
            found.add(current)
            queue.extend(children.get(current, []))
        return found

    # ------------------------------------------------------------------ mutations

    async def create_folder(
        self,
        organization_id: str,
        user_id: Optional[str],
        name: str,
        parent_id: Optional[uuid.UUID] = None,
    ) -> Dict[str, Any]:
        name = (name or "").strip()
        self._validate_name(name)

        async with org_advisory_lock(self.db, _lock_key(organization_id)):
            if parent_id is not None:
                parent = await self._get(organization_id, parent_id, include_deleted=False)
                if parent is None:
                    raise OrgFileNotFoundError(f"Parent folder not found: {parent_id}")

            folder = OrganizationFileFolder(
                id=uuid.uuid4(),
                organization_id=uuid.UUID(str(organization_id)),
                user_id=uuid.UUID(str(user_id)) if user_id else None,
                name=name,
                parent_id=parent_id,
            )
            self.db.add(folder)
            try:
                await self.db.flush()  # surface the sibling-name unique violation inside the lock
            except IntegrityError as e:
                await self.db.rollback()
                if _is_unique_violation(e):
                    raise FolderConflictError(
                        f"A folder named '{name}' already exists here"
                    ) from None
                raise
        # Commit OUTSIDE the lock context — the commit is what releases the advisory lock.
        await self.db.commit()

        every = await self._load_folders(organization_id, include_deleted=True)
        by_id = {r.id: r for r in every}
        created = await self._get(organization_id, folder.id)
        return self._to_dict(created, by_id)

    async def update_folder(
        self,
        organization_id: str,
        folder_id: uuid.UUID,
        name: Optional[str] = None,
        parent_id: Optional[uuid.UUID] = None,
        sort_order: Optional[int] = None,
        reparent: bool = False,
    ) -> Dict[str, Any]:
        """Rename / re-parent / re-sort. Re-parenting is cycle-checked.

        ``reparent`` distinguishes "move to root" (parent_id=None, reparent=True) from "leave the
        parent alone" (parent_id=None, reparent=False).
        """
        if name is not None:
            name = name.strip()
            self._validate_name(name)

        async with org_advisory_lock(self.db, _lock_key(organization_id)):
            folder = await self._get(organization_id, folder_id, include_deleted=False)
            if folder is None:
                raise OrgFileNotFoundError(f"Folder not found: {folder_id}")

            values: Dict[str, Any] = {"updated_at": _utcnow()}
            if name is not None:
                values["name"] = name
            if sort_order is not None:
                values["sort_order"] = sort_order

            if reparent:
                if parent_id is not None:
                    # CYCLE PREVENTION: a folder may not move into itself or its own subtree.
                    if parent_id == folder_id:
                        raise FolderConflictError("A folder cannot be moved into itself")
                    # Cycle checks MUST consider archived folders too: an archived folder still
                    # forms a parent link, so A -> (archived B) -> live C would otherwise hide C
                    # from A's descendant set and let A move under C, creating a real cycle.
                    descendants = await self._descendant_ids(
                        organization_id, folder_id, include_deleted=True
                    )
                    if parent_id in descendants:
                        raise FolderConflictError(
                            "A folder cannot be moved into one of its own descendants"
                        )
                    target = await self._get(organization_id, parent_id, include_deleted=False)
                    if target is None:
                        raise OrgFileNotFoundError(f"Target folder not found: {parent_id}")
                values["parent_id"] = parent_id

            try:
                await self.db.execute(
                    update(OrganizationFileFolder)
                    .where(OrganizationFileFolder.id == folder_id)
                    .values(**values)
                )
                await self.db.flush()
            except IntegrityError as e:
                await self.db.rollback()
                if _is_unique_violation(e):
                    raise FolderConflictError(
                        "A folder with that name already exists in the target location"
                    ) from None
                raise
        await self.db.commit()

        every = await self._load_folders(organization_id, include_deleted=True)
        by_id = {r.id: r for r in every}
        updated = await self._get(organization_id, folder_id)
        return self._to_dict(updated, by_id)

    async def archive_folder(self, organization_id: str, folder_id: uuid.UUID) -> Dict[str, int]:
        """Soft-delete a folder, its descendant folders, and every file inside them.

        Never touches the storage counter: bytes are released only by the retention sweep.
        """
        async with org_advisory_lock(self.db, _lock_key(organization_id)):
            folder = await self._get(organization_id, folder_id, include_deleted=False)
            if folder is None:
                raise OrgFileNotFoundError(f"Folder not found: {folder_id}")

            # include_deleted=True so a live branch hanging off an ALREADY-archived intermediate is
            # still cascaded. Otherwise it would survive with no live ancestor — invisible in the UI
            # but still counted in storage. The UPDATEs filter deleted_at IS NULL, so re-including
            # already-archived rows is a no-op.
            target_ids = {folder_id} | await self._descendant_ids(
                organization_id, folder_id, include_deleted=True
            )
            counts = await self._archive_folder_ids(organization_id, target_ids)
        await self.db.commit()
        return counts

    async def _archive_folder_ids(
        self, organization_id: str, folder_ids: Set[uuid.UUID]
    ) -> Dict[str, int]:
        """Stamp deleted_at on the given folders and all live files inside them."""
        if not folder_ids:
            return {"folders": 0, "files": 0}
        now = _utcnow()
        org = uuid.UUID(str(organization_id))

        files_result = await self.db.execute(
            update(OrganizationFile)
            .where(
                OrganizationFile.organization_id == org,
                OrganizationFile.folder_id.in_(folder_ids),
                OrganizationFile.deleted_at.is_(None),
            )
            .values(deleted_at=now, updated_at=now)
        )
        folders_result = await self.db.execute(
            update(OrganizationFileFolder)
            .where(
                OrganizationFileFolder.organization_id == org,
                OrganizationFileFolder.id.in_(folder_ids),
                OrganizationFileFolder.deleted_at.is_(None),
            )
            .values(deleted_at=now, updated_at=now)
        )
        return {
            "folders": folders_result.rowcount or 0,
            "files": files_result.rowcount or 0,
        }

    async def restore_folder(self, organization_id: str, folder_id: uuid.UUID) -> Dict[str, Any]:
        """Restore an archived folder (and its archived subtree)."""
        async with org_advisory_lock(self.db, _lock_key(organization_id)):
            folder = await self._get(organization_id, folder_id, include_deleted=True)
            if folder is None:
                raise OrgFileNotFoundError(f"Folder not found: {folder_id}")
            if folder.deleted_at is None:
                every_live = await self._load_folders(organization_id, include_deleted=True)
                return self._to_dict(folder, {r.id: r for r in every_live})  # already live

            # Restore ONLY what THIS folder's archive stamped. A cascade stamps every row it touches
            # with the same timestamp, so scoping to that value leaves items that were archived
            # independently (earlier, on purpose) still archived instead of silently resurrecting them.
            stamp = folder.deleted_at
            target_ids = {folder_id} | await self._descendant_ids(
                organization_id, folder_id, include_deleted=True
            )
            now = _utcnow()
            org = uuid.UUID(str(organization_id))
            try:
                await self.db.execute(
                    update(OrganizationFileFolder)
                    .where(
                        OrganizationFileFolder.organization_id == org,
                        OrganizationFileFolder.id.in_(target_ids),
                        OrganizationFileFolder.deleted_at == stamp,
                    )
                    .values(deleted_at=None, updated_at=now)
                )
                await self.db.execute(
                    update(OrganizationFile)
                    .where(
                        OrganizationFile.organization_id == org,
                        OrganizationFile.folder_id.in_(target_ids),
                        OrganizationFile.deleted_at == stamp,
                    )
                    .values(deleted_at=None, updated_at=now)
                )
                await self.db.flush()
            except IntegrityError as e:
                await self.db.rollback()
                if _is_unique_violation(e):
                    raise FolderConflictError(
                        "Restoring would collide with an existing name — rename the conflicting "
                        "item first"
                    ) from None
                raise
        await self.db.commit()

        every = await self._load_folders(organization_id, include_deleted=True)
        by_id = {r.id: r for r in every}
        restored = await self._get(organization_id, folder_id)
        return self._to_dict(restored, by_id)

    # ------------------------------------------------------------------ bulk ops

    async def move_items(
        self,
        organization_id: str,
        file_ids: List[uuid.UUID],
        folder_ids: List[uuid.UUID],
        target_folder_id: Optional[uuid.UUID] = None,
    ) -> Dict[str, int]:
        """Move files and/or folders into a target folder (None = root).

        Purely organizational: never touches the storage counter.
        """
        if not file_ids and not folder_ids:
            raise FileValidationError("Nothing to move")

        async with org_advisory_lock(self.db, _lock_key(organization_id)):
            org = uuid.UUID(str(organization_id))
            if target_folder_id is not None:
                target = await self._get(organization_id, target_folder_id, include_deleted=False)
                if target is None:
                    raise OrgFileNotFoundError(f"Target folder not found: {target_folder_id}")

            moved_folders = 0
            for folder_id in folder_ids:
                folder = await self._get(organization_id, folder_id, include_deleted=False)
                if folder is None:
                    raise OrgFileNotFoundError(f"Folder not found: {folder_id}")
                if target_folder_id is not None:
                    # CYCLE PREVENTION on every moved folder.
                    if target_folder_id == folder_id:
                        raise FolderConflictError("A folder cannot be moved into itself")
                    # include_deleted=True: an archived intermediate folder still forms a parent
                    # link, so it must not hide a live descendant from this check.
                    if target_folder_id in await self._descendant_ids(
                        organization_id, folder_id, include_deleted=True
                    ):
                        raise FolderConflictError(
                            "A folder cannot be moved into one of its own descendants"
                        )

            try:
                if folder_ids:
                    result = await self.db.execute(
                        update(OrganizationFileFolder)
                        .where(
                            OrganizationFileFolder.organization_id == org,
                            OrganizationFileFolder.id.in_(folder_ids),
                            OrganizationFileFolder.deleted_at.is_(None),
                        )
                        .values(parent_id=target_folder_id, updated_at=_utcnow())
                    )
                    moved_folders = result.rowcount or 0

                moved_files = 0
                if file_ids:
                    result = await self.db.execute(
                        update(OrganizationFile)
                        .where(
                            OrganizationFile.organization_id == org,
                            OrganizationFile.id.in_(file_ids),
                            OrganizationFile.deleted_at.is_(None),
                        )
                        .values(folder_id=target_folder_id, updated_at=_utcnow())
                    )
                    moved_files = result.rowcount or 0
                await self.db.flush()
            except IntegrityError as e:
                await self.db.rollback()
                if _is_unique_violation(e):
                    raise FolderConflictError(
                        "An item with that name already exists in the target folder"
                    ) from None
                raise
        await self.db.commit()
        return {"files": moved_files, "folders": moved_folders}

    async def bulk_archive(
        self,
        organization_id: str,
        file_ids: List[uuid.UUID],
        folder_ids: List[uuid.UUID],
    ) -> Dict[str, int]:
        """Soft-delete the given files and folders (folders cascade). Never credits the counter."""
        if not file_ids and not folder_ids:
            raise FileValidationError("Nothing to archive")

        async with org_advisory_lock(self.db, _lock_key(organization_id)):
            org = uuid.UUID(str(organization_id))
            now = _utcnow()

            all_folder_ids: Set[uuid.UUID] = set()
            for folder_id in folder_ids:
                folder = await self._get(organization_id, folder_id, include_deleted=False)
                if folder is None:
                    raise OrgFileNotFoundError(f"Folder not found: {folder_id}")
                all_folder_ids.add(folder_id)
                # include_deleted=True — see archive_folder: an archived intermediate must not hide
                # a live branch from the cascade.
                all_folder_ids |= await self._descendant_ids(
                    organization_id, folder_id, include_deleted=True
                )

            counts = await self._archive_folder_ids(organization_id, all_folder_ids)

            archived_files = counts["files"]
            if file_ids:
                result = await self.db.execute(
                    update(OrganizationFile)
                    .where(
                        OrganizationFile.organization_id == org,
                        OrganizationFile.id.in_(file_ids),
                        OrganizationFile.deleted_at.is_(None),
                    )
                    .values(deleted_at=now, updated_at=now)
                )
                archived_files += result.rowcount or 0
        await self.db.commit()
        return {"folders": counts["folders"], "files": archived_files}

    # ------------------------------------------------------------------ validation

    @staticmethod
    def _validate_name(name: str) -> None:
        if not name:
            raise FileValidationError("Folder name is required")
        if name in (".", ".."):
            raise FileValidationError("Invalid folder name")
        if "/" in name or "\\" in name:
            raise FileValidationError("Folder name may not contain path separators")
        if len(name) > 255:
            raise FileValidationError("Folder name is too long")
