"""The registration behind a `webhook_trigger`: a URL somebody outside can call.

Two secrets live here and neither belongs in the workflow document. A document is readable by every
collaborator, survives in edit history, and leaves in every export — so a URL token stored there is
a URL anyone who has ever opened the workflow can still call after they lose access, and a signing
secret stored there is not a secret.

The token IS the authentication for an unauthenticated endpoint, so it is generated server-side at
deploy, is long enough not to be guessed, and can be revoked by deactivating this row without
touching the workflow. The signing secret is separate and encrypted, because a token that leaks
from a browser history should not also let the finder forge signed calls.
"""
from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID

from ..core.database import Base

# 32 random bytes, url-safe — about 256 bits. This is the only thing between the public internet
# and a run, and we have absorbed ~26K hostile requests in a single incident before, so it is sized
# to be unenumerable rather than merely unique.
TOKEN_BYTES = 32
SECRET_BYTES = 32


def new_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def new_secret() -> str:
    return secrets.token_hex(SECRET_BYTES)


class WorkflowWebhookTrigger(Base):
    """One callable URL, belonging to one trigger node on one workflow."""

    __tablename__ = "workflow_webhook_triggers"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    workflow_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workflows.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Which trigger node minted it. The reconcile matches on this, which is what stops a redeploy
    # issuing a new URL and silently breaking every caller holding the old one.
    trigger_node_id = Column(String(64), nullable=False)

    # The URL segment. Unique across every organization because it is looked up BEFORE any tenant
    # is known — there is nothing to scope the lookup by until this resolves.
    token = Column(String(128), nullable=False, unique=True, index=True)

    # Encrypted with the master key rather than an org/credential key: it is minted by us, not
    # supplied by a tenant, and the verifying code has no credential context to derive from.
    secret_encrypted = Column(Text, nullable=False)

    # Revocation. Deactivated rather than deleted so a token can never be re-issued to a different
    # workflow, and so the call history survives the trigger being removed from the canvas.
    is_active = Column(Boolean, nullable=False, default=True)

    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    last_called_at = Column(DateTime(timezone=True), nullable=True)
    call_count = Column(Integer, nullable=False, default=0)
    # Counted separately from calls: a webhook that is being probed looks identical to one that is
    # working, unless the rejections are visible on their own.
    rejected_count = Column(Integer, nullable=False, default=0)

    __table_args__ = (
        UniqueConstraint(
            "workflow_id", "trigger_node_id", name="uq_workflow_webhook_trigger_node"
        ),
        Index("ix_workflow_webhook_active_token", "token", "is_active"),
    )

    def touch(self, *, accepted: bool) -> None:
        if accepted:
            self.call_count = (self.call_count or 0) + 1
            self.last_called_at = datetime.now(timezone.utc)
        else:
            self.rejected_count = (self.rejected_count or 0) + 1
