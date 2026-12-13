"""System health-check endpoints.

These endpoints expose deep diagnostics for the OAuth subsystem (and, over
time, other subsystems). They are read-only, API-key gated, and intended
to be consumed by external schedulers (GitHub Actions cron, Azure Monitor
scheduled query alerts, etc.).

Adding a new check:
1. Write a function returning ``CheckResult``.
2. Append it to the ``checks`` list inside ``oauth_health_check`` (or a
   future endpoint focused on a different subsystem).
That is the whole extension surface — no schema, workflow, or renderer
changes are required.
"""
from __future__ import annotations

import hmac
import logging
from datetime import datetime, timezone
from enum import Enum
from typing import Any, AsyncGenerator

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import _get_secret, settings
from app.core.database import AsyncSessionLocal
from app.integrations.package_loader import discover_package_integrations
from app.models.credential import ModuleXOAuthProvider
from app.models.integration import IntegrationCatalog

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/system/health", tags=["Health"])


# Integrations that historically lived as filesystem JSON only and are
# expected to appear in integration_catalog without being in the
# modulex_integrations package. Anything in this set is exempt from the
# "ghost in catalog" warning.
LEGACY_FILESYSTEM_TOOLS: set[str] = {"mcp_server"}


# ============================================================================
# Models
# ============================================================================

class CheckStatus(str, Enum):
    PASS = "pass"
    WARN = "warn"
    FAIL = "fail"


class CheckResult(BaseModel):
    name: str
    status: CheckStatus
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)
    suggestion: str | None = None


class HealthReport(BaseModel):
    schema_version: int = 1
    overall: str  # "healthy" | "warning" | "unhealthy"
    generated_at: datetime
    checks: list[CheckResult]


# ============================================================================
# Helpers
# ============================================================================

async def _get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        yield session


def _verify_health_api_key(api_key: str | None) -> None:
    """Constant-time comparison against the configured health-check API key."""
    expected = settings.HEALTH_CHECK_API_KEY
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="HEALTH_CHECK_API_KEY not configured on this deployment",
        )
    if not api_key or not hmac.compare_digest(api_key, expected):
        raise HTTPException(status_code=401, detail="Invalid health check API key")


def _find_oauth_env_var_names(
    auth_schemas: list[dict[str, Any]] | None,
) -> tuple[str | None, str | None]:
    """Return ``(client_id_var, client_secret_var)`` from the first oauth2 schema.

    Mirrors the substring-match heuristic used by
    ``sync_oauth_providers.extract_oauth2_providers``. If the package's
    manifest convention changes both sites need to update together.
    """
    for schema in auth_schemas or []:
        if (schema or {}).get("auth_type") != "oauth2":
            continue
        cid: str | None = None
        cs: str | None = None
        for var in schema.get("setup_environment_variables", []) or []:
            name = var.get("name", "")
            if "CLIENT_ID" in name:
                cid = name
            elif "CLIENT_SECRET" in name:
                cs = name
        return cid, cs
    return None, None


# ============================================================================
# Checks
# ============================================================================

async def check_package_catalog_parity(db: AsyncSession) -> CheckResult:
    """Every modulex_integrations tool should be in integration_catalog."""
    try:
        package_names = set(discover_package_integrations().keys())
    except Exception as exc:
        return CheckResult(
            name="package_catalog_parity",
            status=CheckStatus.FAIL,
            summary="Package integration discovery failed",
            details={"error": repr(exc)},
            suggestion=(
                "modulex_integrations is missing or broken. Verify the pin in "
                "pyproject.toml and the deployment install logs."
            ),
        )

    result = await db.execute(
        select(IntegrationCatalog.name).where(
            IntegrationCatalog.integration_type == "tool"
        )
    )
    catalog_names = {row[0] for row in result.all()}

    missing_in_catalog = sorted(package_names - catalog_names)
    ghost_in_catalog = sorted(
        catalog_names - package_names - LEGACY_FILESYSTEM_TOOLS
    )

    base_details: dict[str, Any] = {
        "package_count": len(package_names),
        "catalog_count": len(catalog_names),
        "legacy_allowed": sorted(LEGACY_FILESYSTEM_TOOLS),
    }

    if missing_in_catalog:
        return CheckResult(
            name="package_catalog_parity",
            status=CheckStatus.FAIL,
            summary=(
                f"{len(missing_in_catalog)} package tools missing from "
                f"integration_catalog"
            ),
            details={**base_details, "missing_in_catalog": missing_in_catalog},
            suggestion=(
                "sync_integration_catalog likely failed at startup. Check the "
                "container's 'Syncing integration catalog' phase logs."
            ),
        )
    if ghost_in_catalog:
        return CheckResult(
            name="package_catalog_parity",
            status=CheckStatus.WARN,
            summary=(
                f"{len(ghost_in_catalog)} catalog entries not in current "
                f"package (likely removed integrations)"
            ),
            details={**base_details, "ghost_in_catalog": ghost_in_catalog},
            suggestion=(
                "These were removed from the package but linger in the catalog "
                "table. The next sync should clear them; investigate if they persist."
            ),
        )
    return CheckResult(
        name="package_catalog_parity",
        status=CheckStatus.PASS,
        summary=f"All {len(package_names)} package tools present in catalog",
        details=base_details,
    )


async def check_oauth_providers_completeness(db: AsyncSession) -> CheckResult:
    """OAuth2 integrations with KV secrets must appear in modulex_oauth_providers.

    Splits missing entries into three buckets:
      * ``missing_with_secret``  → sync bug (loud failure — this is exactly
        the bug class PR #25/#26 closed; recurrence means a regression).
      * ``missing_no_secret``    → credential not configured yet (info only).
      * ``schema_missing_vars``  → package manifest doesn't declare CLIENT_ID
        / CLIENT_SECRET env vars (package-side fix needed).
    """
    result = await db.execute(
        select(IntegrationCatalog.name, IntegrationCatalog.auth_schemas).where(
            IntegrationCatalog.integration_type == "tool"
        )
    )
    catalog_rows = result.all()

    oauth_candidates: list[tuple[str, list[dict[str, Any]] | None]] = []
    for name, auth_schemas in catalog_rows:
        if any(
            (s or {}).get("auth_type") == "oauth2"
            for s in (auth_schemas or [])
        ):
            oauth_candidates.append((name, auth_schemas))

    result = await db.execute(select(ModuleXOAuthProvider.provider_name))
    existing_providers = {row[0] for row in result.all()}

    missing_with_secret: list[dict[str, Any]] = []
    missing_no_secret: list[dict[str, Any]] = []
    schema_missing_vars: list[dict[str, Any]] = []

    for name, auth_schemas in oauth_candidates:
        if name in existing_providers:
            continue
        cid_var, cs_var = _find_oauth_env_var_names(auth_schemas)
        if not cid_var or not cs_var:
            schema_missing_vars.append({
                "name": name,
                "client_id_var": cid_var,
                "client_secret_var": cs_var,
            })
            continue
        cid_value = _get_secret(cid_var, "")
        cs_value = _get_secret(cs_var, "")
        if cid_value and cs_value:
            missing_with_secret.append({"name": name, "client_id_var": cid_var})
        else:
            missing_no_secret.append({"name": name, "client_id_var": cid_var})

    details: dict[str, Any] = {
        "oauth_candidates_count": len(oauth_candidates),
        "existing_providers_count": len(existing_providers),
        "missing_with_secret": missing_with_secret,
        "missing_no_secret": missing_no_secret,
        "schema_missing_vars": schema_missing_vars,
    }

    if missing_with_secret:
        return CheckResult(
            name="oauth_providers_completeness",
            status=CheckStatus.FAIL,
            summary=(
                f"{len(missing_with_secret)} providers have credentials in "
                f"Key Vault but no DB row — sync regression"
            ),
            details=details,
            suggestion=(
                "Check sync_oauth_providers startup logs. After PR #25/#26 this "
                "should not recur; if it does, extract_oauth2_providers filter "
                "regressed or _get_secret is failing silently."
            ),
        )
    if schema_missing_vars:
        return CheckResult(
            name="oauth_providers_completeness",
            status=CheckStatus.WARN,
            summary=(
                f"{len(schema_missing_vars)} oauth2 schemas don't declare "
                f"CLIENT_ID/CLIENT_SECRET env var names"
            ),
            details=details,
            suggestion=(
                "Open an issue on modulex_integrations: these manifests need "
                "setup_environment_variables entries containing CLIENT_ID/SECRET."
            ),
        )
    return CheckResult(
        name="oauth_providers_completeness",
        status=CheckStatus.PASS,
        summary=(
            f"All KV-configured OAuth providers are in DB "
            f"(in-DB: {len(existing_providers)}, "
            f"awaiting-secret: {len(missing_no_secret)})"
        ),
        details=details,
    )


def check_settings_class_obsolete_attrs() -> CheckResult:
    """Settings should no longer declare per-OAuth-provider attributes.

    After PR #26 the sync routes through ``_get_secret`` directly. Any
    remaining ``<PROVIDER>_OAUTH2_CLIENT_ID/SECRET`` attributes on Settings
    are tech debt; they should be removed in a cleanup PR.
    """
    obsolete = sorted(
        attr for attr in dir(settings)
        if attr.endswith("_OAUTH2_CLIENT_ID")
        or attr.endswith("_OAUTH2_CLIENT_SECRET")
    )

    if obsolete:
        return CheckResult(
            name="settings_class_obsolete_attrs",
            status=CheckStatus.WARN,
            summary=(
                f"{len(obsolete)} OAuth attributes still declared on Settings "
                f"(obsolete after PR #26)"
            ),
            details={"obsolete_attrs": obsolete},
            suggestion=(
                "Plan a cleanup PR to remove these from app/core/config.py. "
                "Sync no longer depends on them — they are pure tech debt."
            ),
        )
    return CheckResult(
        name="settings_class_obsolete_attrs",
        status=CheckStatus.PASS,
        summary="No obsolete OAuth attrs declared on Settings class",
    )


# ============================================================================
# Orchestrator + Endpoint
# ============================================================================

def _aggregate_overall(checks: list[CheckResult]) -> str:
    if any(c.status == CheckStatus.FAIL for c in checks):
        return "unhealthy"
    if any(c.status == CheckStatus.WARN for c in checks):
        return "warning"
    return "healthy"


@router.get("/oauth", response_model=HealthReport)
async def oauth_health_check(
    x_health_api_key: str | None = Header(
        default=None, alias="X-Health-API-Key"
    ),
    db: AsyncSession = Depends(_get_db),
) -> HealthReport:
    """Run OAuth subsystem health checks.

    Auth: ``X-Health-API-Key`` header must match
    ``Settings.HEALTH_CHECK_API_KEY``. Read-only; intended for CI/CD or
    Azure Monitor scheduled callers.
    """
    _verify_health_api_key(x_health_api_key)

    checks = [
        await check_package_catalog_parity(db),
        await check_oauth_providers_completeness(db),
        check_settings_class_obsolete_attrs(),
    ]

    overall = _aggregate_overall(checks)
    if overall != "healthy":
        logger.warning(
            "OAuth health check status=%s checks=%s",
            overall,
            [(c.name, c.status.value) for c in checks],
        )

    return HealthReport(
        overall=overall,
        generated_at=datetime.now(timezone.utc),
        checks=checks,
    )
