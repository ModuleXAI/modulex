"""
Composer Chat Message Database Model

Stores individual messages within composer conversations.
Each message belongs to a composer chat and includes extended thinking and workflow change tracking.
"""
from sqlalchemy import (
    Column, String, DateTime, ForeignKey, Index, text
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
from datetime import datetime
import uuid

from ..core.database import Base


class ComposerChatMessage(Base):
    """
    Composer Chat Message model for workflow building conversations.

    Extends regular ChatMessage with:
    - thinking: Stores AI reasoning/thinking process (extended thinking)
    - workflow_changes: Tracks changes made to workflow schema

    Message roles:
    - human/user: User messages
    - system: System messages
    - ai/assistant: AI responses with thinking and workflow changes
    """
    __tablename__ = "composer_chat_messages"

    # ==================== Primary Key ====================
    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
        comment="Message ID"
    )

    # ==================== Foreign Key ====================
    composer_chat_id = Column(
        UUID(as_uuid=True),
        ForeignKey("composer_chats.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="Composer chat this message belongs to"
    )

    # ==================== Message Content ====================
    role = Column(
        String(20),
        nullable=False,
        index=True,
        comment="Message role: human, user, system, ai, assistant"
    )

    content = Column(
        JSONB,
        nullable=False,
        comment="""
        Message content (flexible structure):

        Human/User messages:
        - Array of content blocks: [
            {"type": "text", "text": "..."},
            {"type": "image_url", "image_url": {"url": "..."}}
          ]

        System messages:
        - Array: [{"type": "text", "text": "..."}]

        AI messages:
        - Array of content blocks: [
            {"type": "text", "text": "..."},
            {"type": "metadata", "data": {...}},
            {"type": "tool_call", "tool": "...", "input": {...}},
            {"type": "tool_result", "tool": "...", "output": {...}}
          ]
        """
    )

    # ==================== Extended Thinking (AI reasoning) ====================
    thinking = Column(
        JSONB,
        nullable=True,
        comment="""
        AI reasoning/thinking process:
        {
            "summary": "Brief summary of thinking",
            "steps": ["step1", "step2", ...],
            "considerations": ["consideration1", ...],
            "alternatives_considered": [...],
            "start_time": "ISO8601",
            "end_time": "ISO8601"
        }
        """
    )

    # ==================== Workflow Changes Tracking ====================
    workflow_changes = Column(
        JSONB,
        nullable=True,
        comment="""
        Changes made to workflow in this message:
        {
            "type": "applied|pending|reverted|error",
            "changes_made": ["Added node: x", "Removed edge: y -> z", ...],
            "has_pending_changes": true,
            "error": "Error message if type is error"
        }
        """
    )

    # ==================== Execution Tracking ====================
    run_id = Column(
        String(36),
        nullable=True,
        index=True,
        comment="Run ID for AI messages (tracks composer execution)"
    )

    running_status = Column(
        String(20),
        nullable=True,
        index=True,
        comment="AI message status: running, completed, error, cancelled, interrupted"
    )

    # ==================== Timestamps ====================
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
        index=True,
        comment="Message creation time"
    )

    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("CURRENT_TIMESTAMP"),
        onupdate=datetime.now,
        comment="Message last update time"
    )

    deleted_at = Column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
        comment="Soft delete timestamp (null = active, set = deleted)"
    )

    # ==================== Relationships ====================
    composer_chat = relationship("ComposerChat", back_populates="messages")

    # ==================== Indexes ====================
    __table_args__ = (
        # Composite index for fetching chat messages sorted by time
        Index(
            'idx_composer_messages_chat_time',
            'composer_chat_id',
            'created_at',
            'deleted_at',
            postgresql_where=text('deleted_at IS NULL')
        ),

        # Index for finding AI messages by run_id
        Index(
            'idx_composer_messages_run_id',
            'run_id',
            postgresql_where=text('run_id IS NOT NULL')
        ),

        # Index for role-based queries
        Index(
            'idx_composer_messages_role',
            'composer_chat_id',
            'role',
            'deleted_at'
        ),

        # Index for messages with workflow changes
        Index(
            'idx_composer_messages_workflow_changes',
            'composer_chat_id',
            postgresql_where=text("workflow_changes IS NOT NULL")
        ),

        {
            'comment': 'Composer chat messages with extended thinking and workflow change tracking'
        }
    )

    def __repr__(self):
        return f"<ComposerChatMessage(id={self.id}, chat_id={self.composer_chat_id}, role={self.role})>"
