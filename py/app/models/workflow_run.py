"""Workflow Run Database Model.

Durable, system-of-record row for EVERY real workflow execution
(ad-hoc / manual / API / scheduled — and, in the future, composer
test-runs). Generalizes the scheduled-only ``workflow_schedule_runs``
table so that:

- ``#workflow_run`` composer references resolve against a durable row
  (not the ephemeral 1h Redis state in ``redis_event_service``), and
- per-workflow and org-wide run-history previews can be queried.

Design is LOCKED (composer Track C prep). Key decisions captured here:

- ``run_id`` is the executor-minted id (server-side ``uuid4`` for
  ad-hoc, ``sched_…`` for scheduled); it is UNIQUE and is the upsert /
  idempotency key. Resume REUSES the same ``run_id`` (update-in-place),
  so interrupt→resume is one logical run — there is intentionally no
  ``parent_run_id``.
- ``organization_id`` is a first-class column (the schedule-run table
  only reached the org via its parent), so org-wide history is a single
  indexed scan and every read path can enforce tenant isolation
  (this codebase has NO row-level security — the ``WHERE
  organization_id = :org`` predicate is the only guard).
- Heavy / high-churn node-level event detail stays in Redis
  (``workflow:run:{run_id}:history``, ~1h TTL); only the run-level
  summary is durable here. Resolution is durable-first, Redis-enrich
  when the run is still fresh.
- History is ordered by ``created_at`` (always non-null, monotonic) so
  the composite indexes serve the ORDER BY directly and never-started
  ``pending`` / ``skipped`` rows stay visible.

Relationship to ``workflow_schedule_runs``: COEXIST. The schedule-run
table is unchanged; scheduled executions are mirrored here in the SAME
transaction as the schedule-run insert (behavior wired in PR-2).
"""
from sqlalchemy import (
    Column, String, DateTime, Float, Text, Boolean, ForeignKey,
    Index, CheckConstraint, ForeignKeyConstraint, text,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
import uuid

from ..core.database import Base


class WorkflowRun(Base):
    """Durable per-execution record for all workflow runs."""

    __tablename__ = "workflow_runs"

    # ==================== Primary Key ====================
    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )  # Canonical PK; the id a `#workflow_run` mention points at.

    # Executor-minted run id (uuid4 ad-hoc / sched_… scheduled).
    # UNIQUE: idempotency / upsert key + join key into the Redis
    # `workflow:run:{run_id}:*` namespace. unique=True creates the index.
    run_id = Column(String(255), nullable=False, unique=True)

    # ==================== Ownership & References ====================
    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Nullable + SET NULL so run history SURVIVES workflow deletion.
    workflow_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workflows.id", ondelete="SET NULL"),
        nullable=True,
    )

    # ==================== Trigger context ====================
    # manual | api_key | scheduled | composer  (`composer` reserved now
    # for the future composer test-run feature — see CheckConstraint).
    trigger_type = Column(String(20), nullable=False, default="manual")

    # WHICH trigger node the run entered through, when the workflow has any. Distinct from
    # `trigger_type`, which records the CALLER (manual / api_key / scheduled / …) and whose allowed
    # values are welded to three attribution CheckConstraints — widening it would mean touching all
    # of them to express something it was never about.
    #
    # Nullable and unconstrained: most workflows have no trigger nodes at all, and a node id is not
    # a foreign key to anything (nodes live inside a JSONB document, not a table). Without this
    # column a run history cannot say how a run began, which is the first question anyone asks of a
    # workflow with more than one way in.
    trigger_node_id = Column(String(64), nullable=True)

    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )  # Triggering user; NULL for system / scheduled runs.

    # Loose UUID (no FK, matches the schedule-run `chat_id` style):
    # set when AuthResult.auth_method == 'api_key'; disambiguates
    # manual vs api_key from the shared /run call site.
    api_key_id = Column(UUID(as_uuid=True), nullable=True)

    # Inbound MCP attribution is independent from general user API keys. The
    # invocation row carries the composite tenant/tool identity; these columns
    # remain directly indexed for incident response and usage joins.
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

    # Project-endpoint attribution (trigger_type='project'). A separate bundle
    # because check_workflow_run_mcp_attribution forces every mcp_* column —
    # including the shared correlation_id — to be NULL for non-mcp triggers.
    project_request_log_id = Column(UUID(as_uuid=True), nullable=True)
    project_id = Column(UUID(as_uuid=True), nullable=True)
    project_endpoint_id = Column(UUID(as_uuid=True), nullable=True)
    project_external_user_id = Column(UUID(as_uuid=True), nullable=True)
    project_correlation_id = Column(UUID(as_uuid=True), nullable=True)

    schedule_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workflow_schedules.id", ondelete="SET NULL"),
        nullable=True,
    )  # Links a scheduled run back to its schedule.

    # Reserved (nullable, unwritten in v1): stamped when a composer chat
    # triggers a REAL workflow run through the executor seam (future).
    composer_chat_id = Column(
        UUID(as_uuid=True),
        ForeignKey("composer_chats.id", ondelete="SET NULL"),
        nullable=True,
    )

    thread_id = Column(String(255), nullable=True)  # LangGraph thread; stable across interrupt→resume.
    chat_id = Column(UUID(as_uuid=True), nullable=True)  # Regular-chat linkage (loose UUID, no FK — schedule-run parity).

    # Which immutable workflow version executed (the deployment row IS
    # the snapshot — we do NOT copy workflow_schema onto the run).
    deployment_id = Column(
        UUID(as_uuid=True),
        ForeignKey("workflow_deployments.id", ondelete="SET NULL"),
        nullable=True,
    )

    # True when the run executed an INLINE/provided schema (builder "Run" on
    # the live canvas, ad-hoc API runs) rather than a saved/deployed workflow.
    # Captured at write-time because it cannot be reconstructed later
    # (deployment_id IS NULL is ambiguous). Lets the FE badge "test runs".
    is_ad_hoc = Column(Boolean, nullable=False, server_default=text("false"))

    # ==================== Status ====================
    # State machine:
    #   pending → (skipped | running)
    #   running → (succeeded | failed | cancelled | interrupted)
    #   interrupted → (resume) → running
    # `interrupted` is a durable transient (not write-once); there is no
    # `resumed` status — resume flips the same row interrupted→running.
    status = Column(String(20), nullable=False, default="pending")
    error_message = Column(Text, nullable=True)

    # ==================== Timing ====================
    started_at = Column(DateTime(timezone=True), nullable=True)     # pending→running. Display/duration only — NOT the sort key.
    completed_at = Column(DateTime(timezone=True), nullable=True)   # Terminal timestamp (name matches WorkflowScheduleRun).
    duration_seconds = Column(Float, nullable=True)

    # ==================== Snapshots ====================
    # Both size-capped at the persist layer (PR-2); never the unbounded
    # node-level event firehose (that stays in Redis). none_as_null=True so
    # a no-output run stores SQL NULL (not JSON 'null') — keeps the Track C
    # "does this run have an output?" check (output_summary IS NOT NULL) honest.
    input_snapshot = Column(JSONB(none_as_null=True), nullable=True)
    output_summary = Column(JSONB(none_as_null=True), nullable=True)

    # ==================== Timestamps ====================
    # tz-aware DB-side default (the composer_interrupt_audit flavor),
    # intentionally NOT the schedule-run naive datetime.utcnow.
    created_at = Column(
        DateTime(timezone=True),
        server_default=text("CURRENT_TIMESTAMP"),
        nullable=False,
    )  # Always non-null, monotonic → the history ORDER BY column.
    updated_at = Column(
        DateTime(timezone=True),
        server_default=text("CURRENT_TIMESTAMP"),
        onupdate=text("CURRENT_TIMESTAMP"),
        nullable=False,
    )  # Last transition; the reconciliation sweeper (PR-2) keys off this.

    # ==================== Table Constraints & Indexes ====================
    # Note: the single UNIQUE(run_id) index is created by `unique=True`
    # above. The two composite history indexes are declared here (created
    # by create_all) and re-asserted idempotently by the migration script
    # `py/migrations/schema/add_workflow_runs.py` for the non-startup path.
    __table_args__ = (
        ForeignKeyConstraint(
            ["mcp_invocation_id", "organization_id"],
            ["mcp_invocations.id", "mcp_invocations.organization_id"],
            name="fk_workflow_runs_mcp_invocation_org",
        ),
        ForeignKeyConstraint(
            ["mcp_server_id", "organization_id"],
            ["mcp_servers.id", "mcp_servers.organization_id"],
            name="fk_workflow_runs_mcp_server_org",
        ),
        ForeignKeyConstraint(
            ["mcp_service_principal_id", "organization_id"],
            ["mcp_servers.id", "mcp_servers.organization_id"],
            name="fk_workflow_runs_mcp_principal_org",
        ),
        ForeignKeyConstraint(
            ["mcp_key_id", "mcp_server_id", "organization_id"],
            [
                "mcp_server_api_keys.id",
                "mcp_server_api_keys.server_id",
                "mcp_server_api_keys.organization_id",
            ],
            name="fk_workflow_runs_mcp_key_server_org",
        ),
        ForeignKeyConstraint(
            ["mcp_oauth_grant_id", "mcp_server_id", "organization_id"],
            [
                "mcp_oauth_grants.id",
                "mcp_oauth_grants.server_id",
                "mcp_oauth_grants.organization_id",
            ],
            name="fk_workflow_runs_mcp_grant_server_org",
        ),
        CheckConstraint(
            "status IN ('pending','running','succeeded','failed',"
            "'cancelled','interrupted','skipped')",
            name="check_workflow_run_status",
        ),
        CheckConstraint(
            "trigger_type IN ('manual','api_key','scheduled','composer','mcp','project')",
            name="check_workflow_run_trigger_type",
        ),
        CheckConstraint(
            "(trigger_type = 'mcp' AND mcp_invocation_id IS NOT NULL "
            "AND mcp_server_id IS NOT NULL AND mcp_service_principal_id = mcp_server_id "
            "AND mcp_tool_id IS NOT NULL AND correlation_id IS NOT NULL "
            "AND ((mcp_key_id IS NOT NULL AND mcp_oauth_grant_id IS NULL) OR "
            "(mcp_key_id IS NULL AND mcp_oauth_grant_id IS NOT NULL))) OR "
            "(trigger_type <> 'mcp' AND mcp_invocation_id IS NULL AND mcp_server_id IS NULL "
            "AND mcp_service_principal_id IS NULL AND mcp_tool_id IS NULL "
            "AND mcp_key_id IS NULL AND mcp_oauth_grant_id IS NULL AND correlation_id IS NULL)",
            name="check_workflow_run_mcp_attribution",
        ),
        # Project-endpoint runs. A project run satisfies the MCP constraint's
        # "everything NULL" branch above, so this is its own all-or-nothing
        # bundle. Kept in sync with migrations/schema/add_projects_runtime.py.
        CheckConstraint(
            "(trigger_type = 'project' AND project_request_log_id IS NOT NULL "
            "AND project_id IS NOT NULL AND project_endpoint_id IS NOT NULL "
            "AND project_correlation_id IS NOT NULL) OR "
            "(trigger_type <> 'project' AND project_request_log_id IS NULL "
            "AND project_id IS NULL AND project_endpoint_id IS NULL "
            "AND project_external_user_id IS NULL AND project_correlation_id IS NULL)",
            name="check_workflow_run_project_attribution",
        ),
        # P0: per-workflow history — WHERE workflow_id ORDER BY created_at DESC
        Index(
            "idx_workflow_runs_workflow_created",
            "workflow_id", "created_at",
        ),
        # P0: org-wide history — WHERE organization_id ORDER BY created_at DESC
        Index(
            "idx_workflow_runs_org_created",
            "organization_id", "created_at",
        ),
        Index(
            "uq_workflow_runs_mcp_invocation",
            "mcp_invocation_id",
            unique=True,
            postgresql_where=text("mcp_invocation_id IS NOT NULL"),
        ),
        Index("idx_workflow_runs_mcp_server_created", "mcp_server_id", "created_at"),
        {"comment": "Durable per-run history for all workflow executions "
                    "(ad-hoc, api, scheduled; composer test-runs future)."},
    )

    def __repr__(self) -> str:
        return (
            f"<WorkflowRun(run_id={self.run_id!r}, "
            f"trigger={self.trigger_type!r}, status={self.status!r})>"
        )
