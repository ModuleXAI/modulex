"""
Integration Catalog Model

This model stores integration metadata loaded from JSON schemas.
The table is refreshed on every deployment to ensure consistency.
"""
from sqlalchemy import (
    Column, String, Text, DateTime, Index, Boolean
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.sql import func
from sqlalchemy import text
from ..core.database import Base


class IntegrationCatalog(Base):
    """
    Integration catalog synced from JSON schemas on startup.

    This table is TRUNCATED and reloaded on every deployment to ensure:
    - Consistency between code (JSON) and database
    - No stale data from previous versions
    - Fresh metadata for all integrations

    Note: This is NOT user data - it's system catalog data.
    Uses UUID for consistency with other tables and API security.
    """
    __tablename__ = "integration_catalog"

    id = Column(PG_UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()"), index=True)

    # Basic metadata
    name = Column(String(255), unique=True, nullable=False, index=True)
    display_name = Column(String(255), nullable=False)
    description = Column(Text, nullable=False)
    integration_type = Column(String(50), nullable=False, index=True)  # 'tool' or 'llm_provider'

    # Visual/branding
    logo = Column(String(500), nullable=True)
    app_url = Column(String(500), nullable=True)
    docs_url = Column(String(500), nullable=True)

    # Categorization
    categories = Column(JSONB, nullable=False, default=list)  # ["category1", "category2"]

    # Tool-specific fields
    actions = Column(JSONB, nullable=True)  # Tool actions with parameters

    # LLM-specific fields
    models = Column(JSONB, nullable=True)  # LLM provider models

    # Authentication schemas (both tools and LLM providers)
    auth_schemas = Column(JSONB, nullable=False, default=list)

    # Metadata
    version = Column(String(50), nullable=True)
    status = Column(String(50), nullable=False, default='active')  # active, deprecated, beta
    recommended = Column(Boolean, nullable=False, default=False)
    extra_metadata = Column(JSONB, nullable=True)  # Additional metadata (renamed from 'metadata' - reserved word)

    # Timestamps
    synced_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    # Indexes for performance
    __table_args__ = (
        Index('idx_integration_type_status', 'integration_type', 'status'),
        Index('idx_integration_categories', 'categories', postgresql_using='gin'),
    )
