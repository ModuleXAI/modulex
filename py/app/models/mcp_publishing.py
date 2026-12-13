"""Persistence models for organization-scoped inbound MCP publishing."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from ..core.database import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


class McpServer(Base):
    """Durable logical MCP server and stable service-principal identity."""

    __tablename__ = "mcp_servers"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    created_by_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    owner_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    name = Column(String(256), nullable=False)
    description = Column(Text, nullable=True)
    access_mode = Column(String(20), nullable=False, default="private")
    workflow_scope = Column(String(32), nullable=False, default="selected")
    oauth_enabled = Column(Boolean, nullable=False, default=False)
    # Universal-gateway servers are provisioned automatically (one per org) and
    # hidden from the org-admin control plane; see gateway_provisioning.py.
    is_gateway_managed = Column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    version = Column(BigInteger, nullable=False, default=1)
    auth_epoch = Column(BigInteger, nullable=False, default=1)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    revoked_by_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    deleted_at = Column(DateTime(timezone=True), nullable=True)
    deleted_by_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_mcp_servers_id_org"),
        UniqueConstraint(
            "id",
            "organization_id",
            "workflow_scope",
            name="uq_mcp_servers_id_org_scope",
        ),
        CheckConstraint("access_mode IN ('private', 'public')", name="ck_mcp_server_access_mode"),
        CheckConstraint(
            "workflow_scope IN ('selected', 'all_deployed')",
            name="ck_mcp_server_workflow_scope",
        ),
        CheckConstraint("version >= 1", name="ck_mcp_server_version"),
        CheckConstraint("auth_epoch >= 1", name="ck_mcp_server_auth_epoch"),
        CheckConstraint("octet_length(name) BETWEEN 1 AND 256", name="ck_mcp_server_name_bytes"),
        CheckConstraint(
            "description IS NULL OR octet_length(description) <= 4096",
            name="ck_mcp_server_description_bytes",
        ),
        CheckConstraint("deleted_at IS NULL OR revoked_at IS NOT NULL", name="ck_mcp_server_deleted"),
        Index(
            "uq_mcp_servers_org_active_name",
            "organization_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_mcp_servers_org_lifecycle", "organization_id", "deleted_at", "revoked_at"),
        Index(
            "ix_mcp_servers_org_workflow_scope",
            "organization_id",
            "workflow_scope",
            "deleted_at",
        ),
    )

    @property
    def service_principal_id(self) -> uuid.UUID | None:
        return self.id

    @property
    def is_active(self) -> bool:
        return self.revoked_at is None and self.deleted_at is None


class McpServerApiKey(Base):
    """Hash-only credential bound to one MCP server and organization."""

    __tablename__ = "mcp_server_api_keys"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    server_id = Column(UUID(as_uuid=True), nullable=False)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    created_by_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    name = Column(String(128), nullable=False)
    key_hash = Column(String(64), nullable=False, unique=True)
    hash_version = Column(Integer, nullable=False, default=1)
    key_hint = Column(String(24), nullable=False)
    rate_limit_per_minute = Column(Integer, nullable=False, default=60)
    not_before = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    last_used_ip = Column(String(45), nullable=True)
    rotated_from_key_id = Column(
        UUID(as_uuid=True), ForeignKey("mcp_server_api_keys.id", ondelete="SET NULL"), nullable=True
    )
    superseded_by_key_id = Column(
        UUID(as_uuid=True), ForeignKey("mcp_server_api_keys.id", ondelete="SET NULL"), nullable=True
    )
    scheduled_revocation_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    revoked_by_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        ForeignKeyConstraint(
            ["server_id", "organization_id"],
            ["mcp_servers.id", "mcp_servers.organization_id"],
            name="fk_mcp_keys_server_org",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "id", "server_id", "organization_id", name="uq_mcp_server_keys_id_server_org"
        ),
        CheckConstraint("hash_version >= 1", name="ck_mcp_key_hash_version"),
        CheckConstraint("key_hash ~ '^[0-9a-f]{64}$'", name="ck_mcp_key_hash_format"),
        CheckConstraint("octet_length(name) BETWEEN 1 AND 128", name="ck_mcp_key_name_bytes"),
        CheckConstraint(
            "rate_limit_per_minute BETWEEN 1 AND 1000", name="ck_mcp_key_rate_limit"
        ),
        CheckConstraint("expires_at > not_before", name="ck_mcp_key_validity_window"),
        CheckConstraint(
            "expires_at <= created_at + interval '365 days'", name="ck_mcp_key_max_expiry"
        ),
        Index(
            "uq_mcp_keys_server_active_name",
            "server_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
        Index("ix_mcp_keys_server_lifecycle", "server_id", "revoked_at", "expires_at"),
        Index(
            "ix_mcp_keys_scheduled_revocation",
            "scheduled_revocation_at",
            postgresql_where=text("revoked_at IS NULL AND scheduled_revocation_at IS NOT NULL"),
        ),
    )

    def is_valid_at(self, now: datetime | None = None) -> bool:
        point = now or _utcnow()
        if point.tzinfo is None:
            point = point.replace(tzinfo=UTC)

        def aware(value: datetime | None) -> datetime | None:
            if value is not None and value.tzinfo is None:
                return value.replace(tzinfo=UTC)
            return value

        not_before = aware(self.not_before)
        expires_at = aware(self.expires_at)
        scheduled = aware(self.scheduled_revocation_at)
        return bool(
            self.revoked_at is None
            and not_before is not None
            and expires_at is not None
            and not_before <= point < expires_at
            and (scheduled is None or point < scheduled)
        )


class McpWorkflowTool(Base):
    """Explicitly published immutable workflow interface metadata."""

    __tablename__ = "mcp_workflow_tools"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    server_id = Column(UUID(as_uuid=True), nullable=False)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    management_mode = Column(String(32), nullable=False, default="selected")
    workflow_id = Column(UUID(as_uuid=True), nullable=False)
    source_deployment_id = Column(UUID(as_uuid=True), nullable=False)
    external_name = Column(String(64), nullable=False)
    published_description = Column(Text, nullable=True)
    description_overridden = Column(Boolean, nullable=False, default=False)
    published_input_schema = Column(JSONB, nullable=True)
    parameter_description_overrides = Column(JSONB, nullable=False, default=dict)
    schema_sha256 = Column(String(64), nullable=True)
    sync_status = Column(String(20), nullable=False, default="current")
    sync_error_code = Column(String(100), nullable=True)
    synced_at = Column(DateTime(timezone=True), nullable=True)
    timeout_seconds = Column(Integer, nullable=False, default=120)
    created_by_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    archived_at = Column(DateTime(timezone=True), nullable=True)
    archived_by_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    deleted_at = Column(DateTime(timezone=True), nullable=True)
    deleted_by_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        ForeignKeyConstraint(
            ["server_id", "organization_id", "management_mode"],
            [
                "mcp_servers.id",
                "mcp_servers.organization_id",
                "mcp_servers.workflow_scope",
            ],
            name="fk_mcp_workflow_tools_server_org_scope",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["workflow_id", "organization_id"],
            ["workflows.id", "workflows.organization_id"],
            name="fk_mcp_workflow_tools_workflow_org",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["source_deployment_id", "workflow_id", "organization_id"],
            [
                "workflow_deployments.id",
                "workflow_deployments.workflow_id",
                "workflow_deployments.organization_id",
            ],
            name="fk_mcp_workflow_tools_deployment_workflow_org",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "id", "server_id", "organization_id", name="uq_mcp_workflow_tools_id_server_org"
        ),
        UniqueConstraint(
            "id",
            "workflow_id",
            "server_id",
            "organization_id",
            name="uq_mcp_workflow_tools_id_workflow_server_org",
        ),
        CheckConstraint(
            "external_name ~ '^[a-z][a-z0-9_]{0,63}$'", name="ck_mcp_workflow_tool_name"
        ),
        CheckConstraint(
            "sync_status IN ('current', 'stale', 'invalid')", name="ck_mcp_workflow_tool_sync"
        ),
        CheckConstraint(
            "management_mode IN ('selected', 'all_deployed')",
            name="ck_mcp_workflow_tool_management_mode",
        ),
        CheckConstraint(
            "(sync_status = 'current' AND published_input_schema IS NOT NULL "
            "AND schema_sha256 IS NOT NULL AND sync_error_code IS NULL) OR "
            "(sync_status IN ('stale', 'invalid') AND sync_error_code IS NOT NULL)",
            name="ck_mcp_workflow_tool_interface_state",
        ),
        CheckConstraint("timeout_seconds BETWEEN 1 AND 180", name="ck_mcp_workflow_timeout"),
        CheckConstraint(
            "published_description IS NULL OR octet_length(published_description) <= 4096",
            name="ck_mcp_workflow_description_bytes",
        ),
        CheckConstraint(
            "octet_length(published_input_schema::text) <= 65536",
            name="ck_mcp_workflow_schema_bytes",
        ),
        CheckConstraint(
            "octet_length(parameter_description_overrides::text) <= 16384",
            name="ck_mcp_workflow_overrides_bytes",
        ),
        Index(
            "uq_mcp_workflow_tools_server_workflow",
            "server_id",
            "workflow_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "uq_mcp_workflow_tools_server_name",
            "server_id",
            "external_name",
            unique=True,
            postgresql_where=text("archived_at IS NULL AND deleted_at IS NULL"),
        ),
        Index("ix_mcp_workflow_tools_workflow", "workflow_id"),
        Index(
            "ix_mcp_workflow_tools_org_workflow_lifecycle",
            "organization_id",
            "workflow_id",
            "deleted_at",
        ),
        Index(
            "ix_mcp_workflow_tools_server_sync_lifecycle",
            "server_id",
            "sync_status",
            "archived_at",
            "deleted_at",
        ),
    )

    @property
    def is_discoverable(self) -> bool:
        return self.archived_at is None and self.deleted_at is None and self.sync_status == "current"


class McpBuiltinTool(Base):
    """Explicit built-in capability enabled for one logical server."""

    __tablename__ = "mcp_server_builtin_tools"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    server_id = Column(UUID(as_uuid=True), nullable=False)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    tool_name = Column(String(64), nullable=False)
    created_by_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    archived_at = Column(DateTime(timezone=True), nullable=True)
    archived_by_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    deleted_at = Column(DateTime(timezone=True), nullable=True)
    deleted_by_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        ForeignKeyConstraint(
            ["server_id", "organization_id"],
            ["mcp_servers.id", "mcp_servers.organization_id"],
            name="fk_mcp_builtin_tools_server_org",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "id", "server_id", "organization_id", name="uq_mcp_builtin_tools_id_server_org"
        ),
        CheckConstraint(
            "tool_name IN ('workflows_list_available', 'files_list', 'files_get_content', "
            "'files_write_text', 'files_append_text', 'knowledge_list', 'knowledge_search')",
            name="ck_mcp_builtin_tool_name",
        ),
        Index(
            "uq_mcp_builtin_tools_server_name",
            "server_id",
            "tool_name",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    @property
    def is_discoverable(self) -> bool:
        return self.archived_at is None and self.deleted_at is None


class McpOAuthGrant(Base):
    """Delegated OAuth grant for the same MCP server service principal."""

    __tablename__ = "mcp_oauth_grants"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    server_id = Column(UUID(as_uuid=True), nullable=False)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    authorized_by_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    client_id = Column(String(2048), nullable=False)
    client_id_sha256 = Column(String(64), nullable=False)
    client_display_name = Column(String(256), nullable=True)
    redirect_uris_sha256 = Column(String(64), nullable=False)
    scope = Column(String(100), nullable=False, default="modulex:mcp:access")
    resource_uri_sha256 = Column(String(64), nullable=False)
    issued_auth_epoch = Column(BigInteger, nullable=False)
    authorized_server_version = Column(BigInteger, nullable=False)
    grant_version = Column(BigInteger, nullable=False, default=1)
    last_used_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    revoked_by_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        ForeignKeyConstraint(
            ["server_id", "organization_id"],
            ["mcp_servers.id", "mcp_servers.organization_id"],
            name="fk_mcp_oauth_grants_server_org",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "id", "server_id", "organization_id", name="uq_mcp_oauth_grants_id_server_org"
        ),
        CheckConstraint("scope = 'modulex:mcp:access'", name="ck_mcp_oauth_grant_scope"),
        CheckConstraint("grant_version >= 1", name="ck_mcp_oauth_grant_version"),
        CheckConstraint("issued_auth_epoch >= 1", name="ck_mcp_oauth_grant_auth_epoch"),
        Index(
            "uq_mcp_oauth_grants_active_client",
            "server_id",
            "authorized_by_user_id",
            "client_id_sha256",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )


class McpOAuthRefreshToken(Base):
    """Hash-only rotating refresh-token family state."""

    __tablename__ = "mcp_oauth_refresh_tokens"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    grant_id = Column(
        UUID(as_uuid=True), ForeignKey("mcp_oauth_grants.id", ondelete="CASCADE"), nullable=False
    )
    token_family_id = Column(UUID(as_uuid=True), nullable=False)
    token_hash = Column(String(64), nullable=False, unique=True)
    hash_version = Column(Integer, nullable=False, default=1)
    issued_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    consumed_at = Column(DateTime(timezone=True), nullable=True)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    replaced_by_token_id = Column(
        UUID(as_uuid=True), ForeignKey("mcp_oauth_refresh_tokens.id", ondelete="SET NULL")
    )
    reuse_detected_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("hash_version >= 1", name="ck_mcp_refresh_hash_version"),
        CheckConstraint("token_hash ~ '^[0-9a-f]{64}$'", name="ck_mcp_refresh_hash_format"),
        CheckConstraint("expires_at > issued_at", name="ck_mcp_refresh_expiry"),
        Index("ix_mcp_refresh_grant_family", "grant_id", "token_family_id"),
    )


class McpInvocation(Base):
    """Durable tool-call attribution, idempotency, and bounded replay record."""

    __tablename__ = "mcp_invocations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    server_id = Column(UUID(as_uuid=True), nullable=False)
    mcp_service_principal_id = Column(UUID(as_uuid=True), nullable=False)
    workflow_tool_id = Column(UUID(as_uuid=True), nullable=True)
    builtin_tool_id = Column(UUID(as_uuid=True), nullable=True)
    authentication_method = Column(String(20), nullable=False)
    mcp_key_id = Column(UUID(as_uuid=True), nullable=True)
    mcp_oauth_grant_id = Column(UUID(as_uuid=True), nullable=True)
    actor_type = Column(String(30), nullable=False)
    actor_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    correlation_id = Column(UUID(as_uuid=True), nullable=False, default=uuid.uuid4)
    workflow_run_id = Column(UUID(as_uuid=True), nullable=True)
    accepted_workflow_id = Column(UUID(as_uuid=True), nullable=True)
    accepted_deployment_id = Column(UUID(as_uuid=True), nullable=True)
    status = Column(String(30), nullable=False, default="accepted")
    request_sha256 = Column(String(64), nullable=False)
    request_bytes = Column(Integer, nullable=False)
    output_bytes = Column(Integer, nullable=True)
    error_code = Column(String(100), nullable=True)
    retryable = Column(Boolean, nullable=True)
    idempotency_key_hash = Column(String(64), nullable=True)
    canonical_request_hash = Column(String(64), nullable=True)
    idempotency_expires_at = Column(DateTime(timezone=True), nullable=True)
    lease_owner = Column(String(128), nullable=True)
    lease_expires_at = Column(DateTime(timezone=True), nullable=True)
    replay_response = Column(JSONB, nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint("id", "organization_id", name="uq_mcp_invocations_id_org"),
        ForeignKeyConstraint(
            ["server_id", "organization_id"],
            ["mcp_servers.id", "mcp_servers.organization_id"],
            name="fk_mcp_invocations_server_org",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["mcp_service_principal_id", "organization_id"],
            ["mcp_servers.id", "mcp_servers.organization_id"],
            name="fk_mcp_invocations_principal_org",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["mcp_key_id", "server_id", "organization_id"],
            [
                "mcp_server_api_keys.id",
                "mcp_server_api_keys.server_id",
                "mcp_server_api_keys.organization_id",
            ],
            name="fk_mcp_invocations_key_server_org",
        ),
        ForeignKeyConstraint(
            ["mcp_oauth_grant_id", "server_id", "organization_id"],
            [
                "mcp_oauth_grants.id",
                "mcp_oauth_grants.server_id",
                "mcp_oauth_grants.organization_id",
            ],
            name="fk_mcp_invocations_grant_server_org",
        ),
        ForeignKeyConstraint(
            ["workflow_tool_id", "server_id", "organization_id"],
            [
                "mcp_workflow_tools.id",
                "mcp_workflow_tools.server_id",
                "mcp_workflow_tools.organization_id",
            ],
            name="fk_mcp_invocations_workflow_tool",
        ),
        ForeignKeyConstraint(
            ["workflow_tool_id", "accepted_workflow_id", "server_id", "organization_id"],
            [
                "mcp_workflow_tools.id",
                "mcp_workflow_tools.workflow_id",
                "mcp_workflow_tools.server_id",
                "mcp_workflow_tools.organization_id",
            ],
            name="fk_mcp_invocations_workflow_identity",
        ),
        ForeignKeyConstraint(
            ["accepted_deployment_id", "accepted_workflow_id", "organization_id"],
            [
                "workflow_deployments.id",
                "workflow_deployments.workflow_id",
                "workflow_deployments.organization_id",
            ],
            name="fk_mcp_invocations_accepted_deployment",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["builtin_tool_id", "server_id", "organization_id"],
            [
                "mcp_server_builtin_tools.id",
                "mcp_server_builtin_tools.server_id",
                "mcp_server_builtin_tools.organization_id",
            ],
            name="fk_mcp_invocations_builtin_tool",
        ),
        CheckConstraint(
            "mcp_service_principal_id = server_id", name="ck_mcp_invocation_service_principal"
        ),
        CheckConstraint(
            "(authentication_method = 'server_key' AND mcp_key_id IS NOT NULL "
            "AND mcp_oauth_grant_id IS NULL AND actor_type = 'service_principal' "
            "AND actor_user_id IS NULL) OR "
            "(authentication_method = 'oauth' AND mcp_key_id IS NULL "
            "AND mcp_oauth_grant_id IS NOT NULL AND actor_type = 'delegated_user' "
            "AND actor_user_id IS NOT NULL)",
            name="ck_mcp_invocation_auth_subject",
        ),
        CheckConstraint(
            "(workflow_tool_id IS NOT NULL AND builtin_tool_id IS NULL) OR "
            "(workflow_tool_id IS NULL AND builtin_tool_id IS NOT NULL)",
            name="ck_mcp_invocation_tool_identity",
        ),
        CheckConstraint(
            "(workflow_tool_id IS NOT NULL AND accepted_workflow_id IS NOT NULL "
            "AND accepted_deployment_id IS NOT NULL) OR "
            "(workflow_tool_id IS NULL AND accepted_workflow_id IS NULL "
            "AND accepted_deployment_id IS NULL)",
            name="ck_mcp_invocation_workflow_snapshot",
        ),
        CheckConstraint(
            "status IN ('accepted', 'running', 'succeeded', 'failed', 'failed_delivery', "
            "'cancelled', 'timed_out', 'rejected', 'indeterminate')",
            name="ck_mcp_invocation_status",
        ),
        CheckConstraint("request_bytes BETWEEN 0 AND 1048576", name="ck_mcp_request_bytes"),
        CheckConstraint(
            "output_bytes IS NULL OR output_bytes BETWEEN 0 AND 524288",
            name="ck_mcp_output_bytes",
        ),
        CheckConstraint(
            "replay_response IS NULL OR octet_length(replay_response::text) <= 524288",
            name="ck_mcp_replay_response_bytes",
        ),
        Index("ix_mcp_invocations_org_created", "organization_id", text("created_at DESC")),
        Index("ix_mcp_invocations_server_created", "server_id", text("created_at DESC")),
        Index("ix_mcp_invocations_correlation", "correlation_id"),
        Index(
            "ix_mcp_invocations_org_active_lease",
            "organization_id",
            "status",
            "lease_expires_at",
        ),
        Index(
            "ix_mcp_invocations_server_active_lease",
            "server_id",
            "status",
            "lease_expires_at",
        ),
        Index(
            "uq_mcp_invocations_key_workflow_idempotency",
            "server_id",
            "mcp_key_id",
            "workflow_tool_id",
            "idempotency_key_hash",
            unique=True,
            postgresql_where=text(
                "idempotency_key_hash IS NOT NULL AND mcp_key_id IS NOT NULL "
                "AND workflow_tool_id IS NOT NULL"
            ),
        ),
        Index(
            "uq_mcp_invocations_key_builtin_idempotency",
            "server_id",
            "mcp_key_id",
            "builtin_tool_id",
            "idempotency_key_hash",
            unique=True,
            postgresql_where=text(
                "idempotency_key_hash IS NOT NULL AND mcp_key_id IS NOT NULL "
                "AND builtin_tool_id IS NOT NULL"
            ),
        ),
        Index(
            "uq_mcp_invocations_oauth_workflow_idempotency",
            "server_id",
            "mcp_oauth_grant_id",
            "workflow_tool_id",
            "idempotency_key_hash",
            unique=True,
            postgresql_where=text(
                "idempotency_key_hash IS NOT NULL AND mcp_oauth_grant_id IS NOT NULL "
                "AND workflow_tool_id IS NOT NULL"
            ),
        ),
        Index(
            "uq_mcp_invocations_oauth_builtin_idempotency",
            "server_id",
            "mcp_oauth_grant_id",
            "builtin_tool_id",
            "idempotency_key_hash",
            unique=True,
            postgresql_where=text(
                "idempotency_key_hash IS NOT NULL AND mcp_oauth_grant_id IS NOT NULL "
                "AND builtin_tool_id IS NOT NULL"
            ),
        ),
    )


class McpGatewayGrant(Base):
    """Per-user active-organization selection for the universal MCP gateway.

    Distinct from McpOAuthGrant (per-server delegated grants bound to
    mcp_servers): the universal gateway has no server row. One row per user
    records which organization their gateway connection currently operates as.
    Never trusted on its own — live organization membership is re-checked on
    every request, and the row is deleted the moment membership disappears.
    """

    __tablename__ = "mcp_gateway_grants"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
