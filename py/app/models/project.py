"""Persistence models for Projects — externally-callable per-organization backends.

A Project is an organization-authored backend that serves the organization's OWN
external end-users (people who are NOT ModuleX users). The scope chain is
``Organization -> Project -> external_user_id``, where the third level is the
subject of a JWT minted by a third-party identity provider (Clerk / Firebase /
Auth0 / Supabase) and verified by the project's configured verifier.

Tenancy: there is no RLS and the DB role is effectively superuser, so the
app-layer ``WHERE organization_id = :org`` predicate is the only tenant guard on
reads. Writes are additionally protected structurally: every child table repeats
``organization_id`` as a real column and foreign-keys the COMPOSITE
``(parent_id, organization_id)``, so a cross-tenant row is physically
unrepresentable. This mirrors app/models/mcp_publishing.py, whose composite-FK
pinning this module deliberately copies.

Hostname columns (``subdomain_label`` / ``custom_domain``) carry FULL — not
partial — unique indexes on purpose. At runtime the resolved Host is the SOLE
authority for organization, verifier and CORS, so a hostname freed by a soft
delete and reclaimed by a DIFFERENT organization would inherit cached DNS,
bookmarked client traffic and the previous tenant's HSTS pin. Hostnames are
therefore tombstoned for the life of the row; releasing one is an explicit
admin action (set ``custom_domain`` to NULL), never an implicit side effect of
deletion.
"""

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

# Slug / DNS-label shape shared by project slugs and generated subdomain labels:
# lowercase alphanumeric with internal hyphens, 2-63 chars, never leading-digit
# or trailing-hyphen. 63 is the hard DNS label ceiling.
_LABEL_REGEX = r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$"

VERIFIER_PROVIDERS = ("local", "clerk", "firebase", "auth0", "supabase")
CUSTOM_DOMAIN_STATUSES = ("none", "pending", "verifying", "active", "failed")
ENDPOINT_KINDS = ("workflow", "assistant")
ENDPOINT_BINDING_MODES = ("pinned", "live")
AUD_POLICIES = ("required", "enforce_if_present")
REQUEST_LOG_STATUSES = (
    "running",
    "succeeded",
    "failed",
    "rejected",
    "timed_out",
    "cancelled",
    "indeterminate",
)

# Request/response byte ceilings, mirroring the MCP invocation record. Bodies are
# never stored raw — only a hash and a length — which is both a size control and
# a PII control on an externally-facing surface.
MAX_REQUEST_BYTES = 1_048_576
MAX_OUTPUT_BYTES = 524_288


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Project(Base):
    """An organization's externally-callable backend."""

    __tablename__ = "projects"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )
    created_by_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Unique per ORGANIZATION only (the requirement), unlike the hostname columns.
    slug = Column(String(64), nullable=False)
    name = Column(String(256), nullable=False)
    description = Column(Text, nullable=True)
    logo_file_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organization_files.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Globally unique DNS label; tombstoned (see module docstring).
    subdomain_label = Column(String(63), nullable=False)
    custom_domain = Column(String(253), nullable=True)
    custom_domain_status = Column(
        String(20), nullable=False, default="none", server_default=text("'none'")
    )
    verifier_provider = Column(String(20), nullable=False)
    # Bumped whenever verifier configuration changes so in-flight external
    # sessions are invalidated; mirrors McpServer.auth_epoch.
    auth_epoch = Column(BigInteger, nullable=False, default=1)
    version = Column(BigInteger, nullable=False, default=1)
    settings = Column(JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"))
    deleted_at = Column(DateTime(timezone=True), nullable=True)
    deleted_by_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    __table_args__ = (
        # FK target for every tenant-scoped child.
        UniqueConstraint("id", "organization_id", name="uq_projects_id_org"),
        CheckConstraint(
            f"slug ~ '{_LABEL_REGEX}' AND length(slug) BETWEEN 2 AND 64",
            name="ck_project_slug_format",
        ),
        CheckConstraint(
            f"subdomain_label ~ '{_LABEL_REGEX}' AND length(subdomain_label) BETWEEN 2 AND 63",
            name="ck_project_subdomain_label_format",
        ),
        CheckConstraint(
            "custom_domain IS NULL OR "
            "(length(custom_domain) BETWEEN 4 AND 253 AND custom_domain = lower(custom_domain))",
            name="ck_project_custom_domain_format",
        ),
        CheckConstraint(
            "custom_domain_status IN "
            "('none', 'pending', 'verifying', 'active', 'failed')",
            name="ck_project_custom_domain_status",
        ),
        # A project cannot be in a live custom-domain state without a domain.
        CheckConstraint(
            "custom_domain IS NOT NULL OR custom_domain_status = 'none'",
            name="ck_project_custom_domain_state",
        ),
        CheckConstraint(
            "verifier_provider IN ('local', 'clerk', 'firebase', 'auth0', 'supabase')",
            name="ck_project_verifier_provider",
        ),
        CheckConstraint("auth_epoch >= 1", name="ck_project_auth_epoch"),
        CheckConstraint("version >= 1", name="ck_project_version"),
        CheckConstraint(
            "octet_length(name) BETWEEN 1 AND 256", name="ck_project_name_bytes"
        ),
        CheckConstraint(
            "description IS NULL OR octet_length(description) <= 4096",
            name="ck_project_description_bytes",
        ),
        # Slug is unique per organization, case-insensitively, among LIVE rows —
        # deleting a project frees its slug for reuse inside the same org.
        Index(
            "uq_projects_org_active_slug",
            "organization_id",
            text("lower(slug)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        # Hostnames are global and NOT partial: a soft-deleted project keeps its
        # label reserved so it can never be reclaimed by another organization.
        Index("uq_projects_subdomain_label", "subdomain_label", unique=True),
        Index("uq_projects_custom_domain", "custom_domain", unique=True),
        Index("ix_projects_org_lifecycle", "organization_id", "deleted_at"),
    )

    @property
    def is_active(self) -> bool:
        return self.deleted_at is None


class ProjectAuthVerifier(Base):
    """Per-project third-party JWT verifier configuration.

    Config lives in a row rather than a JSONB blob on ``projects`` so a change is
    an ordinary write that can bump ``projects.auth_epoch``, and so an optional
    symmetric secret can reuse the existing credential encryption envelope.

    ``jwks_uri`` is STORED, never derived: ``{issuer}/.well-known/jwks.json`` is
    correct for Clerk and Auth0 but wrong for Firebase (x509 cert map) and
    Supabase (``/auth/v1/...``).
    """

    __tablename__ = "project_auth_verifiers"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    project_id = Column(UUID(as_uuid=True), nullable=False)
    provider = Column(String(20), nullable=False)
    issuer = Column(Text, nullable=False)
    jwks_uri = Column(Text, nullable=False)
    audience = Column(Text, nullable=True)
    aud_policy = Column(String(24), nullable=False, default="required")
    # Explicit per-verifier allowlist. The verification algorithm is NEVER taken
    # from the token header (algorithm-confusion defense).
    algorithms = Column(JSONB, nullable=False, default=lambda: ["RS256"])
    leeway_seconds = Column(Integer, nullable=False, default=60)
    # HS256 (legacy Supabase) only; Fernet envelope, same discipline as credentials.
    encrypted_shared_secret = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "organization_id"],
            ["projects.id", "projects.organization_id"],
            name="fk_project_auth_verifiers_project_org",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "id", "project_id", "organization_id", name="uq_project_auth_verifiers_id_project_org"
        ),
        # Exactly one verifier per project.
        UniqueConstraint("project_id", name="uq_project_auth_verifiers_project"),
        CheckConstraint(
            "provider IN ('local', 'clerk', 'firebase', 'auth0', 'supabase')",
            name="ck_project_verifier_provider_value",
        ),
        CheckConstraint("issuer LIKE 'https://%'", name="ck_project_verifier_issuer_https"),
        CheckConstraint(
            "(provider = 'local' AND jwks_uri LIKE 'data:application/jwk+json;base64,%') OR "
            "(provider <> 'local' AND jwks_uri LIKE 'https://%')",
            name="ck_project_verifier_jwks_https",
        ),
        CheckConstraint(
            "aud_policy IN ('required', 'enforce_if_present')",
            name="ck_project_verifier_aud_policy",
        ),
        CheckConstraint(
            "jsonb_typeof(algorithms) = 'array' AND jsonb_array_length(algorithms) BETWEEN 1 AND 4",
            name="ck_project_verifier_algorithms",
        ),
        CheckConstraint(
            "leeway_seconds BETWEEN 0 AND 300", name="ck_project_verifier_leeway"
        ),
        CheckConstraint(
            "octet_length(issuer) <= 512 AND octet_length(jwks_uri) <= 512",
            name="ck_project_verifier_url_bytes",
        ),
        Index("ix_project_auth_verifiers_org", "organization_id", "project_id"),
    )


class ProjectEndpoint(Base):
    """A named route served at ``/api/v1/{name}`` on the project's host.

    Two kinds:
      * ``workflow``  — bound to a workflow, either pinned to one deployment
        (``binding_mode='pinned'``) or following whatever deployment is live
        (``binding_mode='live'``, resolved through ``Workflow.live_deployment_id``
        at execution time).
      * ``assistant`` — an agentic chat endpoint whose credentials/integrations
        are an organization-admin allowlist (see ProjectEndpointCredential).
    """

    __tablename__ = "project_endpoints"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    project_id = Column(UUID(as_uuid=True), nullable=False)
    name = Column(String(64), nullable=False)
    kind = Column(String(20), nullable=False)

    # Workflow-endpoint columns (all NULL for assistant endpoints).
    workflow_id = Column(UUID(as_uuid=True), nullable=True)
    binding_mode = Column(String(20), nullable=True)
    pinned_deployment_id = Column(UUID(as_uuid=True), nullable=True)
    published_input_schema = Column(JSONB, nullable=True)
    schema_sha256 = Column(String(64), nullable=True)
    sync_status = Column(String(20), nullable=True)
    sync_error_code = Column(String(64), nullable=True)

    # Assistant-endpoint column: model config, system prompt and the TOOL
    # allowlist (granted knowledge bases / integrations). Deny-by-default —
    # an external end-user must never inherit the org-wide assistant toolset.
    assistant_config = Column(JSONB, nullable=True)

    # Legal values are a code constant, deliberately NOT a CHECK: a
    # single-valued CHECK would force a DDL migration to add a second mode.
    hitl_policy = Column(
        String(20), nullable=False, default="disabled", server_default=text("'disabled'")
    )
    timeout_seconds = Column(Integer, nullable=False, default=180)
    is_enabled = Column(Boolean, nullable=False, default=True, server_default=text("true"))
    deleted_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "organization_id"],
            ["projects.id", "projects.organization_id"],
            name="fk_project_endpoints_project_org",
            ondelete="CASCADE",
        ),
        # RESTRICT: a workflow bound to a live external endpoint must not vanish
        # underneath it. Mirrors McpWorkflowTool's workflow pinning.
        ForeignKeyConstraint(
            ["workflow_id", "organization_id"],
            ["workflows.id", "workflows.organization_id"],
            name="fk_project_endpoints_workflow_org",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["pinned_deployment_id", "workflow_id", "organization_id"],
            [
                "workflow_deployments.id",
                "workflow_deployments.workflow_id",
                "workflow_deployments.organization_id",
            ],
            name="fk_project_endpoints_deployment_workflow_org",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "id", "project_id", "organization_id", name="uq_project_endpoints_id_project_org"
        ),
        CheckConstraint(
            "kind IN ('workflow', 'assistant')", name="ck_project_endpoint_kind"
        ),
        CheckConstraint(
            f"name ~ '{_LABEL_REGEX}' AND length(name) BETWEEN 2 AND 64",
            name="ck_project_endpoint_name_format",
        ),
        # A workflow endpoint carries a workflow and a binding mode; an assistant
        # endpoint carries neither, and never a pinned deployment.
        CheckConstraint(
            "(kind = 'workflow' AND workflow_id IS NOT NULL AND binding_mode IS NOT NULL) "
            "OR (kind = 'assistant' AND workflow_id IS NULL AND binding_mode IS NULL "
            "AND pinned_deployment_id IS NULL AND published_input_schema IS NULL "
            "AND schema_sha256 IS NULL AND sync_status IS NULL)",
            name="ck_project_endpoint_kind_columns",
        ),
        CheckConstraint(
            "binding_mode IS NULL OR binding_mode IN ('pinned', 'live')",
            name="ck_project_endpoint_binding_mode",
        ),
        # 'pinned' means a deployment is pinned; 'live' means it is not.
        CheckConstraint(
            "(binding_mode = 'pinned' AND pinned_deployment_id IS NOT NULL) "
            "OR (binding_mode = 'live' AND pinned_deployment_id IS NULL) "
            "OR binding_mode IS NULL",
            name="ck_project_endpoint_pinning",
        ),
        CheckConstraint(
            "sync_status IS NULL OR sync_status IN ('current', 'invalid')",
            name="ck_project_endpoint_sync_status",
        ),
        CheckConstraint(
            "timeout_seconds BETWEEN 1 AND 230", name="ck_project_endpoint_timeout"
        ),
        CheckConstraint(
            "published_input_schema IS NULL "
            "OR octet_length(published_input_schema::text) <= 65536",
            name="ck_project_endpoint_schema_bytes",
        ),
        CheckConstraint(
            "assistant_config IS NULL OR octet_length(assistant_config::text) <= 65536",
            name="ck_project_endpoint_assistant_config_bytes",
        ),
        # Endpoint names are unique per PROJECT (not per org), case-insensitively.
        Index(
            "uq_project_endpoints_project_active_name",
            "project_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_project_endpoints_org_project", "organization_id", "project_id", "deleted_at"),
        Index("ix_project_endpoints_workflow", "workflow_id"),
    )


class ProjectEndpointCredential(Base):
    """Allowlist entry binding one existing org credential to one endpoint.

    External end-users can never supply credentials; the set an assistant
    endpoint may use is entirely the organization admin's choice, drawn from
    credentials that already exist in the organization.

    NOTE: ``credential_id`` is a SINGLE-column FK because
    ``organization_integration_credentials.credential_id`` is globally unique but
    not org-composite. It is therefore the one reference in this module the
    database cannot tenant-check — the service layer MUST verify the credential
    belongs to the project's organization before inserting.
    """

    __tablename__ = "project_endpoint_credentials"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    project_id = Column(UUID(as_uuid=True), nullable=False)
    endpoint_id = Column(UUID(as_uuid=True), nullable=False)
    credential_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organization_integration_credentials.credential_id", ondelete="CASCADE"),
        nullable=False,
    )
    created_by_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)

    __table_args__ = (
        ForeignKeyConstraint(
            ["endpoint_id", "project_id", "organization_id"],
            [
                "project_endpoints.id",
                "project_endpoints.project_id",
                "project_endpoints.organization_id",
            ],
            name="fk_project_endpoint_credentials_endpoint",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "endpoint_id", "credential_id", name="uq_project_endpoint_credentials_pair"
        ),
        Index(
            "ix_project_endpoint_credentials_org_project",
            "organization_id",
            "project_id",
        ),
    )


class ProjectExternalUser(Base):
    """An end-user of a Project, identified by a verified third-party JWT subject.

    These are NOT ModuleX users: no ``users`` row, no organization membership.
    Rows are upserted on every verified request (the approved population
    strategy), so ``email`` is nullable — Firebase phone and anonymous auth
    produce no email, unlike the ModuleX JWT path which requires one.
    """

    __tablename__ = "project_external_users"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    project_id = Column(UUID(as_uuid=True), nullable=False)
    subject = Column(String(255), nullable=False)
    provider = Column(String(20), nullable=False)
    email = Column(String(320), nullable=True)
    display_name = Column(String(256), nullable=True)
    # Bounded, non-secret claim snapshot for the Authentication tab. Never the
    # raw token, and never claims carrying credentials.
    claims_digest = Column(JSONB, nullable=True)
    first_seen_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    last_seen_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "organization_id"],
            ["projects.id", "projects.organization_id"],
            name="fk_project_external_users_project_org",
            ondelete="CASCADE",
        ),
        # FK target for per-external-user artifacts (chats, request logs).
        UniqueConstraint(
            "id", "project_id", "organization_id", name="uq_project_external_users_id_project_org"
        ),
        # The third level of the scope chain: a subject is unique within a project.
        UniqueConstraint("project_id", "subject", name="uq_project_external_users_project_subject"),
        CheckConstraint(
            "provider IN ('local', 'clerk', 'firebase', 'auth0', 'supabase')",
            name="ck_project_external_user_provider",
        ),
        CheckConstraint(
            "octet_length(subject) BETWEEN 1 AND 255",
            name="ck_project_external_user_subject_bytes",
        ),
        CheckConstraint(
            "claims_digest IS NULL OR octet_length(claims_digest::text) <= 8192",
            name="ck_project_external_user_claims_bytes",
        ),
        CheckConstraint(
            "last_seen_at >= first_seen_at", name="ck_project_external_user_seen_order"
        ),
        Index(
            "ix_project_external_users_project_last_seen",
            "organization_id",
            "project_id",
            "last_seen_at",
        ),
    )


class ProjectRequestLog(Base):
    """Durable per-request record for every inbound call to a project endpoint.

    Modeled on ``McpInvocation``: actor attribution, idempotency, admission
    reservation, a lease so a crashed request cannot sit in ``running`` forever,
    and a BOUNDED replay payload.

    Bodies are never stored raw — only ``request_sha256`` + ``request_bytes`` —
    and the caller IP is stored hashed. Rows are written from the admission step
    onwards; pre-authentication rejections (unknown host, bad origin, rate limit,
    bad credential shape, JWT failure) are counted in Redis and never inserted,
    so unauthenticated internet traffic cannot drive database writes.
    """

    __tablename__ = "project_request_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    project_id = Column(UUID(as_uuid=True), nullable=False)
    endpoint_id = Column(UUID(as_uuid=True), nullable=False)
    # Nullable only for the narrow window between a successful verify and a
    # failed external-user upsert.
    external_user_id = Column(UUID(as_uuid=True), nullable=True)

    correlation_id = Column(UUID(as_uuid=True), nullable=False, default=uuid.uuid4)
    workflow_run_id = Column(String(255), nullable=True)
    assistant_chat_id = Column(UUID(as_uuid=True), nullable=True)
    assistant_run_id = Column(String(64), nullable=True)
    # Snapshot of what actually ran, so a later redeploy cannot rewrite history.
    accepted_workflow_id = Column(UUID(as_uuid=True), nullable=True)
    accepted_deployment_id = Column(UUID(as_uuid=True), nullable=True)

    http_method = Column(String(10), nullable=False, default="POST")
    request_path = Column(String(512), nullable=False)
    request_sha256 = Column(String(64), nullable=False)
    request_bytes = Column(Integer, nullable=False, default=0)
    output_bytes = Column(Integer, nullable=True)
    source_ip_hash = Column(String(64), nullable=True)
    user_agent = Column(String(512), nullable=True)

    status = Column(String(20), nullable=False, default="running")
    error_code = Column(String(64), nullable=True)
    retryable = Column(Boolean, nullable=True)

    idempotency_key_hash = Column(String(64), nullable=True)
    canonical_request_hash = Column(String(64), nullable=True)
    idempotency_expires_at = Column(DateTime(timezone=True), nullable=True)
    replay_response = Column(JSONB, nullable=True)

    lease_owner = Column(String(128), nullable=True)
    lease_expires_at = Column(DateTime(timezone=True), nullable=True)

    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "organization_id"],
            ["projects.id", "projects.organization_id"],
            name="fk_project_request_logs_project_org",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["endpoint_id", "project_id", "organization_id"],
            [
                "project_endpoints.id",
                "project_endpoints.project_id",
                "project_endpoints.organization_id",
            ],
            name="fk_project_request_logs_endpoint",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["external_user_id", "project_id", "organization_id"],
            [
                "project_external_users.id",
                "project_external_users.project_id",
                "project_external_users.organization_id",
            ],
            name="fk_project_request_logs_external_user",
            ondelete="SET NULL",
        ),
        CheckConstraint(
            "status IN ('running', 'succeeded', 'failed', 'rejected', 'timed_out', "
            "'cancelled', 'indeterminate')",
            name="ck_project_request_log_status",
        ),
        CheckConstraint(
            f"request_bytes BETWEEN 0 AND {MAX_REQUEST_BYTES}",
            name="ck_project_request_log_request_bytes",
        ),
        CheckConstraint(
            f"output_bytes IS NULL OR output_bytes BETWEEN 0 AND {MAX_OUTPUT_BYTES}",
            name="ck_project_request_log_output_bytes",
        ),
        CheckConstraint(
            f"replay_response IS NULL OR octet_length(replay_response::text) <= {MAX_OUTPUT_BYTES}",
            name="ck_project_request_log_replay_bytes",
        ),
        # An idempotency key is only meaningful alongside the body hash it was
        # first seen with, otherwise a different body could replay the wrong
        # response.
        CheckConstraint(
            "(idempotency_key_hash IS NULL) = (canonical_request_hash IS NULL)",
            name="ck_project_request_log_idempotency_pair",
        ),
        # One live request per (endpoint, external user, idempotency key).
        Index(
            "uq_project_request_logs_idempotency",
            "endpoint_id",
            "external_user_id",
            "idempotency_key_hash",
            unique=True,
            postgresql_where=text(
                "idempotency_key_hash IS NOT NULL AND external_user_id IS NOT NULL"
            ),
        ),
        Index("ix_project_request_logs_org_created", "organization_id", "created_at"),
        Index("ix_project_request_logs_project_created", "project_id", "created_at"),
        Index(
            "ix_project_request_logs_external_user",
            "project_id",
            "external_user_id",
            "created_at",
        ),
        Index("ix_project_request_logs_endpoint_created", "endpoint_id", "created_at"),
        Index("ix_project_request_logs_correlation", "correlation_id"),
        # Drives the lease sweeper that terminalizes crashed requests.
        Index(
            "ix_project_request_logs_lease",
            "status",
            "lease_expires_at",
            postgresql_where=text("status = 'running'"),
        ),
    )


class ProjectAssistantChat(Base):
    """Conversation between ONE external end-user and ONE assistant endpoint.

    Separate from ``composer_chats`` rather than a new ``kind`` on it. The
    blocker is not the nullable ``creator_id`` FK but the read paths: composer
    listing filters on ``creator_id`` and its kind-scoped index leads with that
    column, so an external-user chat would be both mis-indexed and invisible.
    Forking the storage keeps the agent, executor and streaming machinery shared
    while every read here carries the (organization, project, external_user)
    predicate the composer service has no notion of.

    The row id doubles as the LangGraph ``thread_id``, which is what gives each
    external end-user isolated conversation memory for free.
    """

    __tablename__ = "project_assistant_chats"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = Column(UUID(as_uuid=True), nullable=False)
    project_id = Column(UUID(as_uuid=True), nullable=False)
    endpoint_id = Column(UUID(as_uuid=True), nullable=False)
    external_user_id = Column(UUID(as_uuid=True), nullable=False)
    title = Column(String(255), nullable=True)
    running_id = Column(String(64), nullable=True)
    deleted_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "organization_id"],
            ["projects.id", "projects.organization_id"],
            name="fk_project_assistant_chats_project_org",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["endpoint_id", "project_id", "organization_id"],
            [
                "project_endpoints.id",
                "project_endpoints.project_id",
                "project_endpoints.organization_id",
            ],
            name="fk_project_assistant_chats_endpoint",
            ondelete="CASCADE",
        ),
        # A chat physically cannot cross projects or end-users.
        ForeignKeyConstraint(
            ["external_user_id", "project_id", "organization_id"],
            [
                "project_external_users.id",
                "project_external_users.project_id",
                "project_external_users.organization_id",
            ],
            name="fk_project_assistant_chats_external_user",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "id", "project_id", "organization_id",
            name="uq_project_assistant_chats_id_project_org",
        ),
        # One live conversation per (endpoint, end-user), so a returning caller
        # continues where they left off.
        Index(
            "uq_project_assistant_chats_endpoint_user",
            "endpoint_id",
            "external_user_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        # Leads with the external user, unlike composer's creator-first index.
        Index(
            "ix_project_assistant_chats_scope",
            "organization_id",
            "project_id",
            "external_user_id",
            "updated_at",
        ),
    )


class ProjectAssistantMessage(Base):
    """One turn in a project assistant conversation.

    Tenancy is inherited through ``chat_id`` alone, exactly as
    ``composer_chat_messages`` inherits it through ``composer_chat_id``.
    """

    __tablename__ = "project_assistant_messages"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    chat_id = Column(
        UUID(as_uuid=True),
        ForeignKey("project_assistant_chats.id", ondelete="CASCADE"),
        nullable=False,
    )
    role = Column(String(20), nullable=False)
    content = Column(JSONB, nullable=False)
    run_id = Column(String(64), nullable=True)
    request_log_id = Column(UUID(as_uuid=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)

    __table_args__ = (
        CheckConstraint(
            "role IN ('user', 'assistant', 'system')",
            name="ck_project_assistant_message_role",
        ),
        CheckConstraint(
            "octet_length(content::text) <= 262144",
            name="ck_project_assistant_message_bytes",
        ),
        Index("ix_project_assistant_messages_chat", "chat_id", "created_at"),
    )
