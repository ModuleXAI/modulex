"""
System API Endpoints
"""
import logging as _logging
startup_log = _logging.getLogger(__name__)

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
import logging
from typing import Dict, Any, List
from datetime import datetime
from pydantic import BaseModel
import pytz

from ..core.database import AsyncSessionLocal

router = APIRouter(prefix="/system", tags=["System"])

logger = logging.getLogger(__name__)


async def run_migrations():
    """Create and reconcile the local schema before serving the application."""
    from ..core.database import engine
    from ..models import Base
    from sqlalchemy import text as sa_text

    # Serialize startup schema changes on a dedicated connection.
    lock_conn = None
    _MIGRATION_LOCK_KEY = 991001
    try:
        lock_conn = await engine.connect()
        await lock_conn.scalar(
            sa_text("SELECT pg_advisory_lock(:k)"), {"k": _MIGRATION_LOCK_KEY}
        )
        async with engine.begin() as conn:
            # Step 1: Create pgvector extension (required for embeddings)
            startup_log.debug("Local schema initialization step")
            await conn.execute(sa_text("CREATE EXTENSION IF NOT EXISTS vector"))

            # Existing workflow tables need tenant-composite unique indexes before
            # PostgreSQL can create the new MCP tables and their composite foreign keys.
            from migrations.schema.add_mcp_publishing import prepare_mcp_tenancy_constraints
            await prepare_mcp_tenancy_constraints(conn)

            # Step 2: Create all tables and indexes from model definitions
            startup_log.debug("Local schema initialization step")
            await conn.run_sync(Base.metadata.create_all)
            await conn.execute(sa_text(
                "CREATE UNIQUE INDEX IF NOT EXISTS users_single_instance_admin "
                "ON users(role) WHERE role='INSTANCE_ADMIN'"
            ))

            from migrations.schema.add_mcp_workflow_scope import (
                run_migration_on_connection as run_mcp_workflow_scope_migration,
            )

            await run_mcp_workflow_scope_migration(conn)

            startup_log.debug("Local schema initialization step")
            await _add_trigger_node_column(conn)

            startup_log.debug("Local schema initialization step")
            await _ensure_webhook_trigger_indexes(conn)

        # Step 4: Sync missing indexes (handles indexes added after initial table creation)
        startup_log.debug("Local schema initialization step")
        from migrations.schema.sync_indexes import sync_missing_indexes
        await sync_missing_indexes()

        # Step 5: Enforce the single-default-credential invariant (dedupe + partial unique
        # index). Runs in its OWN transaction (NOT the create_all block above) so a failure
        # can never roll back schema creation — cf. the startup atomic-rollback footgun where
        # a backfill error rolled back the same transaction's ADD COLUMNs.
        startup_log.debug("Local schema initialization step")
        await _ensure_single_default_credential(engine)

        startup_log.debug("Local schema initialization step")

    finally:
        # Release the advisory lock so the next deploy's replicas can migrate. The lock is also
        # released automatically when lock_conn closes / the backend session ends.
        if lock_conn is not None:
            try:
                await lock_conn.execute(
                    sa_text("SELECT pg_advisory_unlock(:k)"), {"k": _MIGRATION_LOCK_KEY}
                )
            except Exception:
                pass
            await lock_conn.close()


async def _ensure_webhook_trigger_indexes(conn):
    """Indexes for the public webhook lookup.

    `create_all` builds the table and its declared indexes on a fresh database, but never alters an
    existing one — and this lookup runs on every inbound call from the internet, unauthenticated,
    before any tenant is known. A sequential scan there is not a slow query, it is the shape of a
    denial of service.

    Idempotent, and separate from the model definition because that is the only way an existing
    deployment gets them.
    """
    from sqlalchemy import text as sa_text
    await conn.execute(sa_text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_workflow_webhook_triggers_token "
        "ON workflow_webhook_triggers (token)"
    ))
    await conn.execute(sa_text(
        "CREATE INDEX IF NOT EXISTS ix_workflow_webhook_active_token "
        "ON workflow_webhook_triggers (token, is_active)"
    ))


async def _add_trigger_node_column(conn):
    """Record which trigger node a run entered through.

    Idempotent, nullable, and deliberately NOT added to the `trigger_type` CheckConstraint: that
    column records the CALLER and its allowed values are welded to three attribution constraints,
    so widening it to also mean "which node" would require touching all three to express something
    they were never about.
    """
    from sqlalchemy import text as sa_text
    await conn.execute(sa_text(
        "ALTER TABLE workflow_runs ADD COLUMN IF NOT EXISTS trigger_node_id VARCHAR(64)"
    ))


async def _ensure_single_default_credential(engine):
    """Enforce 'at most one default credential per (org, integration_name, integration_type)'.

    The single-default invariant used to be app-logic-only (no DB backstop). Concurrent
    create/set-default races — and the knowledge-base path that stamped is_default=True on
    EVERY 'modulexdb' credential — could leave two is_default=True rows for the same
    (organization_id, integration_name, integration_type). The resolver's
    scalar_one_or_none() then raised MultipleResultsFound → a hard 500 on every credential
    resolution for that integration until manual repair.

    This runs in its OWN transaction so a failure can never roll back the schema-creation
    block in run_migrations(). It (1) collapses any existing duplicate defaults — keeping the
    newest valid one per group — then (2) creates a PARTIAL unique index as the durable
    backstop (non-default rows stay unconstrained). Fully idempotent.
    """
    from sqlalchemy import text as sa_text
    try:
        async with engine.begin() as conn:
            # 1) Dedupe: keep the newest is_valid default per group; unset is_default on the rest.
            #    Must precede the unique-index creation or the CREATE would fail on existing dups.
            await conn.execute(sa_text(
                """
                WITH ranked AS (
                    SELECT id,
                           row_number() OVER (
                               PARTITION BY organization_id, integration_name, integration_type
                               ORDER BY is_valid DESC, created_at DESC
                           ) AS rn
                    FROM organization_integration_credentials
                    WHERE is_default = true
                )
                UPDATE organization_integration_credentials AS c
                SET is_default = false
                FROM ranked
                WHERE c.id = ranked.id AND ranked.rn > 1
                """
            ))
            # 2) Durable backstop. Partial unique index → a second is_default=True for the same
            #    triple now fails at the DB level instead of silently corrupting resolution.
            await conn.execute(sa_text(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS uq_org_integration_creds_one_default
                ON organization_integration_credentials
                    (organization_id, integration_name, integration_type)
                WHERE is_default
                """
            ))
        startup_log.debug("Local schema initialization step")
    except Exception as e:
        # Non-critical for startup; resolver also degrades safely via .limit(1) (see
        # CredentialResolutionService._get_default_credential).
        startup_log.warning("Local schema initialization step")


async def setup_procrastinate_schema():
    from ..core.database import engine
    from sqlalchemy import text
    from procrastinate.schema import SchemaManager

    async with engine.begin() as conn:
        await conn.execute(text("SELECT pg_advisory_xact_lock(991002)"))
        if await conn.scalar(text("SELECT to_regclass('public.procrastinate_jobs')")):
            if not await conn.scalar(text(
                "SELECT EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace n "
                "ON n.oid = p.pronamespace WHERE n.nspname = 'public' "
                "AND p.proname = 'procrastinate_defer_periodic_job_v3')"
            )):
                raise RuntimeError("Incompatible queue schema. Apply the Procrastinate 3.12 migrations.")
            return
        schema = SchemaManager(connector=None).get_schema()
        raw = await conn.get_raw_connection()
        await raw.driver_connection.execute(schema)


async def run_startup_sequence():
    """Prepare a self-hosted database before admitting any traffic."""
    from migrations.schema.add_org_file_content_version import run_migration as add_file_version
    from migrations.schema.add_mcp_gateway import run_migration as add_gateway
    from migrations.schema.add_mcp_publishing import run_migration as add_publishing
    from migrations.schema.add_mcp_workflow_scope import run_migration as add_scope
    from migrations.schema.add_projects_runtime import run_migration as add_projects
    from migrations.schema.scope_file_names_per_external_user import run_migration as scope_files
    from migrations.sync.sync_integration_catalog import sync_integration_catalog
    from migrations.sync.sync_oauth_providers import sync_oauth_providers
    from migrations.sync.sync_workflow_builder_details import sync_workflow_builder_details
    from app.services.mcp.readiness import set_mcp_schema_ready
    from app.services.mcp.reconciliation import (
        reconcile_expired_mcp_invocations, reconcile_mcp_workflow_publications,
    )
    from app.services.projects.readiness import set_projects_schema_ready
    from app.services.workflow_run_service import reconcile_stale_runs

    set_mcp_schema_ready(False)
    set_projects_schema_ready(False)
    await run_migrations()
    await setup_procrastinate_schema()
    await add_file_version()
    await add_publishing()
    await add_scope()
    await add_gateway()
    await add_projects()
    await scope_files()
    set_mcp_schema_ready(True)
    set_projects_schema_ready(True)
    await sync_integration_catalog()
    await sync_oauth_providers()
    await sync_workflow_builder_details()
    await reconcile_expired_mcp_invocations()
    await reconcile_mcp_workflow_publications()
    await reconcile_stale_runs()


@router.get("/health")
async def health_check():
    """Check required storage and queue connections without returning diagnostics."""
    import asyncio
    from sqlalchemy import text
    from ..core.redis_client import redis_client
    try:
        async with asyncio.timeout(1.5):
            async with AsyncSessionLocal() as db:
                await db.execute(text("SELECT 1"))
            if not await redis_client.ping():
                raise RuntimeError
    except Exception:
        return JSONResponse({"status": "unavailable"}, status_code=503,
                            headers={"Cache-Control": "no-store"})
    return JSONResponse({"status": "healthy"}, headers={"Cache-Control": "no-store"})


@router.get("/health/mcp")
async def mcp_health_check():
    """Deployment probe for this replica's inbound MCP schema readiness."""
    from app.services.mcp.readiness import is_mcp_schema_ready

    ready = is_mcp_schema_ready()
    return JSONResponse(
        {"status": "ready" if ready else "unavailable"},
        status_code=200 if ready else 503,
        headers={"Cache-Control": "no-store", "Retry-After": "30" if not ready else "0"},
    )


# ==================== Timezone Configuration ====================

# Popular timezones grouped by region
POPULAR_TIMEZONES = {
    "UTC": [
        {"value": "UTC", "label": "UTC (Coordinated Universal Time)", "offset": "+00:00"}
    ],
    "Europe": [
        {"value": "Europe/Istanbul", "label": "Istanbul (Turkey)", "offset": "+03:00"},
        {"value": "Europe/London", "label": "London (UK)", "offset": "+00:00"},
        {"value": "Europe/Paris", "label": "Paris (France)", "offset": "+01:00"},
        {"value": "Europe/Berlin", "label": "Berlin (Germany)", "offset": "+01:00"},
        {"value": "Europe/Moscow", "label": "Moscow (Russia)", "offset": "+03:00"},
        {"value": "Europe/Amsterdam", "label": "Amsterdam (Netherlands)", "offset": "+01:00"},
    ],
    "America": [
        {"value": "America/New_York", "label": "New York (EST/EDT)", "offset": "-05:00"},
        {"value": "America/Los_Angeles", "label": "Los Angeles (PST/PDT)", "offset": "-08:00"},
        {"value": "America/Chicago", "label": "Chicago (CST/CDT)", "offset": "-06:00"},
        {"value": "America/Denver", "label": "Denver (MST/MDT)", "offset": "-07:00"},
        {"value": "America/Toronto", "label": "Toronto (Canada)", "offset": "-05:00"},
        {"value": "America/Sao_Paulo", "label": "São Paulo (Brazil)", "offset": "-03:00"},
    ],
    "Asia": [
        {"value": "Asia/Tokyo", "label": "Tokyo (Japan)", "offset": "+09:00"},
        {"value": "Asia/Shanghai", "label": "Shanghai (China)", "offset": "+08:00"},
        {"value": "Asia/Singapore", "label": "Singapore", "offset": "+08:00"},
        {"value": "Asia/Dubai", "label": "Dubai (UAE)", "offset": "+04:00"},
        {"value": "Asia/Seoul", "label": "Seoul (South Korea)", "offset": "+09:00"},
        {"value": "Asia/Hong_Kong", "label": "Hong Kong", "offset": "+08:00"},
        {"value": "Asia/Kolkata", "label": "Mumbai/Kolkata (India)", "offset": "+05:30"},
    ],
    "Pacific": [
        {"value": "Pacific/Auckland", "label": "Auckland (New Zealand)", "offset": "+12:00"},
        {"value": "Australia/Sydney", "label": "Sydney (Australia)", "offset": "+10:00"},
        {"value": "Australia/Melbourne", "label": "Melbourne (Australia)", "offset": "+10:00"},
    ],
    "Africa": [
        {"value": "Africa/Cairo", "label": "Cairo (Egypt)", "offset": "+02:00"},
        {"value": "Africa/Johannesburg", "label": "Johannesburg (South Africa)", "offset": "+02:00"},
    ]
}


class TimezoneOption(BaseModel):
    """Single timezone option."""
    value: str
    label: str
    offset: str


class TimezoneGroup(BaseModel):
    """Timezone group with region name."""
    region: str
    timezones: List[TimezoneOption]


class TimezoneListResponse(BaseModel):
    """Response with all available timezones."""
    popular: List[TimezoneGroup]
    all_timezones: List[str]


@router.get(
    "/timezones",
    response_model=TimezoneListResponse,
    summary="Get available timezones",
    description="Get list of popular and all available timezones for schedule configuration."
)
async def get_timezones():
    """
    Get available timezones (public endpoint).

    Returns:
    - popular: Grouped popular timezones with labels and offsets
    - all_timezones: Complete list of all pytz timezone names
    """
    # Build popular timezones response
    popular_groups = []
    for region, timezones in POPULAR_TIMEZONES.items():
        popular_groups.append(TimezoneGroup(
            region=region,
            timezones=[TimezoneOption(**tz) for tz in timezones]
        ))

    # Get all available timezones
    all_tz = sorted(pytz.all_timezones)

    return TimezoneListResponse(
        popular=popular_groups,
        all_timezones=all_tz
    )


@router.get(
    "/timezones/search",
    response_model=List[TimezoneOption],
    summary="Search timezones",
    description="Search for timezones by name or city."
)
async def search_timezones(
    q: str = Query(..., min_length=2, description="Search query (city or timezone name)")
):
    """Search for timezones matching the query (public endpoint)."""
    query = q.lower()
    results = []

    # Search in all timezones
    for tz_name in pytz.all_timezones:
        if query in tz_name.lower():
            try:
                tz = pytz.timezone(tz_name)
                # Get current offset
                now = datetime.now(tz)
                offset = now.strftime('%z')
                offset_formatted = f"{offset[:3]}:{offset[3:]}"

                # Create label from timezone name
                parts = tz_name.split('/')
                if len(parts) > 1:
                    label = f"{parts[-1].replace('_', ' ')} ({parts[0]})"
                else:
                    label = tz_name

                results.append(TimezoneOption(
                    value=tz_name,
                    label=label,
                    offset=offset_formatted
                ))
            except Exception:
                continue

    # Limit results
    return results[:20]
