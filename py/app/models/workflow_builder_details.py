"""
Workflow Builder Details Model

Stores metadata about workflow node types (functions, transformers) for frontend.
This table is auto-populated from code on every deployment.
"""

from datetime import datetime
from sqlalchemy import Column, String, DateTime, UniqueConstraint, Index, text
from sqlalchemy.dialects.postgresql import UUID as PG_UUID, JSONB

from ..core.database import Base


class WorkflowBuilderDetail(Base):
    """
    Workflow builder node metadata.

    Stores information about available functions and transformer operations
    for the workflow builder UI. Auto-synced from code on every deployment.

    node_type values:
    - "function": Functions from py/app/services/functions/
    - "transformer": Transformer operations from TransformOperationType enum
    """
    __tablename__ = "workflow_builder_details"

    id = Column(PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"))

    # Node classification
    node_type = Column(String(50), nullable=False, index=True)  # "function" or "transformer"
    name = Column(String(100), nullable=False)  # Unique identifier within node_type
    display_name = Column(String(200), nullable=False)
    description = Column(String(1000), nullable=True)
    category = Column(String(100), nullable=False, index=True)  # For grouping in UI

    # Parameter definitions for UI rendering
    # Format: [{"name": "url", "type": "string", "required": true, "description": "...", ...}]
    parameters = Column(JSONB, nullable=True)

    # Example configurations
    # Format: {"basic": {...}, "advanced": {...}}
    examples = Column(JSONB, nullable=True)

    # Additional info (input_type, output_type, etc.)
    # Format: {"supports_array": true, "input_type": "object", "output_type": "object", ...}
    extra_info = Column(JSONB, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        # Unique constraint: node_type + name combination must be unique
        UniqueConstraint("node_type", "name", name="uq_workflow_builder_node_type_name"),
        # Index for common queries
        Index("idx_workflow_builder_type_category", "node_type", "category"),
    )
