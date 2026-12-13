"""
Workflow Edit History Model

Stores JSON Patches for each edit version of a workflow.
Enables undo/redo functionality and provides audit trail
for collaborative editing sessions.
"""
from sqlalchemy import (
    Column, DateTime, ForeignKey, Index, Integer, UniqueConstraint
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from datetime import datetime
import uuid

from ..core.database import Base


class WorkflowEditHistory(Base):
    """
    Workflow edit history for tracking all changes made via collaboration.

    Each record stores the JSON Patches applied to reach a specific version.
    This enables:
    - Undo/redo functionality
    - Audit trail of who changed what
    - Conflict resolution history
    """
    __tablename__ = "workflow_edit_history"

    # ==================== Primary Key ====================
    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    # ==================== References ====================
    workflow_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workflows.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=False
    )  # User who made this edit

    # ==================== Version Tracking ====================
    edit_version = Column(
        Integer,
        nullable=False
    )  # Sequential version number for this workflow

    # ==================== Patch Data ====================
    patches = Column(
        JSONB,
        nullable=False
    )  # JSON Patch array (RFC 6902)

    # ==================== Timestamps ====================
    created_at = Column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False
    )

    # ==================== Table Constraints & Indexes ====================
    __table_args__ = (
        # Unique constraint for workflow + version
        UniqueConstraint(
            'workflow_id', 'edit_version',
            name='uq_workflow_edit_version'
        ),

        # Index for version lookup (descending for latest first)
        Index(
            'idx_edit_history_workflow_version',
            'workflow_id', 'edit_version',
            info={
                'priority': 'P0',
                'impact': 'Fast version lookup for undo/redo',
                'usage': 'Collaborative editing, history retrieval'
            }
        ),
    )

    def __repr__(self):
        return (f"<WorkflowEditHistory(workflow_id={self.workflow_id}, "
                f"version={self.edit_version}, user_id={self.user_id})>")
