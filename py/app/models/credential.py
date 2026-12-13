"""
Credential Models for Organization-Based Credential System

Models:
- OrganizationIntegrationCredential: Organization-owned integration credentials (tools & LLM providers)
- ModuleXOAuthProvider: ModuleX OAuth2 app credentials
- CredentialUsageLog: Unified audit log for credential usage (tools & LLM providers)

Note: Credential CRUD audit logging now uses the unified AuditLog system (audit_logs table).

Author: ModuleX Team
Date: 2025-10-26 (Updated)
"""
from sqlalchemy import (
    Column, String, Text, DateTime, Boolean, ForeignKey, Integer,
    Index, CheckConstraint, BigInteger, ForeignKeyConstraint, text
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
from datetime import datetime, timezone
import uuid

from ..core.database import Base


class OrganizationIntegrationCredential(Base):
    """Organization-owned integration credentials (tools & LLM providers) with encryption"""
    __tablename__ = "organization_integration_credentials"

    # Primary Key
    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )

    # Identifiers
    credential_id = Column(
        UUID(as_uuid=True),
        unique=True,
        nullable=False,
        index=True,
        default=uuid.uuid4
    )  # User-facing ID (UUID for security)

    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    integration_name = Column(
        String(255),
        nullable=False,
        index=True
    )  # e.g., 'github', 'slack', 'openai', 'anthropic'

    # Integration Type
    integration_type = Column(
        String(50),
        nullable=False,
        index=True
    )  # 'tool' or 'llm_provider'

    # Display Information
    display_name = Column(
        String(255),
        nullable=False
    )  # e.g., 'Production GitHub Account'

    description = Column(
        Text,
        nullable=True
    )  # Optional description

    # Authentication Type
    auth_type = Column(
        String(50),
        nullable=False
    )  # 'oauth2', 'api_key', 'bearer_token'

    # Encrypted Data
    encrypted_auth_data = Column(
        Text,
        nullable=False
    )  # Encrypted JSON with tokens/keys

    encrypted_oauth_config = Column(
        Text,
        nullable=True
    )  # For OAuth2 only (client_id/secret)

    # Credentials Metadata (for dynamic integrations like MCP Server)
    credentials_metadata = Column(
        JSONB,
        nullable=True,
        default=None
    )  # Stores discovered tools, schemas, server info for MCP/dynamic integrations

    # Metadata
    created_by = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True
    )

    created_at = Column(
        DateTime(timezone=True),
        default=datetime.utcnow
    )

    updated_at = Column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow
    )

    last_used_at = Column(
        DateTime(timezone=True),
        nullable=True
    )

    expires_at = Column(
        DateTime(timezone=True),
        nullable=True
    )  # For OAuth2 tokens

    # Status
    is_valid = Column(
        Boolean,
        default=True
    )  # False if token refresh fails

    is_default = Column(
        Boolean,
        default=False
    )  # Whether this is the default credential for the tool

    # Encryption Key Versioning (SOC2 CC6.1 - Key Rotation Support)
    encryption_key_version = Column(
        Integer,
        nullable=False,
        default=1
    )  # Tracks which encryption key version was used

    # Relationships
    organization = relationship(
        "Organization",
        backref="tool_credentials"
    )

    creator = relationship(
        "User",
        foreign_keys=[created_by]
    )

    # Table arguments
    __table_args__ = (
        CheckConstraint(
            "auth_type IN ('oauth2', 'api_key', 'bearer', 'bearer_token', 'custom', 'internal')",
            name='chk_org_integration_creds_auth_type'
        ),
        CheckConstraint(
            "integration_type IN ('tool', 'llm_provider', 'knowledge_provider')",
            name='chk_org_integration_creds_integration_type'
        ),
        # Existing indexes
        Index(
            'idx_org_integration_creds_org_integration',
            'organization_id', 'integration_name'
        ),
        Index(
            'idx_org_integration_creds_auth_type',
            'auth_type'
        ),
        Index(
            'idx_org_integration_creds_default',
            'organization_id', 'integration_name', 'is_default'
        ),
        Index(
            'idx_org_integration_creds_type',
            'integration_type'
        ),
        # Performance Indexes (P2: Medium Priority)
        Index(
            'idx_org_creds_org_integration_auth',
            'organization_id', 'integration_name', 'auth_type',
            info={
                'priority': 'P2',
                'impact': '10-15x faster credential list filters',
                'location': 'credentials.py:266'
            }
        ),
        Index(
            'idx_org_creds_reassign',
            'organization_id', 'integration_name',
            text('is_valid DESC'), text('created_at ASC'),
            info={
                'priority': 'P2',
                'impact': '5-10x faster credential reassignment',
                'location': 'credential_service.py:176-200'
            }
        ),
    )

    def __repr__(self):
        return (
            f"<OrganizationIntegrationCredential("
            f"credential_id='{self.credential_id}', "
            f"org='{self.organization_id}', "
            f"integration='{self.integration_name}', "
            f"type='{self.integration_type}', "
            f"auth_type='{self.auth_type}')>"
        )

    @property
    def is_user_credential(self) -> bool:
        """Check whether this connection was provided by a user."""
        return self.auth_type in ('oauth2', 'api_key', 'bearer', 'bearer_token', 'custom')

    @property
    def is_expired(self) -> bool:
        """Check if credential is expired.

        tz-safe: expires_at is a DateTime(timezone=True) column → aware; compare
        against an aware now and coerce any naive value to UTC, else
        "can't compare offset-naive and offset-aware datetimes" is raised.
        """
        if not self.expires_at:
            return False
        exp = self.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) >= exp


class ModuleXOAuthProvider(Base):
    """ModuleX's OAuth2 app credentials for various providers"""
    __tablename__ = "modulex_oauth_providers"

    # Primary Key
    id = Column(
        Integer,
        primary_key=True,
        index=True
    )

    # Provider Information
    provider_name = Column(
        String(100),
        unique=True,
        nullable=False,
        index=True
    )  # e.g., 'github', 'google', 'slack'

    display_name = Column(
        String(255),
        nullable=False
    )  # e.g., 'GitHub', 'Google Workspace'

    # OAuth2 Configuration (encrypted)
    encrypted_client_id = Column(
        Text,
        nullable=False
    )

    encrypted_client_secret = Column(
        Text,
        nullable=False
    )

    auth_url = Column(
        Text,
        nullable=False
    )  # OAuth2 authorization endpoint

    token_url = Column(
        Text,
        nullable=False
    )  # OAuth2 token endpoint

    scopes = Column(
        JSONB,
        nullable=False,
        default=list
    )  # Array of OAuth2 scopes

    # OAuth2 Flow Configuration
    token_auth_method = Column(
        String(50),
        default='body'
    )  # 'body' or 'basic'

    # Status
    is_active = Column(
        Boolean,
        default=True
    )  # Whether provider is active

    is_available = Column(
        Boolean,
        default=True
    )  # Whether credentials are configured

    # Encryption Key Versioning (SOC2 CC6.1 - Key Rotation Support)
    encryption_key_version = Column(
        Integer,
        nullable=False,
        default=1
    )  # Tracks which encryption key version was used

    # Metadata
    created_at = Column(
        DateTime(timezone=True),
        default=datetime.utcnow
    )

    updated_at = Column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow
    )

    # Indexes
    __table_args__ = (
        Index(
            'idx_modulex_oauth_active',
            'is_active', 'is_available'
        ),
    )

    def __repr__(self):
        return (
            f"<ModuleXOAuthProvider("
            f"provider='{self.provider_name}', "
            f"active={self.is_active}, "
            f"available={self.is_available})>"
        )


class CredentialUsageLog(Base):
    """
    Unified audit log for credential usage across all integrations (tools & LLM providers)

    This table tracks all credential usage regardless of integration type.
    Different integration types may have different additional fields populated:
    - LLM providers: prompt_tokens, completion_tokens, total_tokens
    - Tools: execution_duration_ms, action-specific data

    Month offsets group local usage statistics by calendar month.
    """
    __tablename__ = "credential_usage_logs"

    # Primary Key (UUID for better security and distribution)
    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )

    # References
    credential_id = Column(
        UUID(as_uuid=True),
        nullable=False,
        index=True
    )  # credential_id from organization_integration_credentials

    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )

    # Integration Details
    integration_name = Column(
        String(255),
        nullable=False,
        index=True
    )  # e.g., 'github', 'openai', 'slack'

    integration_type = Column(
        String(50),
        nullable=True,
        index=True
    )  # 'tool' or 'llm_provider'

    auth_type = Column(
        String(50),
        nullable=True,
        index=True
    )  # 'oauth2', 'api_key', 'bearer_token'

    # Credential Display Name (for easier tracking and reporting)
    credential_display_name = Column(
        String(255),
        nullable=True,
        index=True
    )  # Display name of the credential at the time of usage

    # Service Details (integration-type specific)
    service_name = Column(
        String(255),
        nullable=False,
        index=True
    )  # For tools: action name (e.g., 'create_issue')
       # For LLM providers: model name (e.g., 'gpt-4')

    # UTC calendar month index, used for usage summaries.
    month_offset = Column(
        Integer,
        nullable=True,
        index=True
    )

    # Token usage (for LLM providers only)
    prompt_tokens = Column(
        BigInteger,
        nullable=True
    )

    completion_tokens = Column(
        BigInteger,
        nullable=True
    )

    total_tokens = Column(
        BigInteger,
        nullable=True
    )

    # Prompt-caching breakdown of prompt_tokens (NOT additional to it — the provider's input
    # total already contains these). Nullable: absent on non-LLM rows, on providers that report
    # no cache detail, and on every row written before cache telemetry existed.
    cache_read_tokens = Column(
        BigInteger,
        nullable=True
    )

    cache_write_tokens = Column(
        BigInteger,
        nullable=True
    )

    # Result
    success = Column(
        Boolean,
        nullable=False
    )

    error_message = Column(
        Text,
        nullable=True
    )

    # Metadata
    executed_at = Column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        index=True
    )

    execution_duration_ms = Column(
        Integer,
        nullable=True
    )  # Execution duration (primarily for tools)

    # Attribution — which composer chat / run / workflow drove this usage. Nullable:
    # tool usages (e.g. Tavily on a modulex key) and non-composer flows have no such
    # context. Copied into organization_credit_usages by the credit trigger so the
    # admin dashboard can group/filter usage by chat and run.
    composer_chat_id = Column(String(255), nullable=True, index=True)
    run_id = Column(String(255), nullable=True, index=True)
    workflow_id = Column(String(255), nullable=True, index=True)

    mcp_invocation_id = Column(
        UUID(as_uuid=True), ForeignKey("mcp_invocations.id", ondelete="SET NULL"), nullable=True
    )
    mcp_server_id = Column(
        UUID(as_uuid=True), ForeignKey("mcp_servers.id", ondelete="SET NULL"), nullable=True
    )
    mcp_service_principal_id = Column(
        UUID(as_uuid=True), ForeignKey("mcp_servers.id", ondelete="SET NULL"), nullable=True
    )
    mcp_tool_id = Column(UUID(as_uuid=True), nullable=True)
    mcp_key_id = Column(
        UUID(as_uuid=True), ForeignKey("mcp_server_api_keys.id", ondelete="SET NULL"), nullable=True
    )
    mcp_oauth_grant_id = Column(
        UUID(as_uuid=True), ForeignKey("mcp_oauth_grants.id", ondelete="SET NULL"), nullable=True
    )
    correlation_id = Column(UUID(as_uuid=True), nullable=True)

    # Project-endpoint attribution (see app/models/project.py). Parallel to the
    # mcp_* bundle above: an external end-user is not a ModuleX user, so their
    # tool usage cannot be attributed through user_id.
    project_request_log_id = Column(UUID(as_uuid=True), nullable=True)
    project_id = Column(UUID(as_uuid=True), nullable=True)
    project_endpoint_id = Column(UUID(as_uuid=True), nullable=True)
    project_external_user_id = Column(UUID(as_uuid=True), nullable=True)
    project_correlation_id = Column(UUID(as_uuid=True), nullable=True)

    # Relationships
    organization = relationship("Organization")
    user = relationship("User")

    # Indexes
    __table_args__ = (
        ForeignKeyConstraint(
            ["mcp_invocation_id", "organization_id"],
            ["mcp_invocations.id", "mcp_invocations.organization_id"],
            name="fk_credential_usage_mcp_invocation_org",
        ),
        ForeignKeyConstraint(
            ["mcp_server_id", "organization_id"],
            ["mcp_servers.id", "mcp_servers.organization_id"],
            name="fk_credential_usage_mcp_server_org",
        ),
        ForeignKeyConstraint(
            ["mcp_service_principal_id", "organization_id"],
            ["mcp_servers.id", "mcp_servers.organization_id"],
            name="fk_credential_usage_mcp_principal_org",
        ),
        ForeignKeyConstraint(
            ["mcp_key_id", "mcp_server_id", "organization_id"],
            [
                "mcp_server_api_keys.id",
                "mcp_server_api_keys.server_id",
                "mcp_server_api_keys.organization_id",
            ],
            name="fk_credential_usage_mcp_key_server_org",
        ),
        ForeignKeyConstraint(
            ["mcp_oauth_grant_id", "mcp_server_id", "organization_id"],
            [
                "mcp_oauth_grants.id",
                "mcp_oauth_grants.server_id",
                "mcp_oauth_grants.organization_id",
            ],
            name="fk_credential_usage_mcp_grant_server_org",
        ),
        # Existing indexes
        Index(
            'idx_cred_usage_logs_integration',
            'integration_name', 'service_name'
        ),
        Index(
            'idx_cred_usage_logs_success',
            'success', 'executed_at'
        ),
        Index(
            'idx_cred_usage_logs_auth_type',
            'auth_type'
        ),
        Index(
            'idx_cred_usage_logs_integration_type',
            'integration_type'
        ),
        Index(
            'idx_cred_usage_logs_month',
            'month_offset'
        ),
        # Performance Indexes (P0: Critical Priority)
        Index(
            'idx_credential_usage_org_auth_time',
            'organization_id', 'auth_type', text('executed_at DESC'),
            info={
                'priority': 'P0',
                'impact': '20-100x faster dashboard queries',
                'location': 'dashboard.py:262-282'
            }
        ),
        Index(
            'idx_credential_usage_org_user_time',
            'organization_id', 'user_id', text('executed_at DESC'),
            info={
                'priority': 'P0',
                'impact': '50-200x faster user activity queries',
                'location': 'dashboard.py:977-988'
            }
        ),
        # Performance Indexes (P1: High Priority)
        Index(
            'idx_credential_usage_id_type',
            'id', 'integration_type',
            info={
                'priority': 'P1',
                'impact': '15-30x faster credit analytics',
                'location': 'credit_management_service.py:476-528'
            }
        ),
        CheckConstraint(
            "mcp_invocation_id IS NULL OR (mcp_server_id IS NOT NULL "
            "AND mcp_service_principal_id = mcp_server_id AND mcp_tool_id IS NOT NULL "
            "AND correlation_id IS NOT NULL AND ((mcp_key_id IS NOT NULL "
            "AND mcp_oauth_grant_id IS NULL) OR (mcp_key_id IS NULL "
            "AND mcp_oauth_grant_id IS NOT NULL)))",
            name="ck_credential_usage_mcp_attribution",
        ),
        Index("ix_credential_usage_mcp_invocation", "mcp_invocation_id"),
        Index("ix_credential_usage_mcp_server_time", "mcp_server_id", "executed_at"),
    )

    def __repr__(self):
        return (
            f"<CredentialUsageLog("
            f"credential_id='{self.credential_id}', "
            f"integration='{self.integration_name}', "
            f"type='{self.integration_type}', "
            f"service='{self.service_name}', "
            f"success={self.success})>"
        )

    @property
    def is_llm_usage(self) -> bool:
        """Check if this is an LLM provider usage log"""
        return self.integration_type == 'llm_provider'

    @property
    def is_tool_usage(self) -> bool:
        """Check if this is a tool usage log"""
        return self.integration_type == 'tool'
