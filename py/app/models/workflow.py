"""
Workflow Database Model

Clean database model for storing user-created workflows.
Workflows belong to organizations and can be created by users.
"""
from sqlalchemy import (
    Column, String, DateTime, Boolean, Text, ForeignKey,
    Index, CheckConstraint, UniqueConstraint, text, Integer
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
from datetime import datetime
import uuid

from ..core.database import Base


class Workflow(Base):
    """
    Workflow model for storing user-created workflows.

    Workflows are organization assets that persist even if the creator leaves.
    The workflow_schema contains the complete WorkflowDefinition (metadata, nodes, edges, etc.)
    while top-level columns are denormalized for fast querying.
    """
    __tablename__ = "workflows"

    # ==================== Primary Key ====================
    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )

    # ==================== Ownership ====================
    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    creator_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,  # Nullable - workflow persists even if user is deleted
        index=True
    )

    # ==================== Denormalized Metadata (for fast queries) ====================
    name = Column(
        String(255),
        nullable=False,
        index=True
    )  # Denormalized from workflow_schema.metadata.name

    description = Column(
        Text,
        nullable=True
    )  # Denormalized from workflow_schema.metadata.description

    version = Column(
        String(20),
        nullable=False,
        default="1.0.0"
    )  # Denormalized from workflow_schema.metadata.version

    tags = Column(
        JSONB,
        nullable=False,
        default=list
    )  # Denormalized from workflow_schema.metadata.tags for fast filtering

    # ==================== Categorization & Status ====================
    category = Column(
        String(50),
        nullable=True,
        index=True
    )  # Category for organization (e.g., "research", "support", "sales")

    status = Column(
        String(20),
        nullable=False,
        default="draft",
        index=True
    )  # Workflow status: draft, active, archived

    visibility = Column(
        String(20),
        nullable=False,
        default="organization",
        index=True
    )  # Effective access is org-level; enum kept: private, organization, public, system

    # ==================== Workflow Data (JSONB) ====================
    workflow_schema = Column(
        JSONB,
        nullable=False
    )  # Complete WorkflowDefinition as JSON (includes metadata, config, nodes, edges, etc.)

    input = Column(
        JSONB,
        nullable=False,
        default=dict
    )  # Default input parameters for workflow execution

    config = Column(
        JSONB,
        nullable=False,
        default=dict
    )  # Default execution config (recursion_limit, etc. - no thread_id)

    # ==================== Timestamps ====================
    created_at = Column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False,
        index=True
    )

    updated_at = Column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False
    )

    # ==================== Collaborative Editing ====================
    edit_version = Column(
        Integer,
        nullable=False,
        default=0
    )  # Increments with each edit via WebSocket collaboration

    last_edited_by = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True
    )  # Reference to user who last edited via collaboration

    last_edited_at = Column(
        DateTime(timezone=True),
        nullable=True
    )  # Timestamp of last collaborative edit

    # ==================== Deployment ====================
    live_deployment_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workflow_deployments.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )  # Current live deployment. If set, /run uses deployment's schema instead of workflow's

    # ==================== Relationships ====================
    # Uncomment when Organization model has workflows relationship
    # organization = relationship("Organization", back_populates="workflows")
    # creator = relationship("User", back_populates="workflows")

    # ==================== Table Constraints & Indexes ====================
    __table_args__ = (
        UniqueConstraint('id', 'organization_id', name='uq_workflows_id_org_constraint'),
        # Status constraint - only allow specific values
        CheckConstraint(
            "status IN ('draft', 'active', 'archived')",
            name='check_workflow_status'
        ),

        # Visibility constraint - only allow specific values
        CheckConstraint(
            "visibility IN ('private', 'organization', 'public', 'system')",
            name='check_workflow_visibility'
        ),

        # Composite index for organization workflow listing
        Index(
            'idx_workflows_org_status',
            'organization_id', 'status',
            info={
                'priority': 'P0',
                'impact': 'Fast workflow listing per organization',
                'usage': 'Main workflow list page'
            }
        ),

        # Index for creator's workflows
        Index(
            'idx_workflows_creator_status',
            'creator_id', 'status',
            postgresql_where=text("creator_id IS NOT NULL"),
            info={
                'priority': 'P1',
                'impact': 'Fast user workflow queries',
                'usage': 'User dashboard, my workflows page'
            }
        ),

        # Index for category-based filtering
        Index(
            'idx_workflows_category_visibility',
            'category', 'visibility', 'status',
            postgresql_where=text("category IS NOT NULL"),
            info={
                'priority': 'P2',
                'impact': 'Fast category-based workflow discovery',
                'usage': 'Workflow marketplace, category browsing'
            }
        ),

        # Full-text search index on name and description
        Index(
            'idx_workflows_search',
            text("to_tsvector('english', name || ' ' || COALESCE(description, ''))"),
            postgresql_using='gin',
            info={
                'priority': 'P1',
                'impact': 'Fast full-text search on workflow name and description',
                'usage': 'Workflow search functionality'
            }
        ),

        # GIN index for tags array search
        Index(
            'idx_workflows_tags',
            'tags',
            postgresql_using='gin',
            info={
                'priority': 'P2',
                'impact': 'Fast tag-based filtering',
                'usage': 'Filter workflows by tags'
            }
        ),
    )

    def __repr__(self):
        return (f"<Workflow(id={self.id}, name='{self.name}', "
                f"status='{self.status}')>")
