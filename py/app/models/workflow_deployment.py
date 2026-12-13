"""
Workflow Deployment Database Model

Stores immutable snapshots of workflows when they are deployed.
Each deployment captures the complete workflow state at deploy time.

When a workflow has a live_deployment_id, execution uses the deployment's
schema instead of the current workflow schema.
"""
from sqlalchemy import (
    Column, String, DateTime, Text, ForeignKey, Index, UniqueConstraint
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from datetime import datetime
import uuid

from ..core.database import Base


class WorkflowDeployment(Base):
    """
    Workflow Deployment model for storing versioned workflow snapshots.

    Deployments are immutable snapshots of a workflow at deploy time.
    When workflow.live_deployment_id is set, execution uses the deployment's
    schema instead of the current workflow schema.
    """
    __tablename__ = "workflow_deployments"

    # ==================== Primary Key ====================
    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )

    # ==================== Ownership & References ====================
    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    workflow_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workflows.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    deployed_by = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,  # Nullable - deployment persists even if user is deleted
        index=True
    )

    # ==================== Snapshot Data (copied from workflow at deploy time) ====================
    workflow_schema = Column(
        JSONB,
        nullable=False
    )  # Complete WorkflowDefinition as JSON (immutable snapshot)

    name = Column(
        String(255),
        nullable=False
    )  # Workflow name at deploy time

    description = Column(
        Text,
        nullable=True
    )  # Workflow description at deploy time

    version = Column(
        String(20),
        nullable=False,
        default="1.0.0"
    )  # Workflow version at deploy time

    input = Column(
        JSONB,
        nullable=False,
        default=dict
    )  # Default input parameters at deploy time

    config = Column(
        JSONB,
        nullable=False,
        default=dict
    )  # Execution config at deploy time

    # ==================== Deployment Metadata ====================
    deployment_note = Column(
        Text,
        nullable=True
    )  # Optional note describing this deployment (e.g., "Bug fix for edge case")

    schema_image_url = Column(
        Text,
        nullable=True
    )  # URL of the workflow schema visual snapshot (generated via React Flow)

    # ==================== Timestamps ====================
    created_at = Column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False,
        index=True
    )

    # ==================== Table Constraints & Indexes ====================
    __table_args__ = (
        UniqueConstraint(
            'id', 'workflow_id', 'organization_id',
            name='uq_workflow_deployments_id_workflow_org_constraint'
        ),
        # Primary index: List deployments for a workflow (newest first)
        Index(
            'idx_deployments_workflow_created',
            'workflow_id', 'created_at',
            info={
                'priority': 'P0',
                'impact': 'Fast deployment listing per workflow',
                'usage': 'Deployment history page, rollback selection'
            }
        ),

        # Secondary index: Organization-level queries
        Index(
            'idx_deployments_org',
            'organization_id',
            info={
                'priority': 'P1',
                'impact': 'Fast organization-level deployment queries',
                'usage': 'Audit logs, organization deployment stats'
            }
        ),
    )

    def __repr__(self):
        return (f"<WorkflowDeployment(id={self.id}, workflow_id={self.workflow_id}, "
                f"name='{self.name}', version='{self.version}')>")
