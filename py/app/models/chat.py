"""
Chat Database Model

Clean database model for storing chat conversations with LangGraph integration.
Chats are thread-based conversations that can include LLM responses and workflow executions.
"""
from sqlalchemy import (
    Column, String, DateTime, Boolean, ForeignKey, Integer,
    Index, text
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
from datetime import datetime, timezone
import uuid

from ..core.database import Base


class Chat(Base):
    """
    Chat model for storing conversation history.

    Each chat is a conversation thread that:
    - Uses the chat ID as LangGraph's thread_id for checkpoint compatibility
    - Stores messages in a flexible JSONB array (human, system, AI messages)
    - Tracks the currently running workflow/LLM execution
    - Supports soft deletion and organization-level visibility

    AI messages include:
    - Workflow schema (for complex workflows)
    - Run status tracking (running/completed/error/cancelled)
    - Dynamic content array (text, outputs, errors, etc.)
    """
    __tablename__ = "chats"

    # ==================== Primary Key & Thread ====================
    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
        comment="Chat ID, also used as LangGraph thread_id"
    )

    # ==================== Ownership & Permissions ====================
    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="Organization that owns this chat"
    )

    creator_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,  # Nullable - chat persists even if user is deleted
        index=True,
        comment="User who created this chat"
    )

    is_private = Column(
        Boolean,
        nullable=False,
        default=False,
        index=True,
        comment="If true, only creator can view. If false, all org members can view."
    )

    # ==================== Chat Metadata ====================
    title = Column(
        String(255),
        nullable=False,
        comment="Chat title (auto-generated from first message or custom)"
    )

    # ==================== User-Specific Folders ====================
    custom_folders = Column(
        JSONB,
        nullable=False,
        default=[],
        server_default=text("'[]'::jsonb"),
        comment='User-specific folder assignments: [{"user_id": "uuid", "folder": "folder_name"}]. Default folder: "chats"'
    )

    # ==================== Running State ====================
    running_id = Column(
        String(36),  # UUID as string
        nullable=True,
        index=True,
        comment="Current active run_id (null when idle, set when workflow/LLM is executing)"
    )

    # ==================== Timestamps ====================
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
        index=True,
        comment="Chat creation time"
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
    organization = relationship("Organization", back_populates="chats")
    creator = relationship("User", back_populates="chats")
    messages = relationship(
        "ChatMessage",
        back_populates="chat",
        cascade="all, delete-orphan",
        order_by="ChatMessage.created_at"  # Always ordered oldest to newest
    )

    # ==================== Indexes ====================
    __table_args__ = (
        # Composite index for common query: org chats excluding deleted
        Index(
            'idx_chats_org_active',
            'organization_id',
            'deleted_at',
            'updated_at',
            postgresql_where=text('deleted_at IS NULL')
        ),

        # Index for user's private chats
        Index(
            'idx_chats_creator_private',
            'creator_id',
            'is_private',
            'deleted_at',
            postgresql_where=text('is_private = true AND deleted_at IS NULL')
        ),

        # Index for finding chat by running_id
        Index(
            'idx_chats_running',
            'running_id',
            postgresql_where=text('running_id IS NOT NULL')
        ),

        # GIN index for custom_folders JSONB queries
        Index(
            'idx_chats_custom_folders',
            'custom_folders',
            postgresql_using='gin'
        ),

        {
            'comment': 'Chat conversations with LangGraph thread integration'
        }
    )

    def __repr__(self):
        return f"<Chat(id={self.id}, title={self.title}, org={self.organization_id})>"
