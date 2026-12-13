"""
Chat Message Database Model

Stores individual messages within chat conversations.
Each message belongs to a chat and can be human, system, or AI message.
"""
from sqlalchemy import (
    Column, String, DateTime, ForeignKey, Index, text
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
from datetime import datetime
import uuid

from ..core.database import Base


class ChatMessage(Base):
    """
    Chat Message model for storing individual conversation messages.

    Messages are linked to chats via chat_id foreign key.
    Supports human, system, and AI messages with flexible content structure.

    Message roles:
    - human/user: User messages
    - system: System messages
    - ai/assistant: AI responses (may include workflow, run_id, running_status)
    """
    __tablename__ = "chat_messages"

    # ==================== Primary Key ====================
    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True,
        comment="Message ID"
    )

    # ==================== Foreign Key ====================
    chat_id = Column(
        UUID(as_uuid=True),
        ForeignKey("chats.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="Chat this message belongs to"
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
        - String: "Hello, how are you?"
        - Array of content blocks: [
            {"type": "text", "text": "..."},
            {"type": "image_url", "image_url": {"url": "..."}}
          ]

        System messages:
        - String: "You are a helpful assistant."

        AI messages:
        - Array of content blocks: [
            {"type": "text", "text": "..."},
            {"type": "output", "key": "...", "value": ...},
            {"type": "error", "message": "..."}
          ]
        """
    )

    # ==================== AI Message Metadata (nullable) ====================
    workflow = Column(
        JSONB,
        nullable=True,
        comment="Full workflow schema for AI messages (null for simple LLM)"
    )

    run_id = Column(
        String(36),
        nullable=True,
        index=True,
        comment="Run ID for AI messages (tracks workflow execution)"
    )

    running_status = Column(
        String(20),
        nullable=True,
        index=True,
        comment="AI message status: running, completed, error, cancelled"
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
    chat = relationship("Chat", back_populates="messages")

    # ==================== Indexes ====================
    __table_args__ = (
        # Composite index for fetching chat messages sorted by time
        Index(
            'idx_chat_messages_chat_time',
            'chat_id',
            'created_at',
            'deleted_at',
            postgresql_where=text('deleted_at IS NULL')
        ),

        # Index for finding AI messages by run_id
        Index(
            'idx_chat_messages_run_id',
            'run_id',
            postgresql_where=text('run_id IS NOT NULL')
        ),

        # Index for role-based queries
        Index(
            'idx_chat_messages_role',
            'chat_id',
            'role',
            'deleted_at'
        ),

        {
            'comment': 'Individual chat messages with flexible content structure'
        }
    )

    def __repr__(self):
        return f"<ChatMessage(id={self.id}, chat_id={self.chat_id}, role={self.role})>"
