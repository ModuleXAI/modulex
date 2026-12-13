"""
Credentials Router

Provides endpoints for managing organization credentials.

Endpoints:
- GET /credentials - List credentials
- GET /credentials/{credential_id} - Get credential details
- POST /credentials - Create new credential
- PUT /credentials/{credential_id} - Update credential
- DELETE /credentials/{credential_id} - Delete credential
- POST /credentials/{credential_id}/test - Test credential
- GET /credentials/{credential_id}/usage - Get usage statistics
- GET /credentials/{credential_id}/audit - Get audit logs
- POST /credentials/oauth2/initiate - Initiate OAuth2 flow
- GET /credentials/oauth2/callback - OAuth2 callback
- POST /credentials/{credential_id}/oauth2/refresh - Refresh OAuth2 token
"""

from typing import List, Optional, Dict, Any, AsyncGenerator
from datetime import datetime
import uuid
from uuid import UUID
from urllib.parse import urlencode
import asyncio
import json
import logging
from fastapi import APIRouter, Query, HTTPException, Depends, Request, BackgroundTasks
from fastapi.responses import StreamingResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_

from app.core.config import settings
from app.core.database import get_db
from app.core.auth import (
    session_digest,
    organization_admin_required,
    AuthResult
)
from app.services.credential_service import (
    CredentialService,
    CredentialServiceError,
    CredentialNotFoundError,
    CredentialAccessDeniedError,
    CredentialValidationError,
    strip_envvar_prefix,
    canonicalize_secret_field,
)
from app.services.oauth2_service import (
    OAuth2Service,
    OAuth2ServiceError,
    OAuth2RefreshError,
)
from app.models.integration import IntegrationCatalog
from app.models.credential import OrganizationIntegrationCredential


router = APIRouter(prefix="/credentials", tags=["credentials"])

# Public router for health check (no auth required)
public_router = APIRouter(prefix="/credentials", tags=["credentials-public"])

logger = logging.getLogger(__name__)


def _build_oauth_frontend_redirect(
    *,
    status: str,
    integration: Optional[str] = None,
    credential_id: Optional[Any] = None,
    error_code: Optional[str] = None,
    message: Optional[str] = None,
) -> str:
    """Build the frontend OAuth callback URL with status query params (hybrid pattern)."""
    params: Dict[str, str] = {"status": status}
    if integration:
        params["integration"] = integration
    if credential_id:
        params["credential_id"] = str(credential_id)
    if error_code:
        params["error_code"] = error_code
    if message:
        # Truncate long provider error messages to keep URL within typical limits.
        params["message"] = message[:500]
    return (
        f"{settings.OAUTH_FRONTEND_REDIRECT_BASE.rstrip('/')}"
        f"{settings.OAUTH_FRONTEND_CALLBACK_PATH}"
        f"?{urlencode(params)}"
    )


# ────────────── Phase 1b: composer auto-resume from OAuth callback ──────────────

async def _try_composer_auto_resume(
    background_tasks,
    flow_data: Optional[Dict[str, Any]],
    *,
    response: Dict[str, Any],
) -> Optional[str]:
    """If `flow_data` carries composer linkage, race-safely schedule a
    composer auto-resume after the OAuth callback completes.

    Reuses the Phase 0 three-layer resume guard (composer_resume_service
    `check_resume_authorization` + redis_event_service
    `clear_composer_pending_request`), so the OAuth callback path is
    indistinguishable from a normal POST /composer/chat/{cid}/resume
    from a concurrency perspective. If the chat was resumed elsewhere
    (FE-fired skip, another tab, etc.) the helper logs and returns
    silently — credential is still persisted, just no auto-resume.

    Args:
        background_tasks: FastAPI BackgroundTasks (for scheduling the
            resume after the callback's HTTP response is sent).
        flow_data: OAuth state dict retrieved from Redis. May be None
            (e.g., provider error before state lookup) — in that case
            the helper is a no-op.
        response: the UserInputResponse dict to deliver to the paused
            tool (either CredentialAddedResponse or
            CredentialFailedResponse, serialized via .model_dump()).

    Returns:
        The `new_run_id` (UUID string) when a resume was scheduled,
        else None. The callback handler uses this to thread the new
        run id into the OAuth redirect URL so the FE landing page
        can postMessage it to the chat-detail parent for SSE
        subscription on the post-resume channel.
    """
    if flow_data is None:
        return None

    composer_chat_id = flow_data.get("composer_chat_id")
    composer_request_id = flow_data.get("composer_request_id")
    if not composer_chat_id or not composer_request_id:
        return None  # not a composer-linked OAuth flow

    composer_user_id = flow_data.get("composer_user_id")
    composer_org_id = flow_data.get("organization_id")
    composer_llm_config = flow_data.get("composer_llm_config")
    if not (composer_user_id and composer_org_id and composer_llm_config):
        logger.warning(
            "[OAuth callback] Composer linkage present but missing "
            "required fields (user_id=%s, org_id=%s, llm_config=%s); "
            "skipping auto-resume for request_id=%s",
            bool(composer_user_id), bool(composer_org_id),
            bool(composer_llm_config), composer_request_id,
        )
        return None

    # Late imports to avoid pulling composer/langchain dependencies into
    # this module's import graph for the non-composer OAuth path.
    from app.services.composer.composer_resume_service import (
        ResumeGuardResult,
        check_resume_authorization,
        resume_composer_in_background,
    )
    from app.services.redis_event_service import get_redis_service
    from app.core.database import async_session_maker

    redis_service = await get_redis_service()

    # Phase 0 layers 1+2: read-only authorization check (pending key
    # exists AND request_id matches AND the user is the chat creator).
    guard_result = await check_resume_authorization(
        redis_service=redis_service,
        chat_id=composer_chat_id,
        request_id=composer_request_id,
        user_id=composer_user_id,
    )
    if guard_result != ResumeGuardResult.AUTHORIZED:
        logger.info(
            "[OAuth callback] Composer auto-resume skipped — "
            "chat_id=%s request_id=%s guard_result=%s "
            "(chat may have been resumed elsewhere)",
            composer_chat_id, composer_request_id, guard_result,
        )
        return None

    # Layer 3: atomic CAS-delete via WATCH/MULTI/EXEC. If the FE
    # already fired a parallel resume (e.g., popup-close → skip),
    # exactly one path wins and the other becomes a no-op.
    won_race = await redis_service.clear_composer_pending_request(
        composer_chat_id,
        expected_request_id=composer_request_id,
    )
    if not won_race:
        logger.info(
            "[OAuth callback] Composer auto-resume lost CAS race — "
            "chat_id=%s request_id=%s (FE-fired resume won)",
            composer_chat_id, composer_request_id,
        )
        return None

    new_run_id = str(uuid.uuid4())

    # Phase 1b Option A: signal the FE that the run_id is swapping BEFORE
    # scheduling the new run. The FE is still subscribed to the OLD run's
    # SSE channel (workflow:run:{old_run_id}:events); publishing a
    # `run_resumed` event there lets the FE close the old EventSource and
    # open a fresh one on `new_run_id` to consume the post-resume agent
    # output. The OLD run_id is the chat's current `running_id` (set when
    # the run that called `request_credential` started; preserved across
    # the interrupt). If we can't look it up (e.g., chat deleted between
    # popup open and callback), we log and continue — the resume itself
    # still proceeds; only the FE-side SSE swap is lost.
    try:
        from sqlalchemy import select
        from app.models.composer_chat import ComposerChat
        async with async_session_maker() as db:
            row = await db.execute(
                select(ComposerChat.running_id).where(
                    ComposerChat.id == uuid.UUID(composer_chat_id)
                )
            )
            old_run_id = row.scalar_one_or_none()
        if old_run_id:
            await redis_service.publish_event(
                str(old_run_id),
                {"type": "run_resumed", "new_run_id": new_run_id},
            )
            logger.info(
                "[OAuth callback] Published run_resumed signal — "
                "old_run_id=%s new_run_id=%s chat_id=%s",
                old_run_id, new_run_id, composer_chat_id,
            )
        else:
            logger.warning(
                "[OAuth callback] Could not look up old run_id for "
                "chat=%s; FE may miss the SSE channel swap. "
                "Resume itself proceeds.",
                composer_chat_id,
            )
    except Exception as publish_exc:
        # Defensive: don't fail the auto-resume if the signal publish
        # fails — composer side will still resume; only the FE-side
        # SSE swap is degraded. Logged so we can find this if smoke
        # tests notice "post-resume output missing on FE".
        logger.warning(
            "[OAuth callback] Failed to publish run_resumed signal "
            "for chat=%s: %s",
            composer_chat_id, publish_exc,
        )

    background_tasks.add_task(
        resume_composer_in_background,
        composer_chat_id=composer_chat_id,
        new_run_id=new_run_id,
        request_id=composer_request_id,
        resume_value=response,
        organization_id=str(composer_org_id),
        user_id=str(composer_user_id),
        db_session_maker=async_session_maker,
        llm_config=composer_llm_config,
    )
    logger.info(
        "[OAuth callback] Scheduled composer auto-resume — "
        "chat_id=%s request_id=%s new_run_id=%s response_kind=%s",
        composer_chat_id, composer_request_id, new_run_id,
        response.get("kind"),
    )
    return new_run_id


async def _composer_resume_failed(
    background_tasks,
    flow_data: Optional[Dict[str, Any]],
    *,
    error_code: str,
    error_message: str,
    retryable: bool = True,
) -> Optional[str]:
    """Convenience wrapper: build a CredentialFailedResponse dict and
    invoke _try_composer_auto_resume. Centralizes the response shape
    so each failure branch in the callback stays tiny.

    Returns the new_run_id (UUID string) when a resume was scheduled,
    else None. Threaded into the OAuth failure redirect so the FE
    still subscribes to the post-resume SSE channel to surface the
    agent's reaction to the failed credential.
    """
    if flow_data is None or not flow_data.get("composer_chat_id"):
        return None

    response = {
        "kind": "credential_failed",
        "integration_name": flow_data.get("integration_name", "unknown"),
        "auth_type": "oauth2",
        "error_code": error_code,
        "error_message": error_message,
        "retryable": retryable,
        "provider_details": None,
    }
    return await _try_composer_auto_resume(
        background_tasks, flow_data, response=response
    )


# ==================== Request Models ====================

class CreateAPIKeyCredentialRequest(BaseModel):
    """Request to create API Key credential"""
    integration_name: str = Field(..., description="Integration name (e.g., 'openai')")
    auth_data: Dict[str, Any] = Field(..., description="Auth data containing 'api_key'")
    display_name: Optional[str] = Field(None, description="Display name")
    make_default: bool = Field(False, description="Set as default credential for this integration")
    metadata: Optional[Dict[str, Any]] = Field(default_factory=dict)


class CreateBearerCredentialRequest(BaseModel):
    """Request to create Bearer Token credential"""
    integration_name: str = Field(..., description="Integration name (e.g., 'slack')")
    auth_data: Dict[str, Any] = Field(..., description="Auth data containing 'token'")
    display_name: Optional[str] = Field(None, description="Display name")
    make_default: bool = Field(False, description="Set as default credential for this integration")
    expires_at: Optional[datetime] = None
    metadata: Optional[Dict[str, Any]] = Field(default_factory=dict)


class CreateOAuth2CredentialRequest(BaseModel):
    """Request to create OAuth2 credential"""
    integration_name: str = Field(..., description="Integration name (e.g., 'github')")
    auth_data: Dict[str, Any] = Field(..., description="OAuth2 tokens")
    oauth_config: Dict[str, Any] = Field(..., description="OAuth2 configuration")
    display_name: Optional[str] = Field(None, description="Display name")
    make_default: bool = Field(False, description="Set as default credential for this integration")
    metadata: Optional[Dict[str, Any]] = Field(default_factory=dict)


class UpdateCredentialRequest(BaseModel):
    """Request to update credential"""
    display_name: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


class InitiateOAuth2Request(BaseModel):
    """Request to initiate OAuth2 flow"""
    integration_name: str = Field(..., description="Integration name (e.g., 'github')")
    use_modulex_oauth: bool = Field(True, description="Use the OAuth app configured by this installation")
    custom_oauth_config: Optional[Dict[str, Any]] = Field(None, description="Custom OAuth config")
    redirect_uri: str = Field(..., description="Callback URL")
    scope: Optional[str] = Field(None, description="OAuth scopes")
    display_name: Optional[str] = Field(None, description="Display name for the credential")
    make_default: bool = Field(False, description="Set as default credential for this integration")
    env_var_values: Dict[str, str] = Field(
        default_factory=dict,
        description=(
            "Per-user setup_environment_variables for OAuth2 credentials "
            "(brief #021), keyed by raw EnvVar.name (e.g. "
            "{'GOOGLE_MERCHANT_CENTER_MERCHANT_ID': '12345'}). Only EnvVars "
            "flagged inject_into_auth_data and not only_for_custom are "
            "carried into the persisted auth_data; everything else is ignored."
        ),
    )
    # ─── Composer linkage (Phase 1b) ────────────────────────────────
    # When this OAuth flow was triggered by composer's `request_credential`
    # tool, the FE passes these three fields so the callback handler can
    # automatically resume the paused composer chat after the credential
    # is persisted (or failed). All three are required together; partial
    # composer linkage is rejected by the initiate endpoint to avoid
    # half-wired auto-resume.
    composer_chat_id: Optional[str] = Field(
        None,
        description=(
            "If set, the OAuth callback will atomically resume the "
            "paused composer chat after credential persist. Pass "
            "alongside composer_request_id and composer_llm_config."
        ),
    )
    composer_request_id: Optional[str] = Field(
        None,
        description=(
            "The composer interrupt request_id (from the "
            "CredentialRequest envelope's `data.request_id`). The "
            "callback validates this against the Redis pending "
            "sentinel before resuming (same guard as /resume)."
        ),
    )
    composer_llm_config: Optional[Dict[str, Any]] = Field(
        None,
        description=(
            "LLM provider config (integration_name, provider_id, "
            "model_id, optional credential_id). The executor needs "
            "this to rebuild the chat model on resume. Mirrors the "
            "`llm` field on POST /composer/chat/{cid}/resume."
        ),
    )


def collect_injected_auth_data(
    auth_schema: Optional[Dict[str, Any]],
    env_var_values: Dict[str, str],
    integration_name: str,
) -> Dict[str, str]:
    """Filter user-supplied EnvVar values to the ones that belong in a
    persisted OAuth2 ``auth_data`` and return them under their stripped
    key form (brief #021).

    Only EnvVars flagged ``inject_into_auth_data`` and **not**
    ``only_for_custom`` (per-user input, e.g.
    ``GOOGLE_MERCHANT_CENTER_MERCHANT_ID`` -> ``merchant_id``) qualify;
    server-level secrets (``only_for_custom=True``) are resolved at tool
    execution instead and never travel this flow. Keys are written in
    stripped form because the matching tool reads only that form (no raw
    fallback). Runtime auth schemas are plain dicts, so every access is
    ``.get``.
    """
    injected: Dict[str, str] = {}
    if not auth_schema:
        return injected
    for ev in auth_schema.get("setup_environment_variables", []):
        if not (ev.get("inject_into_auth_data") and not ev.get("only_for_custom")):
            continue
        value = env_var_values.get(ev.get("name", ""))
        if value:
            injected[strip_envvar_prefix(ev.get("name", ""), integration_name)] = value
    return injected


def bridge_create_auth_data(
    auth_data: Dict[str, Any],
    integration_name: str,
) -> Dict[str, Any]:
    """Add the canonical inference keys for prefixed schema field names so
    the create dispatch — and the ``create_*_credential`` validators it
    routes to — recognise an api_key/bearer credential.

    The FE keys ``auth_data`` by the integration's auth-schema field name
    VERBATIM (brief 2026-06-01): for the ~85 tool integrations that is the
    prefixed ``<INTEGRATION>_API_KEY`` (e.g. ``ELEVENLABS_API_KEY``), never
    the literal ``api_key`` that ``create_credential``'s key-based dispatch
    and ``create_api_key_credential`` look for. Without this bridge those
    requests fall through to the catch-all ``else`` and 400, even though the
    very same payload passes Test (``test_temporary_credential`` already
    runs ``normalize_auth_data``).

    Mirrors the raw<->stripped + bearer<->token bridge in
    ``normalize_auth_data`` (brief #016) but is schema-free. It is the
    FALLBACK used by ``canonicalize_inferred_auth_data`` when the integration
    schema can't be loaded or no api_key/bearer schema matches — it still
    bridges a literal ``api_key`` / a ``<INTEGRATION>_API_KEY`` (strips to
    ``api_key``) / a ``<INTEGRATION>_TOKEN`` (strips to ``token``), and leaves
    a genuinely unrecognised payload to the dispatch ``else`` (a clean 400).
    Additive and idempotent: it only fills a missing stripped/canonical alias
    and never overwrites a present value. NOTE: it canNOT canonicalise a
    bearer secret named ``<INTEGRATION>_AUTH_TOKEN`` / ``_BOT_TOKEN`` /
    ``_API_TOKEN`` (those strip to ``auth_token``/``bot_token``/``api_token``,
    not ``token``) — that is exactly why the schema-aware canonicaliser below
    exists.
    """
    if not isinstance(auth_data, dict):
        return auth_data
    out = dict(auth_data)
    if integration_name:
        for key, value in list(auth_data.items()):
            stripped = strip_envvar_prefix(key, integration_name)
            if stripped != key and stripped not in out:
                out[stripped] = value
    if "bearer_token" in out and "token" not in out:
        out["token"] = out["bearer_token"]
    elif "token" in out and "bearer_token" not in out:
        out["bearer_token"] = out["token"]
    return out


async def canonicalize_inferred_auth_data(
    auth_data: Dict[str, Any],
    integration_name: str,
) -> Dict[str, Any]:
    """Add the canonical ``api_key`` / ``token``+``bearer_token`` key for an
    inferred (no explicit ``auth_type``) credential, by matching the payload
    against the integration's api_key/bearer_token auth schema and aliasing
    that schema's SECRET field — the ``setup_environment_variables`` entry
    flagged ``sensitive`` — to the canonical key that the create dispatch, the
    ``create_*_credential`` validators, the test_endpoint placeholders, and
    the tool functions all read.

    Why schema-aware (vs the strip-only ``bridge_create_auth_data``): the FE
    keys ``auth_data`` by the schema field name VERBATIM (brief 2026-06-01).
      - api_key tools: ``<INTEGRATION>_API_KEY`` strips to the canonical
        ``api_key`` — strip alone already suffices.
      - bearer tools: the secret is ``<INTEGRATION>_AUTH_TOKEN`` /
        ``_BOT_TOKEN`` / ``_API_TOKEN`` / ``_PERSONAL_TOKEN`` …, which strips
        to ``auth_token``/``bot_token``/… — NEVER the canonical ``token`` that
        ``create_bearer_credential`` (credential_service.py:1423) requires,
        that every bearer tool reads via ``auth_data.get("token")``, and that
        the bearer test_endpoint substitutes as ``{bearer_token}``. So bearer
        needs a real canonicalisation, keyed off the schema's ``sensitive``
        flag rather than the field spelling.

    Loads the integration via the same loader the test path uses. Falls back
    to the schema-free ``bridge_create_auth_data`` when the integration can't
    be loaded or no api_key/bearer schema's secret field is present (that
    still bridges a literal ``api_key``/``token`` — e.g. the openai/anthropic
    LLM providers — and leaves a truly unrecognised payload to the dispatch
    ``else``). Additive and idempotent; never overwrites a present value.
    """
    if not isinstance(auth_data, dict) or not auth_data:
        return auth_data

    integration: Optional[Dict[str, Any]] = None
    try:
        from app.services.integration_loader import get_integration_loader
        integration = await get_integration_loader().get_integration(integration_name)
    except Exception:
        integration = None

    # Apply the shared sensitive-field canonicalisation against each api_key/
    # bearer schema; ``canonicalize_secret_field`` returns a NEW dict only when
    # that schema's secret was present, so identity tells us which one matched.
    for schema in (integration or {}).get("auth_schemas", []):
        if schema.get("auth_type") not in ("api_key", "bearer_token"):
            continue
        canon = canonicalize_secret_field(auth_data, integration_name, schema)
        if canon is not auth_data:
            return canon

    # No api_key/bearer schema matched (or loader failed) — strip-bridge so a
    # literal api_key / <INT>_API_KEY / <INT>_TOKEN still routes; an unknown
    # payload falls through the dispatch to a clean 400.
    return bridge_create_auth_data(dict(auth_data), integration_name)


class TestTemporaryCredentialRequest(BaseModel):
    """Request to test credential before saving"""
    integration_name: str = Field(..., description="Integration name (e.g., 'linear', 'tavily')")
    auth_type: str = Field(..., description="Auth type: 'api_key', 'bearer_token', 'oauth2'")
    auth_data: Dict[str, Any] = Field(..., description="Auth data to test (e.g., {'api_key': 'xxx'} or {'token': 'xxx'})")


class CreateMCPServerCredentialRequest(BaseModel):
    """Request to create MCP Server credential"""
    server_url: str = Field(..., description="MCP Server endpoint URL")
    headers: Optional[Dict[str, str]] = Field(
        None,
        description="HTTP headers including auth (e.g., {\"Authorization\": \"Bearer token\"})"
    )
    display_name: Optional[str] = Field(
        None,
        description="Display name for this MCP server"
    )
    make_default: bool = Field(
        False,
        description="Set as default credential for mcp_server"
    )


# ==================== Response Models ====================

class CredentialResponse(BaseModel):
    """Response for credential (without sensitive data)"""
    credential_id: UUID
    integration_name: str
    integration_type: Optional[str] = None
    display_name: str
    auth_type: str
    is_default: bool
    created_at: Optional[str]
    updated_at: Optional[str]
    last_used_at: Optional[str]
    expires_at: Optional[str]
    credentials_metadata: Optional[Dict[str, Any]] = None


class CredentialDetailResponse(CredentialResponse):
    """Response with additional details"""
    organization_id: str
    created_by: Optional[str]
    created_by_email: Optional[str] = None
    auth_data_masked: Optional[str] = None


class UsageStatsResponse(BaseModel):
    """Response for usage statistics"""
    credential_id: UUID
    total_calls: int
    successful_calls: int
    failed_calls: int
    success_rate: float
    action_breakdown: Dict[str, int]
    start_date: Optional[str]
    end_date: Optional[str]


class AuditLogResponse(BaseModel):
    """Response for audit log"""
    id: str
    credential_id: UUID
    event_type: str
    user_id: Optional[str]
    changes: Dict[str, Any]
    ip_address: Optional[str]
    user_agent: Optional[str]
    timestamp: str


class TestCredentialResponse(BaseModel):
    """Response for credential test"""
    credential_id: UUID
    is_valid: bool
    message: str
    tested_at: str


class TestTemporaryCredentialResponse(BaseModel):
    """Response for temporary credential test (no credential_id)"""
    is_valid: bool
    message: str
    tested_at: str
    test_method: str
    integration_name: str
    auth_type: str
    test_endpoint: Optional[str] = None
    status_code: Optional[int] = None
    cost_level: Optional[str] = None


class OAuth2InitiateResponse(BaseModel):
    """Response for OAuth2 initiation"""
    authorization_url: str
    state: str


class MCPServerCredentialResponse(BaseModel):
    """Response for MCP Server credential with discovered tools"""
    credential_id: UUID
    integration_name: str
    display_name: str
    auth_type: str
    is_default: bool
    created_at: Optional[str]
    credentials_metadata: Optional[Dict[str, Any]] = None


class MCPRefreshDiscoveryResponse(BaseModel):
    """Response for MCP discovery refresh"""
    credential_id: UUID
    refreshed_at: str
    changes: Dict[str, Any]
    total_tools: int
    success: bool


class MCPToolsResponse(BaseModel):
    """Response for MCP tools list"""
    credential_id: UUID
    tools: List[Dict[str, Any]]
    total_count: int


# ==================== Dependencies ====================

def get_credential_service(db: AsyncSession = Depends(get_db)) -> CredentialService:
    """Get credential service instance"""
    return CredentialService(db)


def get_oauth2_service() -> OAuth2Service:
    """Get OAuth2 service instance"""
    return OAuth2Service()


# ==================== Endpoints ====================

async def _list_credentials_impl(
    request: Request,
    organization_id: str,
    integration_name: Optional[str],
    auth_type: Optional[str],
    limit: int,
    offset: int,
    current_user: AuthResult,
    service: CredentialService
) -> Dict[str, Any]:
    """
    List all credentials for the organization.

    Query Parameters:
    - integration_name: Filter by specific integration (e.g., 'github', 'slack')
    - auth_type: Filter by authentication type ('oauth2', 'api_key', 'bearer')
    - limit: Max results per page
    - offset: Pagination offset

    Response Format:

    1. When NO integration_name filter (default - grouped by integration):
    ```json
    {
        "integrations": {
            "github": {
                "integration_name": "github",
                "integration_type": "tool",
                "total_count": 3,
                "auth_types": ["oauth2"],
                "credentials": [...]
            },
            "slack": {...}
        },
        "total_credentials": 5,
        "total_integrations": 2
    }
    ```

    2. When integration_name filter provided (flat credential list):
    ```json
    {
        "credentials": [...],
        "total_count": 3,
        "integration_name": "github"
    }
    ```

    Returns credentials without sensitive data (masked).
    """
    try:
        credentials = await service.list_credentials(
            organization_id=organization_id,
            integration_name=integration_name,
            auth_type=auth_type,
            limit=limit,
            offset=offset
        )

        # If integration_name filter is provided, return flat list
        if integration_name:
            return {
                "credentials": credentials,
                "total_count": len(credentials),
                "integration_name": integration_name,
                "filters": {
                    "auth_type": auth_type
                }
            }

        # Otherwise, group by integration_name
        grouped = {}
        for cred in credentials:
            integration = cred["integration_name"]
            if integration not in grouped:
                grouped[integration] = {
                    "integration_name": integration,
                    "integration_type": cred.get("integration_type"),  # Can be None
                    "logo": cred.get("logo"),  # From IntegrationCatalog, can be None
                    "credentials": [],
                    "total_count": 0,
                    "auth_types": set()
                }

            grouped[integration]["credentials"].append(cred)
            grouped[integration]["total_count"] += 1
            grouped[integration]["auth_types"].add(cred["auth_type"])

        # Convert sets to lists for JSON serialization
        for integration_data in grouped.values():
            integration_data["auth_types"] = sorted(list(integration_data["auth_types"]))

        return {
            "integrations": grouped,
            "total_credentials": len(credentials),
            "total_integrations": len(grouped),
            "filters": {
                "auth_type": auth_type
            }
        }

    except CredentialServiceError as e:
        raise HTTPException(status_code=400, detail="Check the credential and provider settings.")


# Define both routes: with and without trailing slash
@router.get("/", response_model=Dict[str, Any])
@router.get("", response_model=Dict[str, Any])
async def list_credentials(
    request: Request,
    integration_name: Optional[str] = Query(None, description="Filter by integration name"),
    auth_type: Optional[str] = Query(None, description="Filter by auth type"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: AuthResult = Depends(organization_admin_required),
    service: CredentialService = Depends(get_credential_service)
):
    """
    List all credentials - accepts both /credentials and /credentials/

    Requires:
    - Authorization: Bearer <session token>
    - X-Organization-ID: <organization_id>

    Returns grouped credentials by integration (unless integration_name filter provided).
    """
    organization_id = current_user.current_organization_id

    return await _list_credentials_impl(
        request=None,
        organization_id=organization_id,
        integration_name=integration_name,
        auth_type=auth_type,
        limit=limit,
        offset=offset,
        current_user=current_user,
        service=service
    )


@router.get("/{credential_id}", response_model=CredentialDetailResponse)
async def get_credential(
    request: Request,
    credential_id: UUID,
    include_masked: bool = Query(False, description="Include masked sensitive data"),
    current_user: AuthResult = Depends(organization_admin_required),
    service: CredentialService = Depends(get_credential_service)
):
    """Get credential details by ID. Optionally includes masked sensitive values."""
    organization_id = current_user.current_organization_id

    try:
        if include_masked:
            credential = await service.get_credential_details(
                credential_id=credential_id,
                organization_id=organization_id,
                include_sensitive=True
            )
        else:
            credential = await service.get_credential_by_id(
                credential_id=credential_id,
                organization_id=organization_id
            )

        return credential

    except CredentialNotFoundError:
        raise HTTPException(status_code=404, detail="Credential not found")
    except CredentialAccessDeniedError:
        raise HTTPException(status_code=403, detail="Access denied")
    except CredentialServiceError as e:
        raise HTTPException(status_code=400, detail="Check the credential and provider settings.")


@router.post("", response_model=CredentialResponse, status_code=201)
@router.post("/", response_model=CredentialResponse, status_code=201)
async def create_credential(
    request: Request,
    current_user: AuthResult = Depends(organization_admin_required),
    service: CredentialService = Depends(get_credential_service)
):
    """Create a new credential (requires admin/owner role)."""
    organization_id = current_user.current_organization_id

    try:
        body = await request.json()

        if not isinstance(body, dict) or not isinstance(body.get("auth_data", {}), dict):
            raise HTTPException(status_code=400, detail="Invalid credential request")
        if body.get("auth_type") == "modulex_key":
            raise HTTPException(status_code=400, detail="Use your own provider credential")

        # Determine auth type from request. For the inferred-type paths
        # (api_key/bearer — the FE sends no auth_type for these), canonicalise
        # the schema-verbatim payload (brief 2026-06-01) to the canonical
        # api_key / token keys the dispatch and create_*_credential expect, so
        # both `<INTEGRATION>_API_KEY` and bearer secrets like
        # `<INTEGRATION>_AUTH_TOKEN` route and validate correctly. An explicit
        # custom auth_type is authoritative and dispatched after
        # the key branches, so it is left untouched (must not be shadowed by a
        # canonical `api_key` alias — several custom integrations name a field
        # `<INTEGRATION>_API_KEY`).
        auth_data = body.get("auth_data", {})
        # Skip inference for the explicit/authoritative create paths:
        #   - custom credentials carry an explicit auth_type;
        #   - the OAuth2-hybrid create carries `oauth_config` (and a canonical
        #     `access_token`) — without this guard an integration that exposes
        #     both a bearer schema and an oauth2 schema (gmail/notion/hubspot…)
        #     would have its `access_token` mis-canonicalised to a bearer
        #     `token`, since the bearer secret `<INT>_ACCESS_TOKEN` strips to
        #     `access_token`.
        if (
            body.get("auth_type") != "custom"
            and "oauth_config" not in body
        ):
            auth_data = await canonicalize_inferred_auth_data(
                auth_data, body.get("integration_name", "")
            )

        if "api_key" in auth_data:
            # API Key credential (standard api_key)
            credential = await service.create_api_key_credential(
                organization_id=organization_id,
                integration_name=body["integration_name"],
                auth_data=auth_data,
                display_name=body.get("display_name"),
                created_by=current_user.user_id,
                metadata=body.get("metadata", {}),
                make_default=body.get("make_default", False)
            )

        elif "token" in auth_data or "bearer_token" in auth_data:
            # Bearer Token credential (supports both "token" and "bearer_token" keys)
            credential = await service.create_bearer_credential(
                organization_id=organization_id,
                integration_name=body["integration_name"],
                auth_data=auth_data,
                display_name=body.get("display_name"),
                created_by=current_user.user_id,
                metadata=body.get("metadata", {}),
                expires_at=body.get("expires_at"),
                make_default=body.get("make_default", False)
            )

        elif "access_token" in auth_data and "oauth_config" in body:
            # OAuth2 credential
            credential = await service.create_oauth2_credential(
                organization_id=organization_id,
                integration_name=body["integration_name"],
                auth_data=auth_data,
                oauth_config=body["oauth_config"],
                display_name=body.get("display_name"),
                created_by=current_user.user_id,
                metadata=body.get("metadata", {}),
                make_default=body.get("make_default", False)
            )

        elif body.get("auth_type") == "custom":
            # Custom credential (e.g., AWS Bedrock with multiple auth fields)
            credential = await service.create_custom_credential(
                organization_id=organization_id,
                integration_name=body["integration_name"],
                auth_data=auth_data,
                display_name=body.get("display_name"),
                created_by=current_user.user_id,
                metadata=body.get("metadata", {}),
                make_default=body.get("make_default", False)
            )

        elif body.get("integration_name") == "mcp_server":
            # MCP Server credential - requires server_url in auth_data
            server_url = auth_data.get("server_url")
            if not server_url:
                raise HTTPException(
                    status_code=400,
                    detail="MCP Server credential requires 'server_url' in auth_data"
                )

            credential = await service.create_mcp_server_credential(
                organization_id=organization_id,
                server_url=server_url,
                headers=auth_data.get("headers"),
                display_name=body.get("display_name"),
                created_by=current_user.user_id,
                make_default=body.get("make_default", False)
            )

        else:
            raise HTTPException(
                status_code=400,
                detail="Invalid auth_data or auth_type. Must contain 'api_key', 'token'/'bearer_token', 'access_token' (with oauth_config), or auth_type='custom'"
            )

        # Note: Audit logging is now handled in the service layer (same transaction)
        return credential

    except HTTPException:
        # Clean 4xx already raised inside the dispatch (e.g. the invalid
        # auth_data 400 or the mcp_server 400) — re-raise verbatim instead of
        # letting the catch-all below re-wrap it as a misleading 500
        # "Internal error: 400: ...".
        raise
    except CredentialValidationError as e:
        raise HTTPException(status_code=400, detail="Check the credential and provider settings.")
    except CredentialServiceError as e:
        raise HTTPException(status_code=400, detail="Check the credential and provider settings.")
    except Exception as e:
        raise HTTPException(status_code=500, detail="Credential operation failed.")


@router.put("/{credential_id}", response_model=CredentialResponse)
async def update_credential(
    request: Request,
    credential_id: UUID,
    update_data: UpdateCredentialRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    service: CredentialService = Depends(get_credential_service)
):
    """Update credential metadata (requires admin/owner role)."""
    organization_id = current_user.current_organization_id

    try:
        credential = await service.update_credential(
            credential_id=credential_id,
            organization_id=organization_id,
            display_name=update_data.display_name,
            metadata=update_data.metadata,
            updated_by=current_user.user_id
        )

        # Note: Audit logging is now handled in the service layer (same transaction)
        return credential

    except CredentialNotFoundError:
        raise HTTPException(status_code=404, detail="Credential not found")
    except CredentialAccessDeniedError:
        raise HTTPException(status_code=403, detail="Access denied")
    except CredentialServiceError as e:
        raise HTTPException(status_code=400, detail="Check the credential and provider settings.")


@router.delete("/{credential_id}", status_code=204)
async def delete_credential(
    request: Request,
    credential_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    service: CredentialService = Depends(get_credential_service)
):
    """Delete a credential (requires admin/owner role)."""
    organization_id = current_user.current_organization_id

    try:
        await service.delete_credential(
            credential_id=credential_id,
            organization_id=organization_id,
            deleted_by=current_user.user_id
        )

        # Note: Audit logging is now handled in the service layer (same transaction)
        return None

    except CredentialNotFoundError:
        raise HTTPException(status_code=404, detail="Credential not found")
    except CredentialAccessDeniedError:
        raise HTTPException(status_code=403, detail="Access denied")
    except CredentialServiceError as e:
        raise HTTPException(status_code=400, detail="Check the credential and provider settings.")


@router.post("/{credential_id}/set-default", response_model=CredentialResponse)
async def set_default_credential(
    request: Request,
    credential_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    service: CredentialService = Depends(get_credential_service)
):
    """
    Set a credential as the default for its integration (requires admin/owner role).

    This will automatically unset any existing default credential for the same integration.
    """
    organization_id = current_user.current_organization_id

    try:
        credential = await service.set_default_credential(
            credential_id=credential_id,
            organization_id=organization_id,
            updated_by=current_user.user_id
        )

        return credential

    except CredentialNotFoundError:
        raise HTTPException(status_code=404, detail="Credential not found")
    except CredentialAccessDeniedError:
        raise HTTPException(status_code=403, detail="Access denied")
    except CredentialServiceError as e:
        raise HTTPException(status_code=400, detail="Check the credential and provider settings.")


@router.post("/test-temporary", response_model=TestTemporaryCredentialResponse)
async def test_temporary_credential(
    request: Request,
    request_data: TestTemporaryCredentialRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    service: CredentialService = Depends(get_credential_service)
):
    """
    Test a credential BEFORE saving it to database.

    This endpoint allows users to validate their API keys or bearer tokens
    before actually creating a credential record. This is especially useful for:
    - API Key credentials (Tavily, OpenAI, etc.)
    - Bearer Token credentials (Linear, Stripe, Figma, etc.)

    OAuth2 credentials don't need this since they're validated during the OAuth flow.

    Example Request:
    ```json
    {
      "integration_name": "tavily",
      "auth_type": "api_key",
      "auth_data": {
        "api_key": "tvly-xxxxxxxxxx"
      }
    }
    ```

    Example Response:
    ```json
    {
      "is_valid": true,
      "message": "Credential is valid for tavily (test cost: minimal)",
      "tested_at": "2025-01-19T12:00:00",
      "test_method": "api_call",
      "integration_name": "tavily",
      "auth_type": "api_key",
      "test_endpoint": "https://api.tavily.com/search",
      "status_code": 200,
      "cost_level": "minimal"
    }
    ```
    """
    organization_id = current_user.current_organization_id

    try:
        result = await service.test_temporary_credential(
            organization_id=organization_id,
            integration_name=request_data.integration_name,
            auth_type=request_data.auth_type,
            auth_data=request_data.auth_data
        )

        return result

    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail="Failed to test credential."
        )


@router.post("/{credential_id}/test", response_model=TestCredentialResponse)
async def test_credential(
    request: Request,
    credential_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    service: CredentialService = Depends(get_credential_service)
):
    """Test if a saved credential is valid."""
    organization_id = current_user.current_organization_id

    try:
        result = await service.test_credential(
            credential_id=credential_id,
            organization_id=organization_id
        )

        return result

    except CredentialNotFoundError:
        raise HTTPException(status_code=404, detail="Credential not found")
    except CredentialAccessDeniedError:
        raise HTTPException(status_code=403, detail="Access denied")


@router.get("/{credential_id}/usage", response_model=UsageStatsResponse)
async def get_credential_usage(
    request: Request,
    credential_id: UUID,
    start_date: Optional[datetime] = Query(None),
    end_date: Optional[datetime] = Query(None),
    current_user: AuthResult = Depends(organization_admin_required),
    service: CredentialService = Depends(get_credential_service)
):
    """Get usage statistics for a credential."""
    organization_id = current_user.current_organization_id

    try:
        stats = await service.get_usage_statistics(
            credential_id=credential_id,
            organization_id=organization_id,
            start_date=start_date,
            end_date=end_date
        )

        return stats

    except CredentialNotFoundError:
        raise HTTPException(status_code=404, detail="Credential not found")
    except CredentialAccessDeniedError:
        raise HTTPException(status_code=403, detail="Access denied")


@router.get("/{credential_id}/audit", response_model=List[AuditLogResponse])
async def get_credential_audit_logs(
    request: Request,
    credential_id: UUID,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: AuthResult = Depends(organization_admin_required),
    service: CredentialService = Depends(get_credential_service)
):
    """Get audit logs for a credential from unified audit system."""
    organization_id = current_user.current_organization_id

    try:
        logs = await service.get_audit_logs(
            credential_id=credential_id,
            organization_id=organization_id,
            limit=limit,
            offset=offset
        )

        return logs

    except CredentialNotFoundError:
        raise HTTPException(status_code=404, detail="Credential not found")
    except CredentialAccessDeniedError:
        raise HTTPException(status_code=403, detail="Access denied")


# ==================== OAuth2 Flow Endpoints ====================

@router.post("/oauth2/initiate", response_model=OAuth2InitiateResponse)
async def initiate_oauth2_flow(
    request: Request,
    request_data: InitiateOAuth2Request,
    current_user: AuthResult = Depends(organization_admin_required),
    oauth_service: OAuth2Service = Depends(get_oauth2_service),
    service: CredentialService = Depends(get_credential_service)
):
    """Initiate OAuth2 authorization flow (requires admin/owner role)."""
    from ..core.config import settings
    if request_data.redirect_uri != settings.BASE_URL.rstrip("/") + "/credentials/oauth2/callback":
        raise HTTPException(status_code=400, detail="Use this installation's OAuth callback URL")
    organization_id = current_user.current_organization_id

    try:
        from app.services.integration_loader import get_integration_loader, IntegrationNotFoundError
        from app.models.credential import ModuleXOAuthProvider
        from app.core.encryption import decrypt_oauth_provider_value
        from sqlalchemy import select

        loader = get_integration_loader()
        integration = await loader.get_integration(request_data.integration_name)

        # Find OAuth2 auth schema
        oauth_schema = None
        for schema in integration.get("auth_schemas", []):
            if schema.get("auth_type") == "oauth2":
                oauth_schema = schema
                break

        if not oauth_schema:
            raise HTTPException(
                status_code=400,
                detail=f"Integration '{request_data.integration_name}' does not support OAuth2"
            )

        oauth_config = oauth_schema.get("oauth_config", {})

        # Determine client credentials and OAuth URLs
        if request_data.use_modulex_oauth:
            # Use ModuleX OAuth app credentials from database
            async with service.db.begin():
                stmt = select(ModuleXOAuthProvider).where(
                    ModuleXOAuthProvider.provider_name == request_data.integration_name,
                    ModuleXOAuthProvider.is_active == True,
                    ModuleXOAuthProvider.is_available == True
                )
                result = await service.db.execute(stmt)
                provider = result.scalar_one_or_none()

                if not provider:
                    raise HTTPException(
                        status_code=400,
                        detail="No OAuth application configured for this integration. Choose Custom or contact the installation owner."
                    )

                # Decrypt client credentials
                client_id = decrypt_oauth_provider_value(provider.encrypted_client_id)
                client_secret = decrypt_oauth_provider_value(provider.encrypted_client_secret)

                # Use OAuth URLs from database
                auth_url = provider.auth_url
                token_url = provider.token_url
                scopes_list = provider.scopes or []
                # token_auth_method is stored on the synced provider row
                # (populated from each manifest's oauth_config); default
                # to "body" if the column is NULL on legacy rows.
                token_auth_method = provider.token_auth_method or "body"
        else:
            # Use custom OAuth app credentials
            if not request_data.custom_oauth_config:
                raise HTTPException(
                    status_code=400,
                    detail="custom_oauth_config required when use_modulex_oauth=False"
                )

            client_id = request_data.custom_oauth_config.get("client_id")
            client_secret = request_data.custom_oauth_config.get("client_secret")

            if not client_id or not client_secret:
                raise HTTPException(
                    status_code=400,
                    detail="client_id and client_secret required in custom_oauth_config"
                )

            # Use OAuth URLs from integration schema
            auth_url = oauth_config.get("auth_url")
            token_url = oauth_config.get("token_url")
            scopes_list = oauth_config.get("scopes", [])
            token_auth_method = oauth_config.get("token_auth_method", "body")

            if not auth_url or not token_url:
                raise HTTPException(
                    status_code=400,
                    detail="OAuth2 auth_url and token_url not defined in integration schema"
                )

        # Determine scope
        scope = request_data.scope
        if not scope:
            # Use default scope from provider or integration schema
            scope = " ".join(scopes_list) if scopes_list else None

        # Validate auth_url
        if not auth_url:
            raise HTTPException(
                status_code=400,
                detail="OAuth2 auth_url not available"
            )

        # Build additional params from oauth_config (e.g., access_type=offline for Google)
        additional_params = {}
        if oauth_config.get("access_type"):
            additional_params["access_type"] = oauth_config["access_type"]
        if oauth_config.get("prompt"):
            additional_params["prompt"] = oauth_config["prompt"]

        # Use PKCE by default; a manifest may opt out via oauth_config.use_pkce
        # (e.g. Netlify, which rejects the unexpected code_verifier with invalid_grant)
        authorization_url, state, code_verifier = await oauth_service.generate_authorization_url(
            client_id=client_id,
            redirect_uri=request_data.redirect_uri,
            auth_url=auth_url,
            scope=scope,
            use_pkce=oauth_config.get("use_pkce", True),
            additional_params=additional_params if additional_params else None
        )

        # Store state in Redis for callback validation
        from app.core.redis_client import redis_client

        # Phase 1b: validate composer-linkage atomicity. All three
        # composer_* fields must be present together, or none — partial
        # linkage means the callback couldn't fire auto-resume (missing
        # llm_config) yet would still consume the OAuth state.
        composer_fields_set = [
            bool(request_data.composer_chat_id),
            bool(request_data.composer_request_id),
            bool(request_data.composer_llm_config),
        ]
        if any(composer_fields_set) and not all(composer_fields_set):
            raise HTTPException(
                status_code=400,
                detail=(
                    "OAuth initiate: composer linkage requires "
                    "composer_chat_id, composer_request_id, and "
                    "composer_llm_config to be set together (got "
                    f"chat_id={bool(request_data.composer_chat_id)}, "
                    f"request_id={bool(request_data.composer_request_id)}, "
                    f"llm_config={bool(request_data.composer_llm_config)})."
                ),
            )

        session = request.headers.get("authorization", "").split(" ")[-1]
        if not session.startswith("mx_session_"):
            session = request.cookies.get("mx_session", "")
        flow_data = {
            "initiated_by": str(current_user.user_id),
            "browser_digest": session_digest(session) if session.startswith("mx_session_") else None,
            "organization_id": organization_id,
            "integration_name": request_data.integration_name,
            "code_verifier": code_verifier,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": request_data.redirect_uri,
            "token_url": token_url,
            "token_auth_method": token_auth_method,
            "scope": scope,
            "display_name": request_data.display_name,
            "make_default": request_data.make_default,
            # Per-user EnvVars to fold into the persisted auth_data at the
            # callback (brief #021). Already filtered to inject+not-custom
            # EnvVars and stripped to their tool-read key form here, while
            # the schema is in scope, so the callback needs no
            # second loader call. Empty {} for every flow that sends none.
            "injected_auth_data": collect_injected_auth_data(
                oauth_schema,
                request_data.env_var_values,
                request_data.integration_name,
            ),
            # Composer auto-resume linkage (None for non-composer
            # OAuth flows; helper short-circuits on None).
            "composer_chat_id": request_data.composer_chat_id,
            "composer_request_id": request_data.composer_request_id,
            "composer_user_id": (
                str(current_user.user_id)
                if request_data.composer_chat_id
                else None
            ),
            "composer_llm_config": request_data.composer_llm_config,
        }

        # Store in Redis with 5 minute TTL (auto-expiration)
        stored = await redis_client.set_oauth_state(
            state=state,
            flow_data=flow_data,
            ttl_seconds=300  # 5 minutes
        )

        if not stored:
            raise HTTPException(
                status_code=503,
                detail="OAuth state storage unavailable. Please ensure Redis is running."
            )

        return OAuth2InitiateResponse(
            authorization_url=authorization_url,
            state=state
        )

    except IntegrationNotFoundError:
        raise HTTPException(
            status_code=404,
            detail=f"Integration not found: {request_data.integration_name}"
        )
    except OAuth2ServiceError as e:
        raise HTTPException(status_code=400, detail="Check the credential and provider settings.")
    except HTTPException:
        # Preserve intentional HTTPExceptions (e.g., 400 "provider not configured")
        # instead of wrapping them as 500.
        raise
    except Exception as e:
        logger.exception(
            "[OAuth initiate] Unexpected error for integration=%s",
            request_data.integration_name,
        )
        raise HTTPException(status_code=500, detail="Credential operation failed.")


async def _consume_browser_consent(request: Request, state: str) -> Optional[Dict[str, Any]]:
    """Verify the returning browser, current membership and role before any token exchange."""
    from hmac import compare_digest
    from sqlalchemy import func
    from app.core.database import AsyncSessionLocal
    from app.core.redis_client import redis_client
    from app.models.organization import Organization, OrganizationMember
    from app.models.user import LocalSession, User

    browser = request.cookies.get("mx_session", "")
    if not browser.startswith("mx_session_"):
        return None
    flow = await redis_client.get_oauth_state(state)
    if not flow or not flow.get("initiated_by") or not flow.get("organization_id"):
        return None
    digest = session_digest(browser)
    if flow.get("browser_digest") and not compare_digest(flow["browser_digest"], digest):
        return None
    async with AsyncSessionLocal() as db:
        active = await db.scalar(
            select(LocalSession.digest)
            .join(User, User.id == LocalSession.user_id)
            .join(OrganizationMember, OrganizationMember.user_id == User.id)
            .join(Organization, Organization.id == OrganizationMember.organization_id)
            .where(
                LocalSession.digest == digest, LocalSession.expires_at > func.now(),
                User.id == UUID(flow["initiated_by"]), User.is_active.is_(True),
                Organization.id == UUID(flow["organization_id"]), Organization.is_active.is_(True),
                OrganizationMember.is_active.is_(True), OrganizationMember.role.in_(("owner", "admin")),
            )
        )
    return flow if active else None


@router.get("/oauth2/callback", include_in_schema=True)
async def oauth2_callback(
    background_tasks: BackgroundTasks,
    code: Optional[str] = Query(None, description="Authorization code (on success)"),
    state: Optional[str] = Query(None, description="State parameter (for validation)"),
    error: Optional[str] = Query(None, description="Error code from provider"),
    error_description: Optional[str] = Query(None, description="Error description from provider"),
    request: Request = None,
    oauth_service: OAuth2Service = Depends(get_oauth2_service),
    service: CredentialService = Depends(get_credential_service),
):
    """
    OAuth2 callback handler (hybrid pattern).

    The OAuth provider redirects the user's browser here directly. This endpoint:
    1. Exchanges the authorization code for tokens (server-to-server with provider)
    2. Creates an OAuth2 credential
    3. Redirects (302) the user's browser to the frontend landing page with status
       query params, so the frontend can render UI / postMessage the parent / close popup.

    Frontend landing URL is built from settings.OAUTH_FRONTEND_REDIRECT_BASE +
    settings.OAUTH_FRONTEND_CALLBACK_PATH.

    Query params sent to frontend:
    - status=success&integration=<name>&credential_id=<uuid>
    - status=error&integration=<name|None>&error_code=<code>&message=<urlencoded>

    Phase 1b: when the OAuth state row carries composer linkage
    (composer_chat_id + composer_request_id + composer_llm_config — set
    by `initiate_oauth2_flow` when the FE forwards them from the
    `request_credential` tool flow), the callback ALSO fires a
    composer auto-resume after credential persist. The auto-resume
    uses the same three-layer guard (check_resume_authorization +
    atomic CAS-delete of the pending sentinel) as the HTTP /resume
    endpoint, so concurrent FE-fired resumes (skip button, another
    tab) are race-safe — exactly one path wins.
    """
    from app.services.oauth2_service import OAuth2TokenExchangeError
    from datetime import timedelta

    integration_name: Optional[str] = None
    flow_data = await _consume_browser_consent(request, state) if state and (code or error) else None
    if state and (code or error) and not flow_data:
        return RedirectResponse(
            url=_build_oauth_frontend_redirect(
                status="error", error_code="invalid_state",
                message="Reopen the connection flow in your signed-in browser.",
            ),
            status_code=302,
        )

    if error:
        logger.warning("The provider declined the OAuth request")
        if flow_data:
            await _composer_resume_failed(
                background_tasks, flow_data,
                error_code=(
                    "oauth_denied"
                    if error == "access_denied"
                    else "oauth_provider_error"
                ),
                error_message="The provider declined the OAuth request.",
            )
        return RedirectResponse(
            url=_build_oauth_frontend_redirect(
                status="error",
                error_code="access_denied" if error == "access_denied" else "oauth_provider_error",
                message="The provider declined the OAuth request.",
            ),
            status_code=302,
        )

    # 2) Required params missing (defensive — provider should have sent both)
    if not code or not flow_data:
        logger.warning(
            "[OAuth callback] Missing required params: code=%s state=%s",
            bool(code),
            bool(state),
        )
        return RedirectResponse(
            url=_build_oauth_frontend_redirect(
                status="error",
                error_code="missing_params",
                message="Missing required code or state parameter",
            ),
            status_code=302,
        )

    try:
        # Consent was consumed atomically before authorization or denial.
        organization_id = flow_data["organization_id"]
        integration_name = flow_data["integration_name"]
        code_verifier = flow_data.get("code_verifier")
        client_id = flow_data["client_id"]
        client_secret = flow_data["client_secret"]
        redirect_uri = flow_data["redirect_uri"]
        token_url = flow_data["token_url"]
        # Pre-existing flows in Redis (predating this change) won't carry
        # the field — default to "body" so they remain valid for the
        # 5-minute TTL window after a rolling deploy.
        token_auth_method = flow_data.get("token_auth_method", "body")
        scope = flow_data.get("scope")
        display_name = flow_data.get("display_name")
        make_default = flow_data.get("make_default", False)

        # 4) Exchange code for tokens (server-to-server with provider)
        try:
            tokens = await oauth_service.exchange_code_for_token(
                code=code,
                client_id=client_id,
                client_secret=client_secret,
                redirect_uri=redirect_uri,
                token_url=token_url,
                code_verifier=code_verifier,
                token_auth_method=token_auth_method,
            )
        except OAuth2TokenExchangeError:
            logger.error("OAuth token exchange failed")
            await _composer_resume_failed(
                background_tasks, flow_data,
                error_code="oauth_provider_error",
                error_message="Token exchange failed",
            )
            return RedirectResponse(
                url=_build_oauth_frontend_redirect(
                    status="error",
                    integration=integration_name,
                    error_code="token_exchange_failed",
                    message="Check your OAuth application configuration and try again.",
                ),
                status_code=302,
            )

        # 5) Build auth_data
        auth_data = {
            "access_token": tokens["access_token"],
            "token_type": tokens.get("token_type", "bearer"),
        }
        if "refresh_token" in tokens:
            auth_data["refresh_token"] = tokens["refresh_token"]
        if "expires_in" in tokens:
            expires_at = datetime.utcnow() + timedelta(seconds=tokens["expires_in"])
            auth_data["expires_at"] = expires_at.isoformat()

        # Fold in per-user EnvVars captured at initiate (brief #021). These
        # were already filtered to inject_into_auth_data + not only_for_custom
        # and stored under their stripped key form (e.g. merchant_id), so the
        # persisted credential carries what google_merchant_center/tools.py
        # reads. Empty dict for every flow that supplied no env_var_values.
        auth_data.update(flow_data.get("injected_auth_data") or {})

        oauth_config = {
            "client_id": client_id,
            "client_secret": client_secret,
            "token_url": token_url,
            "token_auth_method": token_auth_method,
        }

        # 6) Persist credential
        try:
            credential = await service.create_oauth2_credential(
                organization_id=organization_id,
                integration_name=integration_name,
                auth_data=auth_data,
                oauth_config=oauth_config,
                display_name=display_name,
                created_by=flow_data["initiated_by"],
                metadata={
                    "oauth_flow": "authorization_code",
                    "scope": scope or tokens.get("scope", ""),
                    "created_via": "oauth2_callback",
                },
                make_default=make_default,
            )
        except CredentialServiceError:
            logger.error("OAuth credential creation failed")
            await _composer_resume_failed(
                background_tasks, flow_data,
                error_code="invalid_credentials",
                error_message="Credential creation failed",
            )
            return RedirectResponse(
                url=_build_oauth_frontend_redirect(
                    status="error",
                    integration=integration_name,
                    error_code="credential_creation_failed",
                    message="Check your OAuth application configuration and try again.",
                ),
                status_code=302,
            )

        # 7) Success → redirect browser to frontend landing page
        credential_id = (
            credential.get("credential_id")
            if isinstance(credential, dict)
            else getattr(credential, "credential_id", None)
        )
        logger.info(
            "[OAuth callback] Success for integration=%s credential_id=%s",
            integration_name,
            credential_id,
        )

        # Phase 1b Task 2.4: if the integration's auth_schema declares
        # `test_supported`, validate the new credential BEFORE firing
        # the composer auto-resume. An invalid credential surfaces as
        # CredentialFailedResponse(error_code="invalid_credentials")
        # so the agent doesn't chase a broken credential through
        # subsequent tool calls.
        composer_resume_response: Optional[Dict[str, Any]] = None
        if flow_data and flow_data.get("composer_chat_id"):
            test_passed = True
            try:
                from app.services.integration_loader import (
                    get_integration_loader,
                )
                loader = get_integration_loader()
                integration_meta = await loader.get_integration(
                    integration_name
                )
                oauth_schema = next(
                    (
                        s
                        for s in integration_meta.get("auth_schemas", [])
                        if s.get("auth_type") == "oauth2"
                    ),
                    None,
                )
                if (
                    oauth_schema
                    and oauth_schema.get("test_endpoint")
                    and credential_id
                ):
                    test_result = await service.test_credential(
                        credential_id=uuid.UUID(str(credential_id))
                        if not isinstance(credential_id, uuid.UUID)
                        else credential_id,
                        organization_id=str(organization_id),
                    )
                    test_passed = bool(test_result.get("is_valid"))
                    if not test_passed:
                        logger.warning("OAuth credential validation failed")
            except Exception:
                logger.warning("OAuth credential verification unavailable")
                test_passed = False

            if test_passed:
                composer_resume_response = {
                    "kind": "credential_added",
                    "credential_id": str(credential_id),
                    "integration_name": integration_name,
                    "auth_type": "oauth2",
                }
            else:
                composer_resume_response = {
                    "kind": "credential_failed",
                    "integration_name": integration_name,
                    "auth_type": "oauth2",
                    "error_code": "invalid_credentials",
                    "error_message": "Credential validation failed",
                    "retryable": True,
                    "provider_details": None,
                }

            await _try_composer_auto_resume(
                background_tasks, flow_data,
                response=composer_resume_response,
            )

        return RedirectResponse(
            url=_build_oauth_frontend_redirect(
                status="success",
                integration=integration_name,
                credential_id=credential_id,
            ),
            status_code=302,
        )

    except HTTPException:
        # Never wrap HTTPException — let FastAPI's handler produce the right status.
        raise
    except Exception as e:
        logger.error("OAuth callback failed")
        # If we got far enough to load flow_data, fire a composer
        # auto-resume failure so the paused chat doesn't hang waiting
        # on a credential that will never arrive. Errors before
        # flow_data was assigned are a no-op (helper short-circuits).
        await _composer_resume_failed(
            background_tasks, flow_data,
            error_code="unknown",
            error_message="OAuth authorization failed.",
        )
        return RedirectResponse(
            url=_build_oauth_frontend_redirect(
                status="error",
                integration=integration_name,
                error_code="internal_error",
                message="An unexpected error occurred during the OAuth flow",
            ),
            status_code=302,
        )


@router.post("/{credential_id}/oauth2/refresh", response_model=CredentialResponse)
async def refresh_oauth2_token(
    request: Request,
    credential_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    oauth_service: OAuth2Service = Depends(get_oauth2_service),
    service: CredentialService = Depends(get_credential_service)
):
    """Manually refresh an OAuth2 access token (requires admin/owner role)."""
    organization_id = current_user.current_organization_id

    try:
        # Get credential with sensitive data
        credential = await service.get_credential_for_execution(
            credential_id=credential_id,
            organization_id=organization_id
        )

        # Validate it's OAuth2
        if credential.auth_type != "oauth2":
            raise HTTPException(
                status_code=400,
                detail=f"Credential is {credential.auth_type}, not oauth2"
            )

        # Get auth_data and oauth_config
        auth_data = credential.auth_data
        oauth_config = credential.oauth_config

        if not oauth_config:
            raise HTTPException(
                status_code=400,
                detail="OAuth2 credential missing oauth_config"
            )

        refresh_token = auth_data.get("refresh_token")
        if not refresh_token:
            raise HTTPException(
                status_code=400,
                detail="OAuth2 credential missing refresh_token"
            )

        # Refresh the token. Older credentials persisted before the
        # basic-auth fix won't carry token_auth_method in oauth_config —
        # default to "body" to keep them refreshable.
        new_tokens = await oauth_service.refresh_access_token(
            refresh_token=refresh_token,
            client_id=oauth_config["client_id"],
            client_secret=oauth_config["client_secret"],
            token_url=oauth_config["token_url"],
            token_auth_method=oauth_config.get("token_auth_method", "body"),
        )

        # Update auth_data
        updated_auth_data = {
            "access_token": new_tokens["access_token"],
            "token_type": new_tokens.get("token_type", "bearer")
        }

        # Update refresh_token if provider returned a new one
        if "refresh_token" in new_tokens:
            updated_auth_data["refresh_token"] = new_tokens["refresh_token"]
        else:
            # Keep existing refresh_token
            updated_auth_data["refresh_token"] = refresh_token

        # Update expiry
        if "expires_in" in new_tokens:
            expires_at = OAuth2Service.calculate_token_expiry(new_tokens["expires_in"])
            updated_auth_data["expires_at"] = expires_at

        # Update credential in database
        from app.models.credential import OrganizationCredential
        from sqlalchemy import select
        from datetime import datetime

        async with service.db.begin():
            stmt = select(OrganizationCredential).where(
                OrganizationCredential.credential_id == credential_id,
                OrganizationCredential.organization_id == organization_id
            )
            result = await service.db.execute(stmt)
            db_credential = result.scalar_one_or_none()

            if not db_credential:
                raise CredentialNotFoundError(f"Credential not found: {credential_id}")

            # Encrypt updated auth_data
            from app.core.encryption import encrypt_credential
            encrypted_auth_data = encrypt_credential(
                auth_data=updated_auth_data,
                credential_id=credential_id
            )

            # Update database
            db_credential.encrypted_auth_data = encrypted_auth_data
            db_credential.updated_at = datetime.utcnow()

            if "expires_at" in updated_auth_data:
                from datetime import datetime as dt
                db_credential.expires_at = dt.fromisoformat(updated_auth_data["expires_at"])

            await service.db.commit()

        # Log audit event
        await service.log_audit_event(
            credential_id=credential_id,
            event_type="token_refresh",
            user_id=current_user.user_id,
            details={
                "refresh_type": "manual",
                "success": True
            }
        )

        # Return updated credential (without sensitive data)
        return await service.get_credential_by_id(
            credential_id=credential_id,
            organization_id=organization_id
        )

    except CredentialNotFoundError:
        raise HTTPException(status_code=404, detail="Credential not found")
    except CredentialAccessDeniedError:
        raise HTTPException(status_code=403, detail="Access denied")
    except OAuth2RefreshError as e:
        # Log failure
        await service.log_audit_event(
            credential_id=credential_id,
            event_type="token_refresh",
            user_id=current_user.user_id,
            details={
                "refresh_type": "manual",
                "success": False,
                "error": "token_refresh_failed"
            }
        )
        raise HTTPException(status_code=400, detail="Token refresh failed.")
    except CredentialServiceError as e:
        raise HTTPException(status_code=400, detail="Check the credential and provider settings.")
    except Exception as e:
        raise HTTPException(status_code=500, detail="Credential operation failed.")


# ==================== MCP server credentials ====================

@router.post(
    "/mcp-server",
    response_model=MCPServerCredentialResponse,
    summary="Create MCP Server credential",
    description="""
    Create a new MCP Server credential with automatic tool discovery.

    This endpoint:
    1. Connects to the specified MCP server
    2. Discovers available tools and their parameters
    3. Stores the connection details and discovered tools

    Each credential represents a connection to a different external MCP server.
    The discovered tools are stored in credentials_metadata and can be used
    in workflows.
    """
)
async def create_mcp_server_credential(
    request: CreateMCPServerCredentialRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    service: CredentialService = Depends(get_credential_service)
):
    """Create MCP Server credential with tool discovery."""
    try:
        result = await service.create_mcp_server_credential(
            organization_id=str(current_user.organization_id),
            server_url=request.server_url,
            headers=request.headers,
            display_name=request.display_name,
            created_by=str(current_user.user_id),
            make_default=request.make_default
        )
        return result
    except CredentialValidationError as e:
        raise HTTPException(status_code=400, detail="Check the credential and provider settings.")
    except CredentialServiceError as e:
        raise HTTPException(status_code=500, detail="Check the credential and provider settings.")


@router.post(
    "/{credential_id}/refresh-discovery",
    response_model=MCPRefreshDiscoveryResponse,
    summary="Refresh MCP tool discovery",
    description="""
    Refresh the discovered tools for an MCP Server credential.

    This endpoint reconnects to the MCP server and updates the list of
    available tools. Use this when the MCP server has been updated with
    new tools or when tools have been removed.

    Only works for mcp_server integration credentials.
    """
)
async def refresh_mcp_discovery(
    credential_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    service: CredentialService = Depends(get_credential_service)
):
    """Refresh MCP tool discovery for a credential."""
    try:
        result = await service.refresh_mcp_discovery(
            credential_id=credential_id,
            organization_id=str(current_user.organization_id),
            refreshed_by=str(current_user.user_id)
        )
        return result
    except CredentialNotFoundError as e:
        raise HTTPException(status_code=404, detail="Credential not found.")
    except CredentialValidationError as e:
        raise HTTPException(status_code=400, detail="Check the credential and provider settings.")
    except CredentialServiceError as e:
        raise HTTPException(status_code=500, detail="Check the credential and provider settings.")


@router.get(
    "/{credential_id}/mcp-tools",
    response_model=MCPToolsResponse,
    summary="Get MCP tools",
    description="""
    Get the list of discovered tools for an MCP Server credential.

    Returns the tools that were discovered from the MCP server,
    including their names, descriptions, and input schemas.
    """
)
async def get_mcp_tools(
    credential_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    service: CredentialService = Depends(get_credential_service)
):
    """Get discovered tools for an MCP Server credential."""
    try:
        tools = await service.get_mcp_tools(
            credential_id=credential_id,
            organization_id=str(current_user.organization_id)
        )
        return {
            "credential_id": credential_id,
            "tools": tools,
            "total_count": len(tools)
        }
    except CredentialNotFoundError as e:
        raise HTTPException(status_code=404, detail="Credential not found.")
    except CredentialValidationError as e:
        raise HTTPException(status_code=400, detail="Check the credential and provider settings.")
    except CredentialServiceError as e:
        raise HTTPException(status_code=500, detail="Check the credential and provider settings.")
