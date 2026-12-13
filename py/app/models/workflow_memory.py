"""Key/value state that outlives a single workflow run.

Every other thing a workflow touches is scoped to its run: state goes in, state comes out, and the
state dict is the run's whole world. This table is the first store whose contents a LATER run can
read, which is what makes "have I already processed this?" answerable at all.

Isolation is app-layer only, as it is everywhere here — there is no row-level security and the
application connects to Postgres as superuser. So the organization id is part of the primary
lookup, and callers take it from the RUN rather than from node configuration: a key is
author-controlled input, and it must never be able to select which tenant's row is read.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from ..core.database import Base

# An unbounded per-organization store is a cost and an abuse surface — a loop writing one entry per
# iteration would fill a shared database. Enforced on write in the service, where the count is
# already being taken.
MAX_ENTRIES_PER_ORGANIZATION = 10_000

# Enough for a URL, a content hash, or a composite id, and short enough to stay indexable.
MAX_KEY_LENGTH = 512


class WorkflowMemory(Base):
    """One entry in the cross-run store."""

    __tablename__ = "workflow_memory"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # NULL means the entry is organization-scoped and shared by every workflow. A workflow-scoped
    # entry names its workflow, and the two never collide because the uniqueness constraint below
    # covers the scope column as well.
    #
    # Deliberately NOT a foreign key with CASCADE alone: the constraint is what guarantees a
    # deleted workflow cannot leave readable entries behind, and organization-scoped rows must
    # survive that deletion, so the nullability carries meaning the FK cannot.
    workflow_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workflows.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    scope = Column(String(16), nullable=False, default="workflow")
    key = Column(String(MAX_KEY_LENGTH), nullable=False)

    # JSONB rather than text: a workflow stores structured values, and reading one back as a string
    # would force every consumer to parse it and disagree about how.
    value = Column(JSONB, nullable=True)

    # Absolute, not a duration: a TTL stored as seconds would need the write time to be
    # interpretable, and every reader would have to recompute the same expiry.
    expires_at = Column(DateTime(timezone=True), nullable=True, index=True)

    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    # How many times `claim` found this key already taken. The only cheap signal that a dedup key
    # is doing its job rather than never colliding because it is built wrong.
    hit_count = Column(Integer, nullable=False, default=0)

    __table_args__ = (
        # A named UNIQUE CONSTRAINT, not a unique index: `ON CONFLICT ON CONSTRAINT` — which the
        # atomic claim depends on — resolves only against a real constraint, and fails at run time
        # against an index of the same name.
        #
        # `workflow_id` is nullable and Postgres treats NULLs as distinct in a unique constraint,
        # so organization-scoped rows would not be deduplicated by this alone. The partial indexes
        # below close that, one per scope.
        UniqueConstraint(
            "organization_id", "workflow_id", "key", name="uq_workflow_memory_entry"
        ),
        Index(
            "uq_workflow_memory_org_scoped",
            "organization_id",
            "key",
            unique=True,
            postgresql_where=Column("workflow_id").is_(None),
        ),
        Index("ix_workflow_memory_lookup", "organization_id", "workflow_id", "key"),
    )

    def is_expired(self, now: datetime | None = None) -> bool:
        if self.expires_at is None:
            return False
        return self.expires_at <= (now or datetime.now(timezone.utc))
