"""Per-workspace files, folders and short-lived uploads."""
from sqlalchemy import (
    Column, String, DateTime, BigInteger, Integer, ForeignKey,
    CheckConstraint, Index, text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from datetime import datetime, timezone
import uuid

from ..core.database import Base


def _utcnow() -> datetime:
    """Timezone-AWARE UTC now.

    These columns are TIMESTAMPTZ on purpose: the retention sweep compares ``deleted_at`` against a
    tz-aware cutoff, and mixing a naive stored value with an aware bound raises
    "can't compare offset-naive and offset-aware datetimes" (a known bug class in this codebase).
    """
    return datetime.now(timezone.utc)

# Allowed storage contexts for the Files product. Only the durable, billed `files` context ships in
# Phase 2; the column + check exist so later contexts (e.g. chat attachments) can be added by migration.
ORG_FILE_CONTEXTS = ("files",)


class PendingUpload(Base):
    """Only unregistered writes are eligible for expiry."""
    __tablename__ = "pending_uploads"

    bucket = Column(String(16), primary_key=True)
    object_key = Column(String(1024), primary_key=True)
    organization_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    size = Column(BigInteger, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)


class OrganizationFileFolder(Base):
    """A folder in the org's Files tree (self-referential; paths materialized on read)."""
    __tablename__ = "organization_file_folders"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    name = Column(String(255), nullable=False)
    # Uploader/creator — the file is ORG-owned, so deleting the user nulls the actor, not the row.
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    parent_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organization_file_folders.id", ondelete="SET NULL"),
        nullable=True,
    )
    sort_order = Column(Integer, nullable=False, default=0, server_default="0")
    deleted_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        Index("idx_org_file_folders_org", "organization_id"),
        Index("idx_org_file_folders_parent", "parent_id"),
        # Active sibling-name uniqueness (coalesce over nullable parent_id) is created in the migration.
    )


class OrganizationFile(Base):
    """A durable workspace file with metadata, size and a soft deletion timestamp."""
    __tablename__ = "organization_files"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Uploading actor (org owns the file); deleting the user nulls the actor, keeps the row.
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    folder_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organization_file_folders.id", ondelete="SET NULL"),
        nullable=True,
    )
    context = Column(String(50), nullable=False, default="files", server_default="files")
    key = Column(String(1024), nullable=False)  # blob object key; NOT globally unique (soft-delete reuse)
    original_name = Column(String(500), nullable=False)  # display name
    content_type = Column(String(255), nullable=True)
    size = Column(BigInteger, nullable=False)  # bytes (authoritative, from get_blob_properties at register)
    content_version = Column(
        BigInteger, nullable=False, default=1, server_default="1"
    )
    # Project scope. Both NULL for an ordinary organization file; both set for a
    # file belonging to ONE external end-user of ONE project.
    #
    # Real columns rather than a folder convention, deliberately. Folders are a
    # tree whose parent_id and folder_id are both ON DELETE SET NULL, so deleting
    # a parent folder promotes its children to the root — an ordinary admin
    # action that would silently move an end-user's private files into the
    # organization's general file area. A boundary must not be something an
    # unrelated mechanism can edit.
    project_id = Column(UUID(as_uuid=True), nullable=True)
    project_external_user_id = Column(UUID(as_uuid=True), nullable=True)
    deleted_at = Column(DateTime(timezone=True), nullable=True)  # non-null => soft-deleted
    uploaded_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        CheckConstraint(
            "context IN ('files')",
            name="chk_org_file_context",
        ),
        CheckConstraint(
            "content_version >= 1",
            name="chk_org_file_content_version",
        ),
        # One live row per storage key (soft-deleted rows don't block re-register of the same key).
        Index(
            "uq_org_files_key_active",
            "key",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("idx_org_files_org", "organization_id"),
        Index("idx_org_files_folder", "folder_id"),
        Index("idx_org_files_context", "context"),
        Index("idx_org_files_deleted_at", "deleted_at"),
        # Active (org, folder, name) uniqueness (coalesce over nullable folder_id) is created in the
        # migration, since it is an expression index.
    )
