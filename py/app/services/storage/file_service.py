"""Organization Files accounting engine (Phase 2b).

Owns the money-critical lifecycle of a durable org file: finalize an already-uploaded object, charge
its bytes to the SHARED ``organizations.storage_used_bytes`` counter exactly once, and release them
only when they are really gone.

Load-bearing invariants (each is pinned by a unit test):

1. **Claim first, charge second.** ``register_uploaded_file`` performs the metadata INSERT as a raw
   ``ON CONFLICT (key) WHERE deleted_at IS NULL DO NOTHING ... RETURNING`` and reserves storage ONLY
   when that INSERT returned a row (i.e. this caller won). A conflict-loser returns the existing row
   and never reserves — so concurrent registers of the same object charge exactly once.
2. **A conflict is not a breach.** The compensating blob-delete runs ONLY on a quota breach (where
   this caller is the row's owner). A conflict-loser must NEVER delete the object: the winner's row
   points at that same server-minted key, and deleting it would destroy the winner's file.
3. **Structurally immune to the autoflush trap.** The claim is a raw INSERT statement, not an ORM
   ``session.add``, and ``DO NOTHING`` means a conflict yields zero rows instead of an
   ``IntegrityError``. There is therefore no flush-time exception to mis-handle (contrast the
   knowledge register path, which needs an explicit duplicate-key guard).
4. **Soft-delete never credits.** Deleting stamps ``deleted_at`` only; bytes return to the counter
   solely via the retention sweep's hard delete (a later phase).
"""
import asyncio
import logging
import mimetypes
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.organization import Organization
from app.models.organization_file import OrganizationFile, OrganizationFileFolder
from app.services.knowledge.storage_service import get_files_storage_backend
from app.services.storage.accounting import (
    advisory_used_bytes,
    release_storage_bytes,
    reserve_storage_bytes,
)
from app.services.storage.keys import build_file_revision_key, build_file_storage_key
from app.services.storage.quota import resolve_storage_cap_bytes

logger = logging.getLogger(__name__)

MAX_RESTORE_NAME_ATTEMPTS = 8

# Register computes the next free "name (n)" with one query, so these attempts only have to absorb
# a lost race against a concurrent upload that picked the same free name — never the depth of the
# duplicate stack. A handful is plenty; the unique index remains the authoritative guard.
MAX_NAME_DEDUPE_ATTEMPTS = 8

# LIKE metacharacters, escaped so a filename containing '_' or '%' (both common) still matches only
# itself. Paired with escape="\\" at the call site.
_LIKE_ESCAPE = str.maketrans({"\\": "\\\\", "%": "\\%", "_": "\\_"})

# Hard ceiling for a single server-side text save, matching the 50 MiB single-PUT ceiling the
# client-upload path advertises. This bounds request memory; the org's plan cap is enforced
# separately by the accounting transaction.
MAX_TEXT_CONTENT_BYTES = 50 * 1024 * 1024

# Ceiling for reading a file's text back into memory — deliberately an order of magnitude BELOW the
# write ceiling. A read is consumed by a caller that holds the whole string (a workflow node puts it
# in run state, which LangGraph checkpoints into Postgres on every step; an agent puts it in a
# prompt), so the blast radius of a large read is far bigger than that of a large write. The backend
# has no ranged read to fall back on either — ``download`` buffers the entire object.
#
# The asymmetry is intentional and has one visible consequence: appending to a file bigger than this
# is refused, because append is read-modify-write. Refusing is the right answer there.
MAX_TEXT_READ_BYTES = 5 * 1024 * 1024

# Ceiling on rows any listing hands to a caller outside the HTTP API, which does its own bounding
# (`page_size` is Query(50, ge=1, le=200)). Lives here rather than in each caller so the agent tools
# and the workflow node cannot drift apart: both feed their result into an LLM context and into a
# checkpoint row, so "how many rows is too many" is one question with one answer.
MAX_LIST_LIMIT = 200

# Postgres unique_violation. Checked via SQLSTATE rather than by string-matching the message.
SQLSTATE_UNIQUE_VIOLATION = "23505"

# 23505 alone does not say WHICH index objected, and the two that can fire mean opposite things:
# a display-name clash is a relabel, a primary-key clash means a row already owns this object.
FILE_NAME_UNIQUE_INDEX = "uq_org_files_folder_name_active"
FILE_PRIMARY_KEY = "organization_files_pkey"

# The display name is stored in a bounded column, and overflowing it raises a DataError — a class
# the retry loop cannot absorb — so the auto-suffix trims to fit rather than letting it through.
MAX_DISPLAY_NAME_CHARS = OrganizationFile.original_name.type.length or 500


def _utcnow() -> datetime:
    """Timezone-AWARE UTC now — these columns are TIMESTAMPTZ (see the model)."""
    return datetime.now(timezone.utc)


def _split_name(name: str) -> tuple[str, str]:
    """Split a display name into (stem, extension) for suffixing.

    A dotfile has no stem to number — ``.env`` must become ``.env (1)``, not ``" (1).env"`` — so an
    empty stem keeps the whole name. Shared by the suffix builder and the free-number lookup, which
    have to agree exactly or the lookup would never recognise the names it generated.
    """
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem:
        return name, ""
    return stem, f".{ext}"


def _is_unique_violation(error: Exception) -> bool:
    """True iff the driver reported SQLSTATE 23505 (asyncpg exposes ``sqlstate``, psycopg ``pgcode``)."""
    orig = getattr(error, "orig", None)
    code = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    return code == SQLSTATE_UNIQUE_VIOLATION


def _violated_constraint(error: Exception) -> Optional[str]:
    """Name of the index/constraint a 23505 came from, or None if the driver did not say.

    asyncpg puts it on the exception; psycopg hides it behind ``diag``.
    """
    orig = getattr(error, "orig", None)
    name = getattr(orig, "constraint_name", None)
    if name is None:
        name = getattr(getattr(orig, "diag", None), "constraint_name", None)
    return name


class FileServiceError(Exception):
    """Base exception for the Files service.

    ``code`` is a STABLE machine token, distinct from the human message. The workflow engine reads
    it off any raised exception (``getattr(e, "code", None)``) and publishes it on the terminal
    ``node_error`` event, so a frontend can branch on the failure deterministically instead of
    pattern-matching free text. Treat these strings as a public contract: rename one and every
    consumer that switches on it breaks silently.
    """

    code: Optional[str] = None


class OrgFileNotFoundError(FileServiceError):
    """Raised when a file (or its uploaded object) cannot be found."""

    code = "file_not_found"


class FileValidationError(FileServiceError):
    """Raised when the request is malformed (bad key, empty object, bad name)."""

    code = "file_invalid"


class FileAccessDeniedError(FileServiceError):
    """Raised when the file does not belong to the caller's organization."""

    code = "file_access_denied"


class FileNotTextError(FileValidationError):
    """Raised when an operation needs real text and the file's bytes are not valid UTF-8.

    Its own code, because the remedy is specific and worth telling the user precisely: the file is
    a PDF or an image, and no amount of retrying or upgrading will make appending to it work.
    """

    code = "file_not_text"


class FileContentConflictError(FileServiceError):
    """Raised when a text mutation loses an optimistic content-version race."""

    code = "file_content_conflict"


class FileTooLargeError(FileServiceError):
    """Raised when submitted content exceeds the hard per-save ceiling.

    Distinct from ``FileQuotaExceededError``: this is a fixed request-size limit (413), not the
    org's storage plan being full (a quota denial the user can resolve by upgrading).
    """

    code = "file_too_large"

    def __init__(self, message: str, *, limit: int, size: int):
        super().__init__(message)
        self.limit = limit
        self.size = size


class FileQuotaExceededError(FileServiceError):
    """Raised when storing the object would exceed the org's storage cap.

    Carries ``limit`` and ``current`` so the API layer can emit a STRUCTURED denial envelope
    (layer=quota) the frontend can render as an upgrade CTA — not just a message.
    """

    code = "storage_quota_exceeded"

    def __init__(
        self,
        message: str,
        *,
        limit: Optional[int] = None,
        current: Optional[int] = None,
    ):
        super().__init__(message)
        self.limit = limit
        self.current = current


class FileService:
    """Durable, org-scoped file metadata + storage accounting."""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.storage = get_files_storage_backend()

    # ------------------------------------------------------------------ helpers

    def _normalize_key(self, key: str) -> str:
        """Strip any scheme prefix so we always work with the raw object key."""
        if key.startswith("local://"):
            return key[len("local://"):]
        return key

    def _assert_org_owns_key(self, organization_id: str, key: str) -> str:
        """Tenancy anchor: a server-minted key MUST live under this org's prefix."""
        normalized = self._normalize_key(key)
        if not normalized.startswith(f"{organization_id}/"):
            raise FileValidationError("Storage key does not belong to this organization")
        return normalized

    async def _get_by_id(
        self, organization_id: str, file_id: uuid.UUID, include_deleted: bool = False
    ) -> Optional[OrganizationFile]:
        stmt = select(OrganizationFile).where(
            OrganizationFile.id == file_id,
            OrganizationFile.organization_id == uuid.UUID(str(organization_id)),
        )
        if not include_deleted:
            stmt = stmt.where(OrganizationFile.deleted_at.is_(None))
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def _assert_folder_is_live_in_org(
        self, organization_id: str, folder_id: Optional[uuid.UUID]
    ) -> None:
        """Org-pin a client-supplied folder_id before it is written.

        Without this, a caller could attach a file to ANOTHER org's folder (the FK is not
        org-composite, so the database accepts it) or to an archived folder, and the difference
        between "foreign folder" (insert succeeds) and "unknown folder" (FK violation) would leak
        cross-tenant folder existence. Both cases now fail identically as a 404.

        Queried directly rather than via FolderService to avoid a circular import.
        """
        if folder_id is None:
            return
        found = (
            await self.db.execute(
                select(OrganizationFileFolder.id).where(
                    OrganizationFileFolder.id == folder_id,
                    OrganizationFileFolder.organization_id == uuid.UUID(str(organization_id)),
                    OrganizationFileFolder.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if found is None:
            raise OrgFileNotFoundError(f"Folder not found: {folder_id}")

    async def _get_live_by_key(self, organization_id: str, key: str) -> Optional[OrganizationFile]:
        return (
            await self.db.execute(
                select(OrganizationFile).where(
                    OrganizationFile.key == key,
                    OrganizationFile.organization_id == uuid.UUID(str(organization_id)),
                    OrganizationFile.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()

    def _to_dict(self, row: OrganizationFile) -> Dict[str, Any]:
        return {
            "id": str(row.id),
            "organization_id": str(row.organization_id),
            "key": row.key,
            "original_name": row.original_name,
            "content_type": row.content_type,
            "size": row.size,
            "content_version": int(row.content_version or 1),
            "folder_id": str(row.folder_id) if row.folder_id else None,
            "context": row.context,
            "deleted_at": row.deleted_at.isoformat() if row.deleted_at else None,
            "uploaded_at": row.uploaded_at.isoformat() if row.uploaded_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    @staticmethod
    def _guess_text_content_type(display_name: str) -> str:
        """Content type for a server-written text file, inferred from its name.

        Worth inferring rather than stamping everything ``text/plain``: the type is what makes a
        ``.md`` render as markdown in the editor, and it is the value ``save_text_content``
        preserves on every later edit (it passes ``content_type=None`` precisely so a text edit does
        not change what the file IS). Getting it wrong once therefore sticks for the file's life.

        Falls back to UTF-8 plain text for names ``mimetypes`` cannot place. Nothing here is a
        security control — the serve endpoint neutralizes dangerous types on the way out.
        """
        guessed, _ = mimetypes.guess_type(display_name)
        return guessed or "text/plain; charset=utf-8"

    @staticmethod
    def _validate_display_name(name: str) -> str:
        """Vet a caller-supplied display name and return the trimmed form.

        Extracted from ``rename_file`` so the server-side create path applies the SAME rules. That
        matters more here than it looks: the client-upload path never validates the display name
        beyond a length bound (the storage key is sanitized separately, so a name is only ever a
        label), but a name reaching ``create_text_file`` can be LLM-authored — a workflow node
        writing ``{{agent.title}}.md`` — and "../secrets" as a label is confusing at best.

        The length clamp is what keeps the duplicate-name retry loop viable: overflowing the bounded
        column raises ``DataError``, which is not an ``IntegrityError`` and so escapes that loop
        entirely (the same trap ``_suffixed_name`` guards against).
        """
        name = (name or "").strip()
        if not name or name in (".", ".."):
            raise FileValidationError("Invalid file name")
        if "/" in name or "\\" in name:
            raise FileValidationError("File name may not contain path separators")
        return name[:MAX_DISPLAY_NAME_CHARS]

    async def _compensating_delete(self, key: str) -> None:
        """Best-effort object cleanup. Never masks the error that triggered it."""
        try:
            await self.storage.delete(key)
        except Exception as e:  # noqa: BLE001
            logger.warning("Compensating delete failed for %s: %s", key, e)

    # ------------------------------------------------------------------ register

    async def register_uploaded_file(
        self,
        *,
        organization_id: str,
        user_id: Optional[str],
        file_id: uuid.UUID,
        key: str,
        original_name: str,
        content_type: Optional[str] = None,
        folder_id: Optional[uuid.UUID] = None,
    ) -> Dict[str, Any]:
        """Finalize a direct-to-storage upload: verify the object, claim the row, charge once.

        Ordering is deliberate — see invariants 1 and 2 in the module docstring: the INSERT claims
        the key first, and ONLY the winner reserves storage. A conflict-loser returns the existing
        row without charging and without touching the object.
        """
        normalized_key = self._assert_org_owns_key(organization_id, key)

        # Verify the object actually landed and take its AUTHORITATIVE size (never the client's).
        props = await self.storage.get_blob_properties(normalized_key)
        if props is None:
            raise OrgFileNotFoundError("Uploaded object not found in storage")
        size = int(props.get("size") or 0)
        if size <= 0:
            raise FileValidationError("File is empty.")

        # A client-supplied folder_id must belong to THIS org and be live before it is written.
        await self._assert_folder_is_live_in_org(organization_id, folder_id)

        cap = await resolve_storage_cap_bytes(self.db, organization_id)

        # CLAIM: raw INSERT ... ON CONFLICT DO NOTHING RETURNING. A conflict on the active-KEY index
        # returns zero rows rather than raising, so there is no flush-time IntegrityError to
        # mis-handle. The active (org, folder, display-name) index is NOT covered by that clause and
        # still raises — that one is retried under a deduped name (see below).
        def _claim(display_name: str):
            return (
                pg_insert(OrganizationFile.__table__)
                .values(
                    id=file_id,
                    organization_id=uuid.UUID(str(organization_id)),
                    user_id=uuid.UUID(str(user_id)) if user_id else None,
                    folder_id=folder_id,
                    context="files",
                    key=normalized_key,
                    original_name=display_name,
                    content_type=content_type or props.get("content_type"),
                    size=size,
                )
                .on_conflict_do_nothing(
                    index_elements=[OrganizationFile.__table__.c.key],
                    index_where=text("deleted_at IS NULL"),
                )
                .returning(OrganizationFile.__table__.c.id)
            )

        name = original_name
        floor = 1  # smallest suffix THIS request has not tried yet
        try:
            for _ in range(MAX_NAME_DEDUPE_ATTEMPTS):
                try:
                    winner_id = (await self.db.execute(_claim(name))).scalar_one_or_none()
                    break
                except IntegrityError as e:
                    await self.db.rollback()
                    constraint = _violated_constraint(e)
                    if not _is_unique_violation(e) or (
                        constraint is not None and constraint != FILE_NAME_UNIQUE_INDEX
                    ):
                        # Some OTHER unique index objected — the primary key, most likely, meaning
                        # a row with this file_id already exists. Renaming would not help and
                        # retrying would just burn the whole budget on the same rejection.
                        raise
                    # Only the LABEL collides — the upload itself is perfectly good, so take the
                    # next free "name (n)" instead of failing it. ``floor`` keeps the suffix
                    # strictly increasing within this request: uncommitted rivals are invisible to
                    # the lookup, so without it N simultaneous uploads of one name could all keep
                    # re-proposing the same number and starve the budget.
                    name, used = await self._next_free_name(
                        organization_id, folder_id, original_name, minimum=floor
                    )
                    floor = used + 1
            else:
                raise FileValidationError(
                    f"Could not find a free name for '{original_name}' in this folder"
                )
        except Exception as exc:
            # Anything that escapes the loop means NO row claimed this key — including a failure
            # inside the free-name lookup — so the uploaded object belongs to nobody and is ours to
            # clean up. The conflict-LOSER case never lands here: it is a returned row, not a raise,
            # and its object is the winner's to keep.
            await self.db.rollback()
            if _violated_constraint(exc) != FILE_PRIMARY_KEY:
                # A primary-key clash is the one exception: a row with this file_id already exists
                # and points at this very key. It may be SOFT-DELETED (the active-key arbiter above
                # does not see those), and deleting the object would empty out the file the user
                # can still restore.
                await self._compensating_delete(normalized_key)
            raise

        if winner_id is None:
            # CONFLICT-LOSER: a live row already owns this key. Return it WITHOUT reserving (so the
            # bytes are charged exactly once) and WITHOUT deleting the object — the winner's row
            # points at this same key, so deleting it would destroy the winner's file.
            existing = await self._get_live_by_key(organization_id, normalized_key)
            payload = self._to_dict(existing) if existing is not None else None
            await self.db.rollback()
            if payload is None:
                raise FileServiceError(
                    "Storage key is already registered but the owning row could not be read"
                )
            return payload

        # WINNER: charge exactly once, atomically, inside this transaction.
        if not await reserve_storage_bytes(self.db, organization_id, size, cap):
            # QUOTA BREACH — a different path from a conflict. We are the row's owner here, so the
            # object is ours to clean up: undo the row, then delete the object OUTSIDE the tx.
            await self.db.rollback()
            await self._compensating_delete(normalized_key)
            # Read the (rolled-back) usage so the denial can carry current/limit for the upgrade CTA.
            current_used = await advisory_used_bytes(self.db, organization_id)
            raise FileQuotaExceededError(
                f"The workspace storage limit of {(cap or 0) / (1024 ** 3):.1f} GB would be exceeded "
                f"by this file. Delete files or contact the installation operator.",
                limit=cap,
                current=current_used,
            )

        await self.db.commit()
        row = await self._get_by_id(organization_id, winner_id)
        if row is None:  # pragma: no cover - defensive
            raise FileServiceError("Registered file could not be read back")
        return self._to_dict(row)

    # ------------------------------------------------------------------ reads / rename

    async def list_files(
        self,
        organization_id: str,
        scope: str = "active",
        folder_id: Optional[uuid.UUID] = None,
        limit: int = 100,
        offset: int = 0,
        root_only: bool = False,
    ) -> Dict[str, Any]:
        """List the org's files. Always org-pinned — never a bare id lookup.

        ``folder_id=None`` means EVERY folder, not the top level — so without ``root_only`` there
        is no way to ask for the files that live outside any folder, which is exactly where a file
        created with no folder lands. Set ``root_only=True`` for that; it is ignored when a
        ``folder_id`` is given, since that is already a narrower question.
        """
        base = select(OrganizationFile).where(
            OrganizationFile.organization_id == uuid.UUID(str(organization_id)),
            # An external end-user's documents are the organization's property but
            # not its filing cabinet. They carry no folder, so without this they
            # would surface in the root listing beside the admin's own files.
            # Reachable through the project's own Files view instead.
            OrganizationFile.project_id.is_(None),
        )
        if scope == "active":
            base = base.where(OrganizationFile.deleted_at.is_(None))
        elif scope == "archived":
            base = base.where(OrganizationFile.deleted_at.is_not(None))
        if folder_id is not None:
            base = base.where(OrganizationFile.folder_id == folder_id)
        elif root_only:
            base = base.where(OrganizationFile.folder_id.is_(None))

        rows = list(
            (
                await self.db.execute(
                    base.order_by(OrganizationFile.uploaded_at.desc()).limit(limit).offset(offset)
                )
            ).scalars().all()
        )
        total = (
            await self.db.execute(
                select(func.count()).select_from(base.subquery())
            )
        ).scalar() or 0
        return {"items": [self._to_dict(r) for r in rows], "total": int(total)}

    async def get_file(
        self, *, organization_id: str, file_id: uuid.UUID
    ) -> Dict[str, Any]:
        """One live file's metadata, org-pinned. Raises rather than returning None.

        The public form of ``_get_by_id`` for callers outside this module that want a single file
        rather than a page of them — a workflow node resolving a bound file, and later the agent
        file tools. Deliberately raises: every such caller has a specific file in mind, so "not
        found" is an error at their level, not a value to branch on.
        """
        row = await self._get_by_id(organization_id, file_id)
        if row is None:
            raise OrgFileNotFoundError(f"File not found: {file_id}")
        return self._to_dict(row)

    async def search_files_by_name(
        self,
        *,
        organization_id: str,
        query: str,
        limit: int = 20,
    ) -> Dict[str, Any]:
        """Find LIVE files whose display name contains ``query``, case-insensitively.

        The lookup an agent needs to answer "where is cv_resume.md" without being handed a file
        id. Substring rather than prefix because a user names a file from memory and rarely from
        its first character.

        ``query`` is escaped against the LIKE metacharacters before it reaches the pattern — a name
        containing ``_`` or ``%`` (both common in filenames) must match only itself, and an
        unescaped ``%`` from a user's phrasing would otherwise turn the search into "list
        everything". Same ``_LIKE_ESCAPE`` table and ``escape="\\\\"`` pairing ``_next_free_name``
        uses; the two must agree or one of them is wrong.

        Returns ``{"items": [...], "total": n}`` like ``list_files`` — ``total`` is the unclipped
        match count, so a caller can tell the user its list was truncated instead of implying the
        rest do not exist.
        """
        query = (query or "").strip()
        if not query:
            return {"items": [], "total": 0}

        pattern = f"%{query.translate(_LIKE_ESCAPE)}%"
        base = select(OrganizationFile).where(
            OrganizationFile.organization_id == uuid.UUID(str(organization_id)),
            OrganizationFile.deleted_at.is_(None),
            OrganizationFile.original_name.ilike(pattern, escape="\\"),
            # Same reasoning as list_files: this backs the in-app assistant's
            # find_org_files, and an admin searching their own files must not be
            # answered with a customer's end-user's documents.
            OrganizationFile.project_id.is_(None),
        )

        rows = list(
            (
                await self.db.execute(
                    base.order_by(OrganizationFile.uploaded_at.desc()).limit(limit)
                )
            ).scalars().all()
        )
        total = (
            await self.db.execute(select(func.count()).select_from(base.subquery()))
        ).scalar() or 0
        return {"items": [self._to_dict(r) for r in rows], "total": int(total)}

    async def rename_file(
        self, organization_id: str, file_id: uuid.UUID, name: str
    ) -> Dict[str, Any]:
        """Rename the display name only. No storage change, so the counter is untouched."""
        name = self._validate_display_name(name)

        row = await self._get_by_id(organization_id, file_id)
        if row is None:
            raise OrgFileNotFoundError(f"File not found: {file_id}")
        try:
            await self.db.execute(
                update(OrganizationFile)
                .where(OrganizationFile.id == file_id)
                .values(original_name=name, updated_at=_utcnow())
            )
            await self.db.commit()
        except IntegrityError as e:
            await self.db.rollback()
            if _is_unique_violation(e):
                raise FileValidationError(
                    f"A file named '{name}' already exists in this folder"
                ) from None
            raise
        return self._to_dict(await self._get_by_id(organization_id, file_id))

    # ------------------------------------------------------------------ lifecycle

    async def soft_delete_file(self, organization_id: str, file_id: uuid.UUID) -> None:
        """Soft-delete: stamp ``deleted_at`` ONLY.

        NEVER releases storage — bytes return to the counter solely when the retention sweep hard
        deletes the row (a later phase). Idempotent: re-deleting matches no live row and no-ops.
        """
        result = await self.db.execute(
            update(OrganizationFile)
            .where(
                OrganizationFile.id == file_id,
                OrganizationFile.organization_id == uuid.UUID(str(organization_id)),
                OrganizationFile.deleted_at.is_(None),
            )
            .values(deleted_at=_utcnow(), updated_at=_utcnow())
        )
        if result.rowcount == 0:
            # Either already soft-deleted (idempotent no-op) or not this org's file.
            existing = await self._get_by_id(organization_id, file_id, include_deleted=True)
            await self.db.commit()
            if existing is None:
                raise OrgFileNotFoundError(f"File not found: {file_id}")
            return
        await self.db.commit()

    async def restore_file(self, organization_id: str, file_id: uuid.UUID) -> Dict[str, Any]:
        """Un-delete a soft-deleted file. Refused when the organization is archived (inactive).

        No ledger change: soft-delete never released the bytes, so restoring never re-charges. On a
        name collision with a live sibling, a non-colliding name is generated (bounded retries).
        """
        is_active = (
            await self.db.execute(
                select(Organization.is_active).where(
                    Organization.id == uuid.UUID(str(organization_id))
                )
            )
        ).scalar_one_or_none()
        if is_active is False:
            raise FileValidationError("Cannot restore files while the organization is archived")

        row = await self._get_by_id(organization_id, file_id, include_deleted=True)
        if row is None:
            raise OrgFileNotFoundError(f"File not found: {file_id}")
        if row.deleted_at is None:
            return self._to_dict(row)  # already live — idempotent

        base_name = row.original_name
        for attempt in range(MAX_RESTORE_NAME_ATTEMPTS):
            candidate = base_name if attempt == 0 else self._suffixed_name(base_name, attempt + 1)
            try:
                await self.db.execute(
                    update(OrganizationFile)
                    .where(OrganizationFile.id == file_id)
                    .values(
                        deleted_at=None,
                        original_name=candidate,
                        updated_at=_utcnow(),
                    )
                )
                await self.db.commit()
                restored = await self._get_by_id(organization_id, file_id)
                return self._to_dict(restored)
            except IntegrityError as e:
                # Only a unique violation on the active-name index is retryable; anything else
                # (FK, check constraint, …) is a real error and must surface.
                await self.db.rollback()
                if not _is_unique_violation(e):
                    raise
        raise FileValidationError(
            "Could not restore the file: a non-colliding name could not be generated"
        )

    async def _next_free_name(
        self,
        organization_id: str,
        folder_id: Optional[uuid.UUID],
        name: str,
        minimum: int = 1,
        project_external_user_id: Optional[uuid.UUID] = None,
    ) -> tuple[str, int]:
        """Smallest ``name (n)`` at or above ``minimum`` not taken by a LIVE sibling in the folder.

        Resolved in ONE query rather than by retrying the insert with n = 1, 2, 3…: the database is
        cross-region, so a folder holding fifteen copies of ``report.md`` would otherwise cost
        fifteen round-trips to land the sixteenth. The predicates mirror the partial unique index
        (``deleted_at IS NULL AND context = 'files'``, folder compared NULL-safely) exactly, so this
        cannot propose a name the index will reject for a reason it did not consider — a soft-deleted
        namesake does not occupy a number, because it does not occupy the index either.
        """
        stem, ext = _split_name(name)
        pattern = f"{stem.translate(_LIKE_ESCAPE)} (%){ext.translate(_LIKE_ESCAPE)}"
        rows = (
            await self.db.execute(
                select(OrganizationFile.original_name).where(
                    OrganizationFile.organization_id == uuid.UUID(str(organization_id)),
                    OrganizationFile.folder_id.is_not_distinct_from(folder_id),
                    # Mirrors the index, which now includes the external end-user:
                    # without this the search would consider names taken by OTHER
                    # end-users and suffix a name that is in fact free.
                    OrganizationFile.project_external_user_id.is_not_distinct_from(
                        project_external_user_id
                    ),
                    OrganizationFile.context == "files",
                    OrganizationFile.deleted_at.is_(None),
                    OrganizationFile.original_name.like(pattern, escape="\\"),
                )
            )
        ).scalars().all()

        # LIKE's '%' also matches non-digits ("report (draft).md"), so the numbers are extracted
        # with an anchored pattern instead of trusting the coarse index-friendly filter.
        matcher = re.compile(rf"^{re.escape(stem)} \((\d+)\){re.escape(ext)}$")
        taken = {int(m.group(1)) for m in (matcher.match(r) for r in rows) if m}

        n = max(1, minimum)
        while n in taken:
            n += 1
        return self._suffixed_name(name, n), n

    @staticmethod
    def _suffixed_name(name: str, n: int) -> str:
        """``report.pdf`` + 1 -> ``report (1).pdf`` — the number goes BEFORE the extension.

        The stem is trimmed when the suffix would push the name past the column width. Letting it
        overflow instead raises a DataError, which is not an IntegrityError and so escapes the
        retry loop entirely: a clean rename would surface as a 500.
        """
        stem, ext = _split_name(name)
        suffix = f" ({n})"
        room = MAX_DISPLAY_NAME_CHARS - len(suffix) - len(ext)
        if room < 1:  # pathological: the extension alone all but fills the column
            return f"{name[: max(0, MAX_DISPLAY_NAME_CHARS - len(suffix))]}{suffix}"
        return f"{stem[:room]}{suffix}{ext}"

    async def overwrite_file(
        self,
        *,
        organization_id: str,
        file_id: uuid.UUID,
        new_key: str,
        content_type: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Point a file at a NEW object, applying the exact signed size delta to the counter.

        The current size is read under ``FOR UPDATE`` so the delta cannot race another writer. The
        OLD object is deleted only AFTER the commit — if the transaction fails, the file still
        points at bytes that exist.
        """
        normalized_new = self._assert_org_owns_key(organization_id, new_key)

        props = await self.storage.get_blob_properties(normalized_new)
        if props is None:
            raise OrgFileNotFoundError("Uploaded object not found in storage")
        new_size = int(props.get("size") or 0)
        if new_size <= 0:
            raise FileValidationError("File is empty.")

        return await self._swap_file_object(
            organization_id=organization_id,
            file_id=file_id,
            new_key=normalized_new,
            new_size=new_size,
            content_type=content_type or props.get("content_type"),
        )

    async def _swap_file_object(
        self,
        *,
        organization_id: str,
        file_id: uuid.UUID,
        new_key: str,
        new_size: int,
        content_type: Optional[str] = None,
        expected_content_version: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Point a file at an object ALREADY in storage, applying the exact signed size delta.

        The single accounting transaction behind every content replacement, whichever way the bytes
        arrived: a client PUT finalized by an upload token, or a server-side text save. Callers
        differ only in how they obtain ``new_key``/``new_size`` — the client path reads the
        authoritative size back from storage, the text path knows it from the bytes it just wrote.

        ``content_type=None`` leaves the stored type untouched (a text edit of a ``.md`` stays
        markdown).
        """
        normalized_new = self._assert_org_owns_key(organization_id, new_key)

        locked = (
            await self.db.execute(
                select(OrganizationFile)
                .where(
                    OrganizationFile.id == file_id,
                    OrganizationFile.organization_id == uuid.UUID(str(organization_id)),
                    OrganizationFile.deleted_at.is_(None),
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if locked is None:
            raise OrgFileNotFoundError(f"File not found: {file_id}")

        locked_version = int(locked.content_version or 1)
        if (
            expected_content_version is not None
            and locked_version != expected_content_version
        ):
            await self.db.rollback()
            raise FileContentConflictError(
                "File content changed while the text mutation was in progress"
            )

        old_key, old_size = locked.key, int(locked.size or 0)
        # Snapshotted while the row is still loaded, so the post-commit read below has something to
        # fall back on if the row disappears underneath it.
        pre_swap = self._to_dict(locked)
        delta = new_size - old_size

        if delta > 0:
            cap = await resolve_storage_cap_bytes(self.db, organization_id)
            if not await reserve_storage_bytes(self.db, organization_id, delta, cap):
                await self.db.rollback()
                await self._compensating_delete(normalized_new)  # the NEW object is ours to clean
                # Carry current/limit so the API emits a structured denial, same as register.
                current_used = await advisory_used_bytes(self.db, organization_id)
                raise FileQuotaExceededError(
                    f"The workspace storage limit of {(cap or 0) / (1024 ** 3):.1f} GB would be "
                    f"exceeded by this update. Delete files or contact the installation operator.",
                    limit=cap,
                    current=current_used,
                )
        elif delta < 0:
            await release_storage_bytes(self.db, organization_id, -delta)

        await self.db.execute(
            update(OrganizationFile)
            .where(OrganizationFile.id == file_id)
            .values(
                key=normalized_new,
                size=new_size,
                content_type=content_type or locked.content_type,
                content_version=locked_version + 1,
                updated_at=_utcnow(),
            )
        )
        await self.db.commit()

        # POST-commit only: until now the row still referenced the old object.
        if old_key and old_key != normalized_new:
            await self._compensating_delete(old_key)

        # This read is a courtesy, NOT part of the write — the write is already durable. It must
        # never be able to raise, because every caller's failure handler assumes a raise means the
        # new object is an uncommitted orphan and deletes it. Post-commit that assumption inverts:
        # the committed row points at those bytes, and deleting them would empty out a file the
        # counter is still charging for — bytes that no sweep reclaims, because the reconciler
        # counts rows, not blobs.
        #
        # The window is small but reachable: `_get_by_id` filters `deleted_at IS NULL`, so a
        # soft-delete landing the instant this commit releases the row lock returns None here. That
        # became a realistic race once server-side writes (the Files node, an agent) started
        # running concurrently with a user clicking Delete in the UI.
        try:
            row = await self._get_by_id(organization_id, file_id)
        except Exception as e:  # noqa: BLE001
            logger.warning("Post-commit read-back failed for file %s: %s", file_id, e)
            row = None
        if row is None:
            # Report what we know to be true rather than failing a write that succeeded.
            return {**pre_swap, "key": normalized_new, "size": new_size,
                    "content_type": content_type or pre_swap.get("content_type")}
        return self._to_dict(row)

    async def save_text_content(
        self,
        *,
        organization_id: str,
        file_id: uuid.UUID,
        content: str,
        expected_content_version: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Persist edited TEXT for a file. The SERVER writes the bytes; there is no client upload.

        This is the write primitive for the in-app editor and, later, for agent-driven file edits:
        the caller sends a string and the backend owns the object entirely, so nothing has to be
        presigned, PUT and registered just to change some text.

        The bytes land on a NEW object first and the row is swapped onto it inside the accounting
        transaction, so a failure at any point leaves the file still pointing at readable bytes. The
        previous object is deleted only after that transaction commits.

        Empty content is allowed — clearing a file is a legitimate edit (unlike the client-upload
        path, where a zero-byte object means the upload did not really happen).

        Callers may supply ``expected_content_version`` for compare-and-swap semantics. Existing
        editor callers that omit it retain the established last-write-wins behavior.
        """
        data = content.encode("utf-8")
        new_size = len(data)
        if new_size > MAX_TEXT_CONTENT_BYTES:
            raise FileTooLargeError(
                f"Content is {new_size} bytes, over the {MAX_TEXT_CONTENT_BYTES}-byte limit for a "
                f"text save.",
                limit=MAX_TEXT_CONTENT_BYTES,
                size=new_size,
            )

        # Org-pinned read: a foreign file id is indistinguishable from a missing one.
        row = await self._get_by_id(organization_id, file_id)
        if row is None:
            raise OrgFileNotFoundError(f"File not found: {file_id}")

        new_key = build_file_revision_key(organization_id, file_id, row.original_name)
        try:
            # Upload completion is itself ambiguous under cancellation/connection loss: the
            # object service may have committed the bytes before the await raised.
            await self.storage.upload(
                data, new_key, content_type=row.content_type or "text/plain; charset=utf-8"
            )
            return await self._swap_file_object(
                organization_id=organization_id,
                file_id=file_id,
                new_key=new_key,
                new_size=new_size,
                content_type=None,  # a text edit does not change what the file IS
                expected_content_version=expected_content_version,
            )
        except FileQuotaExceededError:
            # The swap already deleted the object it refused to charge for.
            raise
        except BaseException:
            # Upload and COMMIT failures can both have ambiguous outcomes. Re-read the
            # canonical row before deleting so cleanup never erases committed content.
            await asyncio.shield(
                self._delete_revision_if_uncommitted(
                    organization_id=organization_id,
                    file_id=file_id,
                    revision_key=new_key,
                )
            )
            raise

    async def _delete_revision_if_uncommitted(
        self,
        *,
        organization_id: str,
        file_id: uuid.UUID,
        revision_key: str,
    ) -> None:
        """Delete failed-write bytes only when no durable row references them."""
        try:
            await self.db.rollback()
            durable_key = (
                await self.db.execute(
                    select(OrganizationFile.key).where(
                        OrganizationFile.id == file_id,
                        OrganizationFile.organization_id == uuid.UUID(str(organization_id)),
                    )
                )
            ).scalar_one_or_none()
        except Exception as exc:  # preserve possible committed data on an ambiguous DB failure
            logger.warning("Cancelled file revision cleanup could not verify commit: %s", exc)
            return
        if durable_key != revision_key:
            await self._compensating_delete(revision_key)

    async def read_text_content(
        self,
        *,
        organization_id: str,
        file_id: uuid.UUID,
        max_bytes: int = MAX_TEXT_READ_BYTES,
        lossy: bool = True,
    ) -> str:
        """Read a file's bytes back as TEXT. The read counterpart of ``save_text_content``.

        Refuses oversized files rather than buffering them: ``download`` has no ranged form, so an
        unbounded read would pull the whole object into the process — and then into whatever holds
        the result (checkpointed workflow state, an LLM prompt). The recorded ``size`` is checked
        first so the refusal costs one row read instead of a full download, and the DOWNLOADED
        length is checked again because the recorded size is a counter that can drift.

        Decoding is lossy by DEFAULT (``errors="replace"``): for a read-only caller, a string with
        U+FFFD where the bytes were invalid is more useful than a decode error it cannot act on.

        ``lossy=False`` is mandatory for any caller that will WRITE the result back. Replacement
        characters are not reversible, so a read-modify-write over a lossy read silently destroys
        every non-UTF-8 byte in the file — it would turn "append a line to this PDF" into "replace
        this PDF with mojibake, delete the original, and bill the org for the ~3x size increase".
        Strict mode refuses that up front, before anything has been written or deleted.
        """
        content, _version = await self._read_text_content_and_version(
            organization_id=organization_id,
            file_id=file_id,
            max_bytes=max_bytes,
            lossy=lossy,
        )
        return content

    async def _read_text_content_and_version(
        self,
        *,
        organization_id: str,
        file_id: uuid.UUID,
        max_bytes: int = MAX_TEXT_READ_BYTES,
        lossy: bool = True,
    ) -> tuple[str, int]:
        # Org-pinned: a foreign file id is indistinguishable from a missing one.
        row = await self._get_by_id(organization_id, file_id)
        if row is None:
            raise OrgFileNotFoundError(f"File not found: {file_id}")

        recorded_size = int(row.size or 0)
        if recorded_size > max_bytes:
            raise FileTooLargeError(
                f"File is {recorded_size} bytes, over the {max_bytes}-byte limit for reading a "
                f"file's content.",
                limit=max_bytes,
                size=recorded_size,
            )

        try:
            data = await self.storage.download(row.key)
        except FileNotFoundError:
            # The row survived but its object did not. Translated deliberately: the raw backend
            # error carries a storage URL, and the workflow engine's retry test scans the message
            # for "http" — a missing object would otherwise be retried as if it were transient.
            raise OrgFileNotFoundError(
                f"File content is missing from storage for file {file_id}"
            ) from None

        if data is None:
            raise OrgFileNotFoundError(
                f"File content is missing from storage for file {file_id}"
            )

        if len(data) > max_bytes:
            # The counter disagreed with reality. Refuse on the authoritative number.
            raise FileTooLargeError(
                f"File is {len(data)} bytes, over the {max_bytes}-byte limit for reading a "
                f"file's content.",
                limit=max_bytes,
                size=len(data),
            )

        if lossy:
            return data.decode("utf-8", errors="replace"), int(row.content_version or 1)
        try:
            return data.decode("utf-8"), int(row.content_version or 1)
        except UnicodeDecodeError:
            raise FileNotTextError(
                f"File {file_id} is not UTF-8 text, so its content cannot be edited as text."
            ) from None

    async def create_text_file(
        self,
        *,
        organization_id: str,
        user_id: Optional[str],
        name: str,
        content: str,
        folder_id: Optional[uuid.UUID] = None,
        project_id: Optional[uuid.UUID] = None,
        project_external_user_id: Optional[uuid.UUID] = None,
    ) -> Dict[str, Any]:
        """Create a NEW file from a string. The SERVER writes the bytes; there is no client upload.

        The create sibling of ``save_text_content`` (which only ever overwrites an existing file),
        for callers that hold text and no upload session: the in-app editor's "new file", and a
        workflow or agent producing a file mid-run.

        Accounting is ``register_uploaded_file``'s, deliberately step-for-step (see invariants 1-3
        in the module docstring) so the two create paths cannot drift into different money
        behaviour: claim the row with a raw ``ON CONFLICT DO NOTHING`` insert, reserve the bytes
        ONLY as the claim's winner, and on a quota breach roll the row back and compensating-delete
        the object we just wrote. The one difference is where the size comes from — the client path
        must read it back from storage because the client is not trusted, while here the server
        encoded the bytes itself and knows it exactly.

        A duplicate display name is auto-suffixed (``report.md`` -> ``report (1).md``) rather than
        rejected, matching the upload path: the content is perfectly good, only the label collides.

        Empty content is allowed, as it is for ``save_text_content``. It is refused on the upload
        path because a zero-byte object there means the upload did not really happen — but a
        server-written empty file is just an empty file.
        """
        display_name = self._validate_display_name(name)

        data = content.encode("utf-8")
        size = len(data)
        if size > MAX_TEXT_CONTENT_BYTES:
            raise FileTooLargeError(
                f"Content is {size} bytes, over the {MAX_TEXT_CONTENT_BYTES}-byte limit for a "
                f"text save.",
                limit=MAX_TEXT_CONTENT_BYTES,
                size=size,
            )

        # Validate the destination BEFORE writing bytes, so a bad folder costs no storage traffic.
        await self._assert_folder_is_live_in_org(organization_id, folder_id)

        cap = await resolve_storage_cap_bytes(self.db, organization_id)

        # Reject-before-upload, exactly as the presign endpoint does: ADVISORY only — the
        # authoritative gate is still the atomic reserve below. Worth the extra read here because,
        # unlike the client-upload path, the server pays for the wasted write itself: without it a
        # doomed 50 MiB write is uploaded in full and then deleted again.
        if cap is not None:
            used = await advisory_used_bytes(self.db, organization_id)
            if used + size > cap:
                raise FileQuotaExceededError(
                    f"The workspace storage limit of {cap / (1024 ** 3):.1f} GB would be exceeded "
                    f"by this file. Delete files or contact the installation operator.",
                    limit=cap,
                    current=used,
                )

        file_id = uuid.uuid4()
        # Deterministic in (file_id, name) — safe precisely because file_id is fresh, so this key
        # cannot collide with an existing object. A REWRITE must never use this builder (it would
        # mint the key it is replacing and delete the bytes it just wrote); that is what
        # build_file_revision_key exists for.
        normalized_key = build_file_storage_key(organization_id, file_id, display_name)
        content_type = self._guess_text_content_type(display_name)
        # `upload` builds the blob client, which is what creates the container when it is missing.
        # Its failure can be ambiguous, so verify durable ownership before compensation.
        try:
            await self.storage.upload(data, normalized_key, content_type=content_type)
        except BaseException:
            await asyncio.shield(
                self._delete_revision_if_uncommitted(
                    organization_id=organization_id,
                    file_id=file_id,
                    revision_key=normalized_key,
                )
            )
            raise

        def _claim(claim_name: str):
            return (
                pg_insert(OrganizationFile.__table__)
                .values(
                    id=file_id,
                    organization_id=uuid.UUID(str(organization_id)),
                    user_id=uuid.UUID(str(user_id)) if user_id else None,
                    folder_id=folder_id,
                    context="files",
                    key=normalized_key,
                    original_name=claim_name,
                    content_type=content_type,
                    size=size,
                    # Set on the CLAIM, not by a later UPDATE. A file that exists
                    # unscoped even briefly is a file the organization's own
                    # listing would show, and an end-user's document is not the
                    # organization's to browse. The table's CHECK requires both
                    # or neither.
                    project_id=project_id,
                    project_external_user_id=project_external_user_id,
                )
                .on_conflict_do_nothing(
                    index_elements=[OrganizationFile.__table__.c.key],
                    index_where=text("deleted_at IS NULL"),
                )
                .returning(OrganizationFile.__table__.c.id)
            )

        claimed_name = display_name
        floor = 1  # smallest suffix THIS request has not tried yet
        try:
            for _ in range(MAX_NAME_DEDUPE_ATTEMPTS):
                try:
                    winner_id = (await self.db.execute(_claim(claimed_name))).scalar_one_or_none()
                    break
                except IntegrityError as e:
                    await self.db.rollback()
                    constraint = _violated_constraint(e)
                    if not _is_unique_violation(e) or (
                        constraint is not None and constraint != FILE_NAME_UNIQUE_INDEX
                    ):
                        raise
                    # Only the LABEL collides. ``floor`` keeps the suffix strictly increasing
                    # within this request so concurrent creates of one name cannot starve the
                    # budget by re-proposing the same number (uncommitted rivals are invisible).
                    claimed_name, used = await self._next_free_name(
                        organization_id, folder_id, display_name, minimum=floor,
                        project_external_user_id=project_external_user_id,
                    )
                    floor = used + 1
            else:
                raise FileValidationError(
                    f"Could not find a free name for '{display_name}' in this folder"
                )
        except BaseException:
            # Nothing claimed the key, so the object we wrote belongs to nobody. Unlike the upload
            # path there is no primary-key-clash exemption to make: ``file_id`` was minted here and
            # is unique, so no pre-existing row can be pointing at these bytes.
            await self.db.rollback()
            await self._compensating_delete(normalized_key)
            raise

        if winner_id is None:
            # Unreachable in practice — a fresh file_id makes the key unique — but the arm is kept
            # so this path stays structurally identical to register_uploaded_file's. Do NOT delete
            # the object here: by definition another live row owns this key.
            await self.db.rollback()
            raise FileServiceError(
                "Storage key is already registered but the owning row could not be read"
            )

        try:
            reserved = await reserve_storage_bytes(self.db, organization_id, size, cap)
        except BaseException:
            await self.db.rollback()
            await self._compensating_delete(normalized_key)
            raise
        if not reserved:
            # QUOTA BREACH — we are the row's owner, so the object is ours to clean up: undo the
            # row, then delete the object OUTSIDE the transaction.
            await self.db.rollback()
            await self._compensating_delete(normalized_key)
            current_used = await advisory_used_bytes(self.db, organization_id)
            raise FileQuotaExceededError(
                f"The workspace storage limit of {(cap or 0) / (1024 ** 3):.1f} GB would be exceeded "
                f"by this file. Delete files or contact the installation operator.",
                limit=cap,
                current=current_used,
            )

        try:
            await self.db.commit()
        except BaseException:
            # The one arm that would otherwise leak. Everything else in this method compensates on
            # failure, but a commit that dies (a reset pooled connection over the cross-region
            # link is not theoretical) rolls back both the row and the reserve while leaving the
            # object we wrote behind — referenced by nothing, counted by nothing, and invisible to
            # the reconciler, which sums rows rather than blobs.
            await asyncio.shield(
                self._delete_revision_if_uncommitted(
                    organization_id=organization_id,
                    file_id=file_id,
                    revision_key=normalized_key,
                )
            )
            raise

        row = await self._get_by_id(organization_id, winner_id)
        if row is None:  # pragma: no cover - defensive
            raise FileServiceError("Created file could not be read back")
        return self._to_dict(row)

    async def append_text_content(
        self,
        *,
        organization_id: str,
        file_id: uuid.UUID,
        content: str,
        expected_content_version: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Append text to an existing file: read the current content, concatenate, save the whole.

        There is no partial write here and there cannot be one — the object store replaces whole
        blobs — so append is read-modify-write over ``save_text_content``, which means it inherits
        that method's accounting-safe versioned-key swap and needs no new reasoning on the storage
        side. It also inherits the read ceiling: appending to a file above ``MAX_TEXT_READ_BYTES``
        is refused, because the current content has to be held in memory to extend it.

        The read is STRICT. Appending is a rewrite of the whole object, so a lossy decode here
        would not merely garble the returned string — it would persist the garbling and delete the
        original bytes. A file that is not UTF-8 text (a PDF, an image) is refused outright rather
        than silently destroyed, and the refusal happens before anything is written or charged.

        Appends use the row's durable content version as a compare-and-swap token. A caller can
        provide an exact expected version; otherwise bounded retries re-read and preserve a
        concurrently committed append instead of silently discarding it.
        """
        for attempt in range(3):
            current, version = await self._read_text_content_and_version(
                organization_id=organization_id, file_id=file_id, lossy=False
            )
            if expected_content_version is not None and version != expected_content_version:
                raise FileContentConflictError(
                    "File content changed before the append could be applied"
                )
            try:
                return await self.save_text_content(
                    organization_id=organization_id,
                    file_id=file_id,
                    content=current + content,
                    expected_content_version=version,
                )
            except FileContentConflictError:
                if expected_content_version is not None or attempt == 2:
                    raise
        raise FileContentConflictError("File append could not be serialized")
