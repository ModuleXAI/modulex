"""
Composer Chat Database Model

Stores composer conversation sessions for AI-assisted workflow building.
Each composer chat is linked to a specific workflow being edited.
"""
from sqlalchemy import (
    Column, String, DateTime, ForeignKey, Index, text, Boolean
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship, backref
from datetime import datetime
import uuid

from ..core.database import Base


class ComposerChat(Base):
    """
    Composer Chat model for workflow building sessions.

    Each composer chat:
    - Links to a specific workflow being edited (workflow_id)
    - Uses the chat ID as LangGraph's thread_id for checkpoint compatibility
    - Stores a snapshot of workflow_schema before edits for revert capability
    - Tracks the currently running composer execution

    Key differences from regular Chat:
    - workflow_id: Links to specific workflow being edited
    - current_workflow_snapshot: Stores pre-edit state for revert
    - Specialized for workflow builder context
    """
    __tablename__ = "composer_chats"

    # ==================== Primary Key & Thread ====================
    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
        comment="Composer chat ID, also used as LangGraph thread_id"
    )

    # ==================== Ownership ====================
    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="Organization that owns this composer session"
    )

    creator_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="User who created this composer session"
    )

    # ==================== Focused Workflow (Track B) ====================
    # NULL = unfocused (org-scoped chat with no default workflow context).
    # Set/cleared via PATCH /composer/chat/{id}/focus. Per-workflow
    # snapshots live in composer_chat_workflows (see ComposerChatWorkflow).
    # FK uses ON DELETE SET NULL so deleting a workflow just unfocuses
    # any chats that pointed at it, instead of cascading-deleting them.
    workflow_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workflows.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="Focused workflow for this composer session (NULL = unfocused)"
    )

    # ==================== Surface Kind ====================
    # 'composer'  = workflow-builder chat (default; existing rows backfill here).
    # 'assistant' = agentic standard chat (no workflow access; direct
    #               integration-tool execution + knowledge Q&A). Both share this
    #               table to reuse HITL/resume/OAuth-auto-resume/streaming. List
    #               and lookup queries filter by kind so the surfaces don't mix.
    kind = Column(
        String(20),
        nullable=False,
        default="composer",
        server_default=text("'composer'"),
        index=True,
        comment="Chat surface: 'composer' (workflow builder) or 'assistant' (standard chat)"
    )

    # ==================== Chat Metadata ====================
    title = Column(
        String(255),
        nullable=False,
        default="Workflow Composer",
        comment="Composer session title"
    )

    # ==================== Running State ====================
    running_id = Column(
        String(36),
        nullable=True,
        index=True,
        comment="Current active run_id (null when idle, set when composer is executing)"
    )

    # ==================== Pending Changes State ====================
    has_pending_changes = Column(
        Boolean,
        nullable=False,
        default=False,
        server_default=text("FALSE"),
        comment="True if workflow has unsaved changes from composer (needs save/revert)"
    )

    # ==================== Timestamps ====================
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
        index=True,
        comment="Composer session creation time"
    )

    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
        onupdate=datetime.now,
        index=True,
        comment="Last message or update time"
    )

    deleted_at = Column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
        comment="Soft delete timestamp (null = active, set = deleted)"
    )

    # ==================== Relationships ====================
    organization = relationship("Organization", backref="composer_chats")
    creator = relationship("User", backref="composer_chats")
    workflow = relationship("Workflow", backref=backref("composer_chats", passive_deletes=True))
    messages = relationship(
        "ComposerChatMessage",
        back_populates="composer_chat",
        cascade="all, delete-orphan",
        order_by="ComposerChatMessage.created_at"
    )

    # ==================== Indexes ====================
    __table_args__ = (
        # Composite index for workflow's composer sessions
        Index(
            'idx_composer_chats_workflow',
            'workflow_id',
            'deleted_at',
            postgresql_where=text('deleted_at IS NULL')
        ),

        # Composite index for org's active composer sessions
        Index(
            'idx_composer_chats_org_active',
            'organization_id',
            'deleted_at',
            'updated_at',
            postgresql_where=text('deleted_at IS NULL')
        ),

        # Index for finding composer chat by running_id
        Index(
            'idx_composer_chats_running',
            'running_id',
            postgresql_where=text('running_id IS NOT NULL')
        ),

        # Index for creator's composer sessions
        Index(
            'idx_composer_chats_creator',
            'creator_id',
            'deleted_at',
            postgresql_where=text('deleted_at IS NULL')
        ),

        # User-scoped chat list (GET /composer/chats): WHERE creator_id
        # ORDER BY updated_at DESC. Without this the list scans the global
        # updated_at index and filters creator_id — so a user's list slows
        # down with OTHER users' activity in the org. (creator_id, updated_at)
        # makes it an O(page) scan. Supersedes idx_composer_chats_creator.
        Index(
            'idx_composer_chats_creator_updated',
            'creator_id',
            'updated_at',
            postgresql_where=text('deleted_at IS NULL')
        ),

        # Kind-scoped user chat list (GET /composer/chats and /assistant/chats
        # filter by kind so the two surfaces don't mix). Declared on the model
        # so sync_missing_indexes manages it; the add_composer_chats_kind
        # migration also creates it for pre-existing DBs.
        Index(
            'idx_composer_chats_creator_kind_updated',
            'creator_id',
            'kind',
            'updated_at',
            postgresql_where=text('deleted_at IS NULL')
        ),

        {
            'comment': 'Composer chat sessions for AI-assisted workflow building'
        }
    )

    def __repr__(self):
        return f"<ComposerChat(id={self.id}, workflow_id={self.workflow_id}, title={self.title})>"
