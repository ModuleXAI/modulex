"""
Composer Chat Workflow Snapshot Model (Track B).

Per-(composer_chat, workflow) snapshot map. Replaces the single
composer_chats.current_workflow_snapshot column. Holds one row per
unique workflow the composer has interacted with inside a given chat:
- Focused workflow (composer_chats.workflow_id)
- Referenced workflows (Track C citations like @workflow:NAME)

Both write paths share this upsert primitive.

Refs: MODULEX_COMPOSER_INDEPENDENCE_PLAN.md PR-1
"""
from sqlalchemy import (
    Column, DateTime, ForeignKey, Index, PrimaryKeyConstraint, text
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship

from ..core.database import Base


class ComposerChatWorkflow(Base):
    """Composite (chat_id, workflow_id) row carrying the workflow snapshot."""

    __tablename__ = "composer_chat_workflows"

    chat_id = Column(
        UUID(as_uuid=True),
        ForeignKey("composer_chats.id", ondelete="CASCADE"),
        nullable=False,
        comment="Composer chat that touched this workflow",
    )

    workflow_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workflows.id", ondelete="CASCADE"),
        nullable=False,
        comment="Workflow whose snapshot is stored here",
    )

    snapshot = Column(
        JSONB,
        nullable=False,
        comment="Latest workflow schema snapshot for revert + context",
    )

    last_accessed_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
        comment="Last time composer read or wrote this workflow in this chat",
    )

    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
        comment="When this (chat, workflow) pair was first touched",
    )

    chat = relationship(
        "ComposerChat",
        backref="workflow_snapshots",
    )
    workflow = relationship("Workflow")

    __table_args__ = (
        PrimaryKeyConstraint("chat_id", "workflow_id"),
        Index(
            "idx_composer_chat_workflows_workflow_id",
            "workflow_id",
        ),
        Index(
            "idx_composer_chat_workflows_last_accessed",
            "chat_id",
            "last_accessed_at",
        ),
        {
            "comment": "Per-(chat, workflow) snapshot map for composer Track B"
        },
    )

    def __repr__(self):
        return (
            f"<ComposerChatWorkflow(chat={self.chat_id}, "
            f"workflow={self.workflow_id})>"
        )
