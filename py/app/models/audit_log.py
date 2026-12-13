"""
Audit Log Model

Tracks all important actions performed in an organization for compliance,
security, and transparency purposes.

Categories:
- CREDENTIALS: Credential-related operations (add, remove, update, set default)
- MEMBERSHIP: Member management operations (invite, remove, role changes)
- ORGANIZATION: Organization-level changes (name changes, settings)

Author: ModuleX Team
Date: 2025-01-25
"""

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID

from ..core.database import Base


class AuditLog(Base):
    """
    Audit log for tracking all important organizational actions.

    This replaces the old error_logs, business_logs, request_logs, security_logs,
    system_logs, and credential_audit_logs tables with a unified audit system.

    Each log entry captures:
    - Who performed the action (actor_id)
    - What was done (category + operation)
    - When it happened (audit_time)
    - What was affected (target_id, optional)
    - Human-readable description (message)
    - Additional context (metadata)
    """
    __tablename__ = "audit_logs"

    # Primary key
    id = Column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()")
    )

    # Organization context
    organization_id = Column(
        PG_UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    # Action categorization
    category = Column(
        String(50),
        nullable=False,
        index=True
    )  # "CREDENTIALS", "MEMBERSHIP", "ORGANIZATION"

    operation = Column(
        String(100),
        nullable=False,
        index=True
    )  # Specific operation like "CREDENTIAL_CREATED", "MEMBER_INVITED", etc.

    # Actor (who performed the action)
    actor_id = Column(
        PG_UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,  # Nullable for system-initiated actions
        index=True
    )

    # Target (what/who was affected)
    target_id = Column(
        PG_UUID(as_uuid=True),
        nullable=True,
        index=True
    )  # Could be user_id, credential_id, etc.

    # Human-readable message
    message = Column(
        String(1000),
        nullable=False
    )  # e.g., "admin@example.com invited user@example.com as Admin"

    # Additional structured data
    audit_metadata = Column(
        JSONB,
        nullable=True
    )  # JSON object with additional context

    mcp_invocation_id = Column(
        PG_UUID(as_uuid=True), ForeignKey("mcp_invocations.id", ondelete="SET NULL"), nullable=True
    )
    mcp_server_id = Column(
        PG_UUID(as_uuid=True), ForeignKey("mcp_servers.id", ondelete="SET NULL"), nullable=True
    )
    mcp_service_principal_id = Column(
        PG_UUID(as_uuid=True), ForeignKey("mcp_servers.id", ondelete="SET NULL"), nullable=True
    )
    mcp_tool_id = Column(PG_UUID(as_uuid=True), nullable=True)
    mcp_key_id = Column(
        PG_UUID(as_uuid=True), ForeignKey("mcp_server_api_keys.id", ondelete="SET NULL"), nullable=True
    )
    mcp_oauth_grant_id = Column(
        PG_UUID(as_uuid=True), ForeignKey("mcp_oauth_grants.id", ondelete="SET NULL"), nullable=True
    )
    correlation_id = Column(PG_UUID(as_uuid=True), nullable=True)
    # Examples:
    # - Credentials: {"integration_name": "github", "display_name": "GitHub Token", "auth_type": "oauth2"}
    # - Membership: {"role": "admin", "invite_id": "uuid"}
    # - Organization: {"old_name": "Acme Inc", "new_name": "Acme Corp"}

    # Timestamp
    audit_time = Column(
        DateTime(timezone=True),
        nullable=False,
        default=datetime.utcnow,
        index=True
    )

    # Indexes for common queries
    __table_args__ = (
        ForeignKeyConstraint(
            ["mcp_invocation_id", "organization_id"],
            ["mcp_invocations.id", "mcp_invocations.organization_id"],
            name="fk_audit_mcp_invocation_org",
        ),
        ForeignKeyConstraint(
            ["mcp_server_id", "organization_id"],
            ["mcp_servers.id", "mcp_servers.organization_id"],
            name="fk_audit_mcp_server_org",
        ),
        ForeignKeyConstraint(
            ["mcp_service_principal_id", "organization_id"],
            ["mcp_servers.id", "mcp_servers.organization_id"],
            name="fk_audit_mcp_principal_org",
        ),
        ForeignKeyConstraint(
            ["mcp_key_id", "mcp_server_id", "organization_id"],
            [
                "mcp_server_api_keys.id",
                "mcp_server_api_keys.server_id",
                "mcp_server_api_keys.organization_id",
            ],
            name="fk_audit_mcp_key_server_org",
        ),
        ForeignKeyConstraint(
            ["mcp_oauth_grant_id", "mcp_server_id", "organization_id"],
            [
                "mcp_oauth_grants.id",
                "mcp_oauth_grants.server_id",
                "mcp_oauth_grants.organization_id",
            ],
            name="fk_audit_mcp_grant_server_org",
        ),
        Index(
            "idx_audit_logs_org_time",
            "organization_id",
            "audit_time"
        ),
        Index(
            "idx_audit_logs_org_category",
            "organization_id",
            "category"
        ),
        Index(
            "idx_audit_logs_org_actor",
            "organization_id",
            "actor_id"
        ),
        # Performance Indexes (P1: High Priority)
        Index(
            'idx_audit_target_category_org_time',
            'target_id', 'category', 'organization_id', text('audit_time DESC'),
            info={
                'priority': 'P1',
                'impact': '20-50x faster credential audit logs',
                'location': 'credential_service.py:949-973'
            }
        ),
        Index(
            'idx_audit_actor_time',
            'actor_id', text('audit_time DESC'),
            info={
                'priority': 'P1',
                'impact': '10-20x faster actor activity logs',
                'location': 'Multiple locations'
            }
        ),
        CheckConstraint(
            "(mcp_server_id IS NULL AND mcp_service_principal_id IS NULL "
            "AND mcp_key_id IS NULL AND mcp_oauth_grant_id IS NULL) OR "
            "(mcp_server_id IS NOT NULL AND mcp_service_principal_id = mcp_server_id "
            "AND NOT (mcp_key_id IS NOT NULL AND mcp_oauth_grant_id IS NOT NULL))",
            name="ck_audit_mcp_identity",
        ),
        Index("ix_audit_mcp_invocation", "mcp_invocation_id"),
        Index("ix_audit_mcp_server_time", "mcp_server_id", "audit_time"),
    )


# Audit Log Categories
class AuditCategory:
    """Enumeration of audit log categories"""
    CREDENTIALS = "CREDENTIALS"
    MEMBERSHIP = "MEMBERSHIP"
    ORGANIZATION = "ORGANIZATION"
    MCP = "MCP"


# Audit Log Operations
class AuditOperation:
    """Enumeration of audit log operations"""

    # Credential operations
    CREDENTIAL_CREATED = "CREDENTIAL_CREATED"
    CREDENTIAL_DELETED = "CREDENTIAL_DELETED"
    CREDENTIAL_UPDATED = "CREDENTIAL_UPDATED"
    DEFAULT_CREDENTIAL_CHANGED = "DEFAULT_CREDENTIAL_CHANGED"

    # Membership operations
    MEMBER_INVITED = "MEMBER_INVITED"
    INVITE_CANCELLED = "INVITE_CANCELLED"
    INVITE_RESENT = "INVITE_RESENT"
    INVITE_ACCEPTED = "INVITE_ACCEPTED"
    INVITE_REJECTED = "INVITE_REJECTED"
    MEMBER_PROMOTED = "MEMBER_PROMOTED"
    MEMBER_DEMOTED = "MEMBER_DEMOTED"
    MEMBER_REMOVED = "MEMBER_REMOVED"

    # Organization operations
    ORG_NAME_CHANGED = "ORG_NAME_CHANGED"

    MCP_SERVER_CREATED = "MCP_SERVER_CREATED"
    MCP_SERVER_REVOKED = "MCP_SERVER_REVOKED"
    MCP_SERVER_REACTIVATED = "MCP_SERVER_REACTIVATED"
    MCP_SERVER_DELETED = "MCP_SERVER_DELETED"
    MCP_SERVER_UPDATED = "MCP_SERVER_UPDATED"
    MCP_KEY_CREATED = "MCP_KEY_CREATED"
    MCP_KEY_ROTATED = "MCP_KEY_ROTATED"
    MCP_KEY_REVOKED = "MCP_KEY_REVOKED"
    MCP_TOOL_ATTACHED = "MCP_TOOL_ATTACHED"
    MCP_TOOL_ARCHIVED = "MCP_TOOL_ARCHIVED"
    MCP_TOOL_RESTORED = "MCP_TOOL_RESTORED"
    MCP_TOOL_DELETED = "MCP_TOOL_DELETED"
    MCP_TOOL_SYNCHRONIZED = "MCP_TOOL_SYNCHRONIZED"
    MCP_WORKFLOW_AUTO_PUBLISHED = "MCP_WORKFLOW_AUTO_PUBLISHED"
    MCP_WORKFLOW_AUTO_UPDATED = "MCP_WORKFLOW_AUTO_UPDATED"
    MCP_WORKFLOW_PUBLICATION_INVALID = "MCP_WORKFLOW_PUBLICATION_INVALID"
    MCP_WORKFLOW_SCOPE_RECONCILED = "MCP_WORKFLOW_SCOPE_RECONCILED"
    MCP_INVOCATION = "MCP_INVOCATION"
