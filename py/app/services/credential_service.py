"""
Credential Service

Manages organization credentials for tools and LLM providers.
Handles CRUD operations, OAuth2 flows, encryption, and access control.

This service works with the credential database tables:
- organization_tool_credentials: Main credential storage
- modulex_oauth_providers: ModuleX-provided OAuth configs
- credential_usage_logs: Usage tracking
- audit_logs: CRUD audit trail (unified audit system, category='CREDENTIALS')

Example:
    service = CredentialService(db)

    # Create credential
    credential = await service.create_api_key_credential(
        organization_id=org_id,
        integration_name="openai",
        auth_data={"api_key": "sk-..."},
        display_name="Production API Key"
    )

    # Get credential for execution
    exec_data = await service.get_credential_for_execution(
        credential_id=credential.credential_id,
        organization_id=org_id
    )
"""

from app.services.model_endpoints import ModelEndpointError, credential_check, custom_base
import base64
import re
import uuid
import logging
from typing import Dict, List, Optional, Any, Literal
from datetime import datetime, timezone
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, update, delete, cast, Text
from sqlalchemy.exc import IntegrityError

from app.models.credential import (
    OrganizationIntegrationCredential,
    OrganizationIntegrationCredential as OrganizationToolCredential,  # Backward compatibility
    ModuleXOAuthProvider,
    CredentialUsageLog
)
from app.services.audit_service import AuditService
from app.core.encryption import (
    encrypt_credential_data,
    decrypt_credential_data,
    mask_sensitive_value
)


def _provider_failure_message(status: int) -> str:
    """Describe a failed check without forwarding provider bodies or request details."""
    if status == 401:
        return "The provider rejected the credential (401). Check the key and selected provider."
    if status == 403:
        return "The provider denied access (403). Check the credential's permissions."
    if status == 429:
        return "The provider rate-limited this check (429). Try again later."
    if 500 <= status < 600:
        return f"The provider returned a server error ({status}). Try again later."
    if 200 <= status < 300:
        return "The provider response did not match the expected format."
    return f"The provider did not validate this credential (HTTP {status})."


def get_nested_field(data: dict, field_path: str) -> Any:
    """
    Get value from nested dict using dot notation.

    Supports paths like 'data.viewer.id' to traverse nested structures.
    Used for credential validation response field checking.

    Args:
        data: The dictionary to traverse
        field_path: Dot-separated path (e.g., 'data.viewer.id')

    Returns:
        The value at the path, or None if path doesn't exist

    Example:
        >>> data = {"data": {"viewer": {"id": "123"}}}
        >>> get_nested_field(data, "data.viewer.id")
        '123'
    """
    if not isinstance(data, dict):
        return None

    keys = field_path.split(".")
    value = data
    for key in keys:
        if isinstance(value, dict) and key in value:
            value = value[key]
        else:
            return None
    return value


class BasicAuthSpec(BaseModel):
    """Optional ``test_endpoint.auth`` directive that synthesises an
    ``Authorization: Basic <b64>`` header at credential-test time.

    Placeholder values (``api_key``) resolve from auth_data; literal
    strings (``api``) are used verbatim. See brief #015. The matching
    schema field on ``modulex_integrations.schema.TestEndpoint`` is
    the integrations-side follow-up.
    """
    model_config = ConfigDict(extra="forbid")
    type: Literal["basic"] = "basic"
    username_placeholder: str
    password_placeholder: str


def strip_envvar_prefix(name: str, integration_name: str) -> str:
    """Return the stripped+lowercased form of an ``EnvVar.name``.

    ``GOOGLE_MERCHANT_CENTER_MERCHANT_ID`` for integration
    ``google_merchant_center`` -> ``merchant_id``; a name that does not
    carry the ``<INTEGRATION>_`` prefix is simply lowercased. This is the
    single source of the key-strip rule shared by ``normalize_auth_data``
    (brief #016, the name half) and the ``inject_into_auth_data`` loops in
    ``tool_executor`` / ``credentials`` (brief #021, the value half), so
    the raw<->stripped mapping never drifts between them.
    """
    prefix = f"{integration_name.upper()}_"
    if name.upper().startswith(prefix):
        return name[len(prefix):].lower()
    return name.lower()


def normalize_auth_data(
    auth_data: dict[str, Any],
    integration_name: str,
    auth_schema: dict[str, Any] | None,
) -> dict[str, Any]:
    """Bridge raw EnvVar.name keys (UI wire format) and their
    stripped+lowercased form (historical tools.py read format).

    UI ships ``POSTHOG_BASE_URL``; tools.py reads ``base_url``.
    Bridging both directions lets either side work without a per-tool
    key dance. Also bridges ``bearer_token`` <-> ``token``. Idempotent.
    See brief #016.
    """
    out = dict(auth_data)
    if auth_schema:
        for env_var in auth_schema.get("setup_environment_variables", []):
            raw = env_var.get("name", "")
            if not raw:
                continue
            stripped = strip_envvar_prefix(raw, integration_name)
            if raw in out and stripped not in out:
                out[stripped] = out[raw]
            elif stripped in out and raw not in out:
                out[raw] = out[stripped]
    if "bearer_token" in out and "token" not in out:
        out["token"] = out["bearer_token"]
    elif "token" in out and "bearer_token" not in out:
        out["bearer_token"] = out["token"]
    return out


def canonicalize_secret_field(
    auth_data: dict[str, Any],
    integration_name: str,
    auth_schema: dict[str, Any] | None,
) -> dict[str, Any]:
    """Alias an auth_schema's SECRET field to the canonical credential key.

    The FE keys ``auth_data`` by the schema field name VERBATIM (brief
    2026-06-01). ``normalize_auth_data`` strips the ``<INTEGRATION>_`` prefix,
    which lands an api_key field (``<INT>_API_KEY`` -> ``api_key``) on the
    canonical key by luck of convention, but a bearer secret
    (``<INT>_AUTH_TOKEN`` / ``_BOT_TOKEN`` / ``_API_TOKEN`` / ``_ACCESS_TOKEN``)
    strips to ``auth_token``/``bot_token``/… — NEVER the canonical ``token``
    that ``create_bearer_credential`` requires, every bearer tool reads via
    ``auth_data.get("token")``, and the bearer ``test_endpoint`` substitutes
    as ``{bearer_token}``. This maps the secret by the schema's ``sensitive``
    flag (not the field spelling) onto the canonical key, so the create AND
    test paths agree. Shared by ``credentials.canonicalize_inferred_auth_data``
    (which first selects the schema) and ``test_temporary_credential`` (which
    already has the matched schema).

    Returns a NEW dict when it canonicalises (the schema's secret was present),
    and the SAME object unchanged otherwise — callers may use that identity to
    detect a schema match. Additive and idempotent; never overwrites a value.
    """
    if not isinstance(auth_data, dict) or not auth_schema:
        return auth_data
    auth_type = auth_schema.get("auth_type")
    if auth_type not in ("api_key", "bearer_token"):
        return auth_data

    env_vars = auth_schema.get("setup_environment_variables", []) or []
    secret_names = [ev.get("name", "") for ev in env_vars if ev.get("sensitive")]
    if not secret_names and len(env_vars) == 1:
        secret_names = [env_vars[0].get("name", "")]

    secret_val = None
    for name in secret_names:
        if not name:
            continue
        secret_val = auth_data.get(name) or auth_data.get(
            strip_envvar_prefix(name, integration_name)
        )
        if secret_val:
            break
    if not secret_val:
        return auth_data

    out = dict(auth_data)
    if auth_type == "api_key":
        out.setdefault("api_key", secret_val)
    elif "token" not in out and "bearer_token" not in out:  # bearer_token
        out["token"] = secret_val
        out["bearer_token"] = secret_val
    return out


URL_LIKE_HINTS = ("base_url", "api_url", "instance_url", "ingest_url", "host", "domain", "subdomain")
_URL_API_SUFFIXES = ("/api/projects", "/api/v3", "/api/v2", "/api/v1", "/v3", "/v2", "/v1", "/api")


def normalize_url_envvar(value: str) -> str:
    """Clean up a user-supplied URL-shaped credential value (brief #019).

    Adds ``https://`` if no scheme is present, strips trailing slashes,
    and removes well-known API path suffixes the manifest URL will append
    again. Bare values without a scheme or dot (e.g. ``acme`` for
    ``OKTA_SUBDOMAIN``) are returned unchanged so subdomain-style EnvVars
    keep working.
    """
    if not isinstance(value, str) or not value.strip():
        return value
    v = value.strip()
    if "://" not in v and "." not in v:
        return v
    if not re.match(r"^https?://", v, re.IGNORECASE):
        v = "https://" + v
    v = v.rstrip("/")
    for sfx in _URL_API_SUFFIXES:
        if v.lower().endswith(sfx):
            v = v[: -len(sfx)]
            break
    return v.rstrip("/")


def append_unique_suffix(base_name: str) -> str:
    """Append a short random suffix to an AUTO-GENERATED credential display name so two
    credentials created for the same integration without an explicit name don't collide
    (e.g. 'Github-API-Key-a3f9c2ba19bd').

    Slug-style: whitespace in the base becomes hyphens and the random tag is hyphen-appended.
    Only used for system-generated defaults when the caller omits display_name — a
    user-provided name is always kept verbatim. The 48-bit tag distinguishes labels. The record UUID is the identity.
    """
    slug = re.sub(r"\s+", "-", base_name.strip())
    return f"{slug}-{uuid.uuid4().hex[:12]}"


def null_credential_refs_in_schema(obj: Any, target_id: str):
    """Recursively null every ``credential_id`` whose value == ``target_id`` in a workflow
    schema, returning ``(new_obj, count)``.

    Pure: builds a fresh structure and never mutates the input. Walking every dict/list means
    it handles both node-config storage formats uniformly — wrapped (``node.config.llm_config``)
    and direct (``node.llm_config``) — and catches every location a credential can be pinned:
    LLM nodes, each tool in a tool/agent node's list, and a knowledge node's embedding_config.

    The knowledge node's *required* ``credential_id`` is nulled too: that node already fails the
    moment its credential is deleted, and a null reads as "no knowledge base selected" — the
    correct, honest post-delete state — so no working behaviour is lost. Optional credential_id
    fields (LLM/tool/embedding) become null = "use the organization's default credential", which
    is a first-class, well-defined state in the resolver.
    """
    if isinstance(obj, dict):
        new_dict = {}
        count = 0
        for k, v in obj.items():
            if k == "credential_id" and isinstance(v, str) and v == target_id:
                new_dict[k] = None
                count += 1
            else:
                nv, c = null_credential_refs_in_schema(v, target_id)
                new_dict[k] = nv
                count += c
        return new_dict, count
    if isinstance(obj, list):
        new_list = []
        count = 0
        for item in obj:
            nv, c = null_credential_refs_in_schema(item, target_id)
            new_list.append(nv)
            count += c
        return new_list, count
    return obj, 0


async def _check_database_login(integration: str, auth: dict, schema: dict | None, auth_type: str) -> dict:
    """Check the supplied server with the connector's driver. Do not run an application query."""
    import asyncio

    connected = False
    try:
        if integration == "postgresql":
            from modulex_integrations.tools.postgresql.tools import _connect
        else:
            from modulex_integrations.tools.mysql.tools import _connect
        values = normalize_auth_data(auth, integration, schema)
        if schema and all(values.get(field) for field in ("host", "user", "password", "database")):
            async with asyncio.timeout(10):
                conn = await _connect(values)
                if integration == "postgresql":
                    await conn.close()
                else:
                    await conn.ensure_closed()
                connected = True
    except Exception:
        # Driver errors can contain hostnames, account names, DSNs and connection data.
        pass
    return {
        "is_valid": connected,
        "message": "Database connection verified." if connected else
                   "Unable to connect. Check the server, login and TLS configuration.",
        "tested_at": datetime.now(timezone.utc).isoformat(),
        "test_method": "database_connection",
        "integration_name": integration,
        "auth_type": auth_type,
    }


class CredentialServiceError(Exception):
    """Base exception for credential service errors"""


class CredentialNotFoundError(CredentialServiceError):
    """Raised when credential is not found"""


class CredentialAccessDeniedError(CredentialServiceError):
    """Raised when access to credential is denied"""


class CredentialValidationError(CredentialServiceError):
    """Raised when credential validation fails"""


class CredentialService:
    """
    Service for managing organization credentials.

    Handles:
    - CRUD operations
    - OAuth2 flows
    - API Key and Bearer Token credentials
    - Encryption/decryption
    - Access control
    - Audit logging
    - Usage tracking
    """

    def __init__(self, db: AsyncSession):
        """
        Initialize credential service.

        Args:
            db: Database session
        """
        self.db = db

    # ==================== Utility Methods ====================

    async def _handle_default_credential(
        self,
        organization_id: str,
        integration_name: str,
        make_default: bool,
        new_credential_id: uuid.UUID
    ):
        """
        Handle default credential logic when creating a new credential.

        Rules:
        1. If this is the first credential for the tool, automatically set as default
        2. If make_default=True, unset any existing default and set this as default
        3. If make_default=False and no other credentials exist, still set as default

        Args:
            organization_id: Organization ID
            integration_name: Tool name
            make_default: Whether to make this the default credential
            new_credential_id: The new credential's ID
        """
        # Check if there are existing credentials for this tool
        result = await self.db.execute(
            select(OrganizationToolCredential).where(
                and_(
                    OrganizationToolCredential.organization_id == uuid.UUID(organization_id),
                    OrganizationToolCredential.integration_name == integration_name,
                    OrganizationToolCredential.credential_id != new_credential_id
                )
            )
        )
        existing_credentials = result.scalars().all()

        # If no existing credentials, this must be default
        if not existing_credentials:
            await self.db.execute(
                update(OrganizationToolCredential)
                .where(OrganizationToolCredential.credential_id == new_credential_id)
                .values(is_default=True)
            )
        # If make_default=True, unset existing default and set this one
        elif make_default:
            # Unset all existing defaults for this tool
            await self.db.execute(
                update(OrganizationToolCredential)
                .where(
                    and_(
                        OrganizationToolCredential.organization_id == uuid.UUID(organization_id),
                        OrganizationToolCredential.integration_name == integration_name,
                        OrganizationToolCredential.is_default == True
                    )
                )
                .values(is_default=False)
            )

            # Set this credential as default
            await self.db.execute(
                update(OrganizationToolCredential)
                .where(OrganizationToolCredential.credential_id == new_credential_id)
                .values(is_default=True)
            )

        try:
            await self.db.commit()
        except IntegrityError:
            # The partial unique index uq_org_integration_creds_one_default rejected a
            # second is_default=True for this (org, integration, type) — a concurrent
            # create/set-default won the default. That is the correct outcome; leave this
            # credential non-default instead of surfacing a 500 to the creating admin.
            await self.db.rollback()
            import logging
            logging.getLogger(__name__).warning(
                "Concurrent default race for org=%s integration=%s; credential %s left non-default.",
                organization_id, integration_name, new_credential_id
            )

    async def _reassign_default_credential(
        self,
        organization_id: str,
        integration_name: str,
        deleted_credential_id: uuid.UUID,
        commit: bool = True,
    ):
        """
        Reassign the default credential when the current default is deleted.

        Prefer valid credentials, then the most recently created.

        Returns the newly-promoted credential (or None if none remain) so the caller can audit
        the change. commit=False lets delete_credential fold this into the SAME transaction as
        the delete, making delete+reassign atomic (no zero-default crash window).

        Args:
            organization_id: Organization ID
            integration_name: Tool name
            deleted_credential_id: The credential being deleted
            commit: Whether to commit here (False = caller owns the transaction)
        """
        # Find remaining credentials for this tool (excluding the deleted one)
        result = await self.db.execute(
            select(OrganizationToolCredential).where(
                and_(
                    OrganizationToolCredential.organization_id == uuid.UUID(organization_id),
                    OrganizationToolCredential.integration_name == integration_name,
                    OrganizationToolCredential.credential_id != deleted_credential_id
                )
            ).order_by(
                # Prefer user creds over the billed pool, then valid, then newest.
                OrganizationToolCredential.is_valid.desc(),
                OrganizationToolCredential.created_at.desc()
            )
        )
        remaining_credentials = result.scalars().all()

        if not remaining_credentials:
            return None

        new_default = remaining_credentials[0]
        await self.db.execute(
            update(OrganizationToolCredential)
            .where(OrganizationToolCredential.credential_id == new_default.credential_id)
            .values(is_default=True)
        )
        if commit:
            await self.db.commit()
        return new_default

    async def _purge_credential_from_workflows(
        self,
        organization_id: str,
        credential_id: uuid.UUID,
    ) -> Dict[str, int]:
        """Null every reference to a just-deleted credential in this org's workflow schemas —
        both the canonical ``workflows.workflow_schema`` and the deployment snapshots in
        ``workflow_deployments.workflow_schema`` (scheduled/live runs use the deployment's copy,
        so cleaning only the canonical schema would leave automated runs broken).

        Why this is cheap: credential deletion is a rare, admin-only action; the query is
        org-scoped (indexed) and a text-LIKE pre-filter on the UUID means only schemas that
        actually contain it are loaded and rewritten. UUIDs make false-positive matches
        effectively impossible.

        Best-effort and isolated in its own transaction: the credential is already deleted, so a
        failure here must not fail the delete — it is logged and the (rare) residual dangling ref
        simply surfaces as a clear run-time error until the workflow is reopened.
        """
        from app.models.workflow import Workflow
        from app.models.workflow_deployment import WorkflowDeployment
        import logging

        logger = logging.getLogger(__name__)
        target = str(credential_id)
        like = f"%{target}%"
        org_uuid = uuid.UUID(organization_id)
        result = {"workflows_updated": 0, "deployments_updated": 0, "refs_cleared": 0}

        try:
            # Canonical (editable) workflow schemas.
            wf_rows = (await self.db.execute(
                select(Workflow.id, Workflow.workflow_schema).where(
                    and_(
                        Workflow.organization_id == org_uuid,
                        Workflow.workflow_schema.isnot(None),
                        cast(Workflow.workflow_schema, Text).like(like),
                    )
                )
            )).all()
            for wf_id, schema in wf_rows:
                new_schema, count = null_credential_refs_in_schema(schema, target)
                if count:
                    await self.db.execute(
                        update(Workflow)
                        .where(Workflow.id == wf_id)
                        .values(
                            workflow_schema=new_schema,
                            updated_at=datetime.utcnow(),
                            # Bump so the collaborative (WebSocket) layer detects an external
                            # change and reloads rather than re-saving a stale in-memory schema.
                            edit_version=Workflow.edit_version + 1,
                        )
                    )
                    result["workflows_updated"] += 1
                    result["refs_cleared"] += count

            # Deployment snapshots — what scheduled / live runs actually execute.
            dep_rows = (await self.db.execute(
                select(WorkflowDeployment.id, WorkflowDeployment.workflow_schema).where(
                    and_(
                        WorkflowDeployment.organization_id == org_uuid,
                        WorkflowDeployment.workflow_schema.isnot(None),
                        cast(WorkflowDeployment.workflow_schema, Text).like(like),
                    )
                )
            )).all()
            for dep_id, schema in dep_rows:
                new_schema, count = null_credential_refs_in_schema(schema, target)
                if count:
                    await self.db.execute(
                        update(WorkflowDeployment)
                        .where(WorkflowDeployment.id == dep_id)
                        .values(workflow_schema=new_schema)
                    )
                    result["deployments_updated"] += 1
                    result["refs_cleared"] += count

            await self.db.commit()

            if result["refs_cleared"]:
                logger.info(
                    "Purged deleted credential %s from %s workflow(s) + %s deployment(s) "
                    "(%s ref(s) cleared) for org %s.",
                    target, result["workflows_updated"], result["deployments_updated"],
                    result["refs_cleared"], organization_id,
                )
        except Exception as e:
            await self.db.rollback()
            logger.warning(
                "Failed to purge credential %s from workflows for org %s "
                "(credential already deleted): %s", target, organization_id, e
            )

        return result

    @staticmethod
    def generate_credential_id(integration_name: str = None) -> uuid.UUID:
        """
        Generate a unique credential ID.

        Uses UUID4 for guaranteed uniqueness and security.
        No tool name included to prevent information disclosure.

        Args:
            integration_name: Deprecated, kept for backwards compatibility (ignored)

        Returns:
            UUID: Unique credential ID

        Example:
            >>> generate_credential_id()
            UUID('550e8400-e29b-41d4-a9d6-9614440000f7')
        """
        return uuid.uuid4()


    async def _validate_organization_access(
        self,
        credential_id: uuid.UUID,
        organization_id: str
    ) -> OrganizationToolCredential:
        """
        Validate that organization has access to credential.

        Args:
            credential_id: Credential ID
            organization_id: Organization ID

        Returns:
            Credential object if access granted

        Raises:
            CredentialNotFoundError: If credential not found
            CredentialAccessDeniedError: If access denied
        """
        result = await self.db.execute(
            select(OrganizationToolCredential).where(
                and_(
                    OrganizationToolCredential.credential_id == credential_id,
                    OrganizationToolCredential.organization_id == uuid.UUID(organization_id)
                )
            )
        )
        credential = result.scalar_one_or_none()

        if not credential:
            raise CredentialNotFoundError(
                f"Credential not found or access denied: {credential_id}"
            )

        return credential

    # ==================== CRUD Operations ====================

    async def list_credentials(
        self,
        organization_id: str,
        integration_name: Optional[str] = None,
        auth_type: Optional[str] = None,
        limit: int = 100,
        offset: int = 0
    ) -> List[Dict[str, Any]]:
        """
        List credentials for an organization.

        Args:
            organization_id: Organization ID
            integration_name: Optional filter by tool name
            auth_type: Optional filter by auth type (oauth2, api_key, bearer)
            limit: Max results
            offset: Pagination offset

        Returns:
            List of credential dictionaries (without sensitive data, includes integration_type)
        """
        from ..models.integration import IntegrationCatalog

        # Join with IntegrationCatalog to get integration_type and logo
        query = select(
            OrganizationToolCredential,
            IntegrationCatalog.integration_type,
            IntegrationCatalog.logo
        ).outerjoin(
            IntegrationCatalog,
            OrganizationToolCredential.integration_name == IntegrationCatalog.name
        ).where(
            OrganizationToolCredential.organization_id == uuid.UUID(organization_id)
        )

        # Exclude internal knowledge credentials from user listings
        # These are system-managed credentials for ModulexDB (native knowledge base)
        # External knowledge providers (Qdrant, Pinecone, etc.) are shown
        query = query.where(
            OrganizationToolCredential.auth_type != "internal"
        )

        # Apply filters
        if integration_name:
            query = query.where(OrganizationToolCredential.integration_name == integration_name)
        if auth_type:
            query = query.where(OrganizationToolCredential.auth_type == auth_type)

        # Order by integration_name first (for grouping), then by created_at
        query = query.order_by(
            OrganizationToolCredential.integration_name.asc(),
            OrganizationToolCredential.created_at.desc()
        )
        query = query.limit(limit).offset(offset)

        result = await self.db.execute(query)
        rows = result.all()

        # Return safe data (no sensitive info)
        return [
            {
                "credential_id": cred.credential_id,
                "integration_name": cred.integration_name,
                "integration_type": integration_type,  # Can be None if not in catalog
                "logo": logo,  # From IntegrationCatalog, can be None
                "display_name": cred.display_name,
                "auth_type": cred.auth_type,
                "is_default": cred.is_default,
                "created_at": cred.created_at.isoformat() if cred.created_at else None,
                "updated_at": cred.updated_at.isoformat() if cred.updated_at else None,
                "last_used_at": cred.last_used_at.isoformat() if cred.last_used_at else None,
                "expires_at": cred.expires_at.isoformat() if cred.expires_at else None,
                "credentials_metadata": cred.credentials_metadata
            }
            for cred, integration_type, logo in rows
        ]

    async def get_credential_by_id(
        self,
        credential_id: uuid.UUID,
        organization_id: str
    ) -> Dict[str, Any]:
        """
        Get credential details by ID with masked auth data.

        Args:
            credential_id: Credential ID
            organization_id: Organization ID

        Returns:
            Credential dictionary with masked auth_data and created_by_email

        Raises:
            CredentialNotFoundError: If not found
            CredentialAccessDeniedError: If access denied
        """
        from app.models.user import User

        credential = await self._validate_organization_access(
            credential_id, organization_id
        )

        # Get creator email if created_by exists
        created_by_email = None
        if credential.created_by:
            user_result = await self.db.execute(
                select(User).where(User.id == credential.created_by)
            )
            user = user_result.scalar_one_or_none()
            if user:
                created_by_email = user.email

        # Decrypt and mask auth data
        auth_data = decrypt_credential_data(
            organization_id=organization_id,
            credential_id=credential_id,
            encrypted_data=credential.encrypted_auth_data
        )

        # Create masked auth_data as string based on auth_type
        if credential.auth_type == "oauth2":
            masked_auth_data = "OAuth2"
        elif credential.auth_type == "api_key":
            # For API key, extract the key and mask it (show first 8 chars)
            api_key = auth_data.get("api_key", "")
            masked_auth_data = mask_sensitive_value(api_key, visible_chars=8) if api_key else "API Key"
        elif credential.auth_type in ["bearer_token", "bearer"]:
            # For bearer token, extract the token and mask it (show first 8 chars)
            token = auth_data.get("token", "")
            masked_auth_data = mask_sensitive_value(token, visible_chars=8) if token else "Bearer Token"
        else:
            # Fallback for unknown auth types
            masked_auth_data = "Credential"

        return {
            "credential_id": credential.credential_id,
            "organization_id": str(credential.organization_id),
            "integration_name": credential.integration_name,
            "display_name": credential.display_name,
            "auth_type": credential.auth_type,
            "is_default": credential.is_default,
            "auth_data_masked": masked_auth_data,
            "created_at": credential.created_at.isoformat() if credential.created_at else None,
            "created_by": str(credential.created_by) if credential.created_by else None,
            "created_by_email": created_by_email,
            "updated_at": credential.updated_at.isoformat() if credential.updated_at else None,
            "last_used_at": credential.last_used_at.isoformat() if credential.last_used_at else None,
            "expires_at": credential.expires_at.isoformat() if credential.expires_at else None
        }

    async def get_credential_details(
        self,
        credential_id: uuid.UUID,
        organization_id: str,
        include_sensitive: bool = False
    ) -> Dict[str, Any]:
        """
        Get detailed credential information.

        Args:
            credential_id: Credential ID
            organization_id: Organization ID
            include_sensitive: Whether to include masked sensitive data

        Returns:
            Detailed credential dictionary

        Raises:
            CredentialNotFoundError: If not found
            CredentialAccessDeniedError: If access denied
        """
        credential = await self._validate_organization_access(
            credential_id, organization_id
        )

        details = await self.get_credential_by_id(credential_id, organization_id)

        if include_sensitive:
            # Decrypt and mask sensitive data
            auth_data = decrypt_credential_data(
                organization_id=organization_id,
                credential_id=credential_id,
                encrypted_data=credential.encrypted_auth_data
            )

            # Mask sensitive values
            masked_auth_data = {}
            for key, value in auth_data.items():
                if isinstance(value, str) and len(value) > 10:
                    # Mask sensitive strings
                    masked_auth_data[key] = mask_sensitive_value(value, visible_chars=4)
                else:
                    masked_auth_data[key] = value

            details["auth_data_masked"] = masked_auth_data

        return details

    async def get_credential_for_execution(
        self,
        credential_id: uuid.UUID,
        organization_id: str
    ) -> Dict[str, Any]:
        """
        Get credential for tool execution (with decrypted data).

        This is used by tools via credential_manager.

        Args:
            credential_id: Credential ID
            organization_id: Organization ID

        Returns:
            Dictionary with decrypted credential data

        Raises:
            CredentialNotFoundError: If not found
            CredentialAccessDeniedError: If access denied
        """
        credential = await self._validate_organization_access(
            credential_id, organization_id
        )

        # Check if expired. tz-safe: expires_at is a DateTime(timezone=True)
        # column → the DB returns timezone-AWARE values; comparing against naive
        # datetime.utcnow() raised "can't compare offset-naive and offset-aware
        # datetimes". Coerce any naive value to UTC and compare against an aware now.
        _exp = credential.expires_at
        if _exp is not None and _exp.tzinfo is None:
            _exp = _exp.replace(tzinfo=timezone.utc)
        if _exp is not None and _exp < datetime.now(timezone.utc):
            raise CredentialServiceError(
                f"Credential expired: {credential_id}"
            )

        # Decrypt auth data
        auth_data = decrypt_credential_data(
            organization_id=organization_id,
            credential_id=credential_id,
            encrypted_data=credential.encrypted_auth_data
        )

        # Decrypt OAuth config if present
        oauth_config = None
        if credential.encrypted_oauth_config:
            oauth_config = decrypt_credential_data(
                organization_id=organization_id,
                credential_id=credential_id,
                encrypted_data=credential.encrypted_oauth_config
            )

        # Update last_used_at
        await self.db.execute(
            update(OrganizationToolCredential)
            .where(OrganizationToolCredential.credential_id == credential_id)
            .values(last_used_at=datetime.utcnow())
        )
        await self.db.commit()

        return {
            "credential_id": credential.credential_id,
            "organization_id": str(credential.organization_id),
            "integration_name": credential.integration_name,
            "auth_type": credential.auth_type,
            "auth_data": auth_data,
            "oauth_config": oauth_config
        }

    async def update_credential(
        self,
        credential_id: uuid.UUID,
        organization_id: str,
        display_name: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        updated_by: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Update credential metadata (not auth data).

        Args:
            credential_id: Credential ID
            organization_id: Organization ID
            display_name: New display name
            metadata: Updated metadata
            updated_by: User ID who updated

        Returns:
            Updated credential dictionary

        Raises:
            CredentialNotFoundError: If not found
            CredentialAccessDeniedError: If access denied
        """
        credential = await self._validate_organization_access(
            credential_id, organization_id
        )

        # Update fields
        update_data = {"updated_at": datetime.utcnow()}

        if display_name is not None:
            update_data["display_name"] = display_name
        if metadata is not None:
            # Mapped column is 'credentials_metadata'. Using 'metadata' here raised
            # AttributeError ('MetaData' object has no attribute '_bulk_update_tuples')
            # at statement build → unhandled 500 on every metadata update.
            update_data["credentials_metadata"] = metadata

        await self.db.execute(
            update(OrganizationToolCredential)
            .where(OrganizationToolCredential.credential_id == credential_id)
            .values(**update_data)
        )

        # Log audit event BEFORE commit (same transaction)
        if updated_by:
            from ..services.audit_service import AuditService
            from ..models.user import User
            from sqlalchemy import select

            # Get user email for audit log
            user_result = await self.db.execute(
                select(User.email).where(User.id == uuid.UUID(updated_by))
            )
            user_email = user_result.scalar_one_or_none() or "Unknown"

            audit = AuditService(self.db)
            await audit.log_credential_updated(
                organization_id=uuid.UUID(organization_id),
                actor_id=uuid.UUID(updated_by),
                actor_email=user_email,
                credential_id=credential_id,
                integration_name=credential.integration_name,
                display_name=credential.display_name or f"{credential.integration_name} credential"
            )

        await self.db.commit()

        # Invalidate org credentials cache
        from ..core.redis_client import redis_client
        await redis_client.delete_org_credentials_cache(organization_id)

        return await self.get_credential_by_id(credential_id, organization_id)

    async def delete_credential(
        self,
        credential_id: uuid.UUID,
        organization_id: str,
        deleted_by: Optional[str] = None
    ) -> bool:
        """
        Delete a credential (hard delete).

        If the deleted credential is the default, automatically reassign
        default status to another credential (prioritizing valid ones).

        Args:
            credential_id: Credential ID
            organization_id: Organization ID
            deleted_by: User ID who deleted

        Returns:
            True if deleted

        Raises:
            CredentialNotFoundError: If not found
            CredentialAccessDeniedError: If access denied
        """
        credential = await self._validate_organization_access(
            credential_id, organization_id
        )

        # Store info before deletion
        was_default = credential.is_default
        integration_name = credential.integration_name
        display_name = credential.display_name
        auth_type = credential.auth_type

        # Resolve the actor email once — reused for the delete audit and any reassignment audit.
        audit = None
        user_email = "Unknown"
        if deleted_by:
            from ..services.audit_service import AuditService
            from ..models.user import User
            from sqlalchemy import select

            user_result = await self.db.execute(
                select(User.email).where(User.id == uuid.UUID(deleted_by))
            )
            user_email = user_result.scalar_one_or_none() or "Unknown"

            audit = AuditService(self.db)
            await audit.log_credential_deleted(
                organization_id=uuid.UUID(organization_id),
                actor_id=uuid.UUID(deleted_by),
                actor_email=user_email,
                credential_id=credential_id,
                integration_name=integration_name,
                display_name=display_name or f"{integration_name} credential"
            )

        # Hard delete - remove from DB (audit log already added to session)
        await self.db.execute(
            delete(OrganizationToolCredential)
            .where(OrganizationToolCredential.credential_id == credential_id)
        )

        # If it was the default, promote a replacement in the SAME transaction so delete +
        # reassignment are atomic (no zero-default window if the process dies mid-way), and
        # audit the auto-change so the new default isn't chosen silently.
        if was_default:
            new_default = await self._reassign_default_credential(
                organization_id=organization_id,
                integration_name=integration_name,
                deleted_credential_id=credential_id,
                commit=False,  # caller owns the transaction
            )
            if new_default and audit is not None:
                await audit.log_default_credential_changed(
                    organization_id=uuid.UUID(organization_id),
                    actor_id=uuid.UUID(deleted_by),
                    actor_email=user_email,
                    credential_id=new_default.credential_id,
                    integration_name=integration_name,
                    display_name=new_default.display_name or f"{integration_name} credential",
                )

        # Single commit: verification cleanup + delete audit + hard delete + reassignment +
        # reassignment audit all land atomically.
        await self.db.commit()

        # Invalidate org credentials cache AFTER the reassignment is committed, so a concurrent
        # reader can't repopulate a stale no-default snapshot.
        from ..core.redis_client import redis_client
        await redis_client.delete_org_credentials_cache(organization_id)

        # Best-effort: null this credential out of any workflow / deployment schema that pinned
        # it, so a deleted credential never stays referenced. Affected nodes fall back to the
        # org default. Own transaction; failures are logged and never block the delete.
        await self._purge_credential_from_workflows(organization_id, credential_id)

        return True

    async def set_default_credential(
        self,
        credential_id: uuid.UUID,
        organization_id: str,
        updated_by: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Set a credential as the default for its tool.

        This will unset any existing default credential for the same tool.

        Args:
            credential_id: Credential ID to set as default
            organization_id: Organization ID
            updated_by: User ID who performed this action

        Returns:
            Updated credential dictionary

        Raises:
            CredentialNotFoundError: If not found
            CredentialAccessDeniedError: If access denied
        """
        credential = await self._validate_organization_access(
            credential_id, organization_id
        )

        # If already default, do nothing
        if credential.is_default:
            return await self.get_credential_by_id(credential_id, organization_id)

        # Unset any existing default for this tool
        await self.db.execute(
            update(OrganizationToolCredential)
            .where(
                and_(
                    OrganizationToolCredential.organization_id == uuid.UUID(organization_id),
                    OrganizationToolCredential.integration_name == credential.integration_name,
                    OrganizationToolCredential.is_default == True
                )
            )
            .values(is_default=False)
        )

        # Set this credential as default
        await self.db.execute(
            update(OrganizationToolCredential)
            .where(OrganizationToolCredential.credential_id == credential_id)
            .values(is_default=True, updated_at=datetime.utcnow())
        )

        # Log audit event BEFORE commit (in the same transaction)
        if updated_by:
            from ..services.audit_service import AuditService
            from ..models.user import User
            from sqlalchemy import select

            # Get user email for audit log
            user_result = await self.db.execute(
                select(User.email).where(User.id == uuid.UUID(updated_by))
            )
            user_email = user_result.scalar_one_or_none() or "Unknown"

            audit = AuditService(self.db)
            await audit.log_default_credential_changed(
                organization_id=uuid.UUID(organization_id),
                actor_id=uuid.UUID(updated_by),
                actor_email=user_email,
                credential_id=credential_id,
                integration_name=credential.integration_name,
                display_name=credential.display_name or f"{credential.integration_name} credential"
            )

        # Commit the transaction (includes both the update and the audit log)
        await self.db.commit()

        # Invalidate org credentials cache
        from ..core.redis_client import redis_client
        await redis_client.delete_org_credentials_cache(organization_id)

        return await self.get_credential_by_id(credential_id, organization_id)

    # ==================== Audit & Usage Logging ====================

    async def log_audit_event(
        self,
        credential_id: uuid.UUID,
        event_type: str,
        user_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None
    ):
        """
        Log an audit event for a credential.

        Args:
            credential_id: Credential ID
            event_type: Type of event (e.g., "created", "updated", "deleted")
            user_id: User who performed the action
            details: Additional event details
        """
        # Get credential to get organization_id, integration_name, auth_type
        result = await self.db.execute(
            select(OrganizationToolCredential).where(
                OrganizationToolCredential.credential_id == credential_id
            )
        )
        credential = result.scalar_one_or_none()

        if not credential:
            # If credential not found (e.g., already deleted), skip audit log
            return

        # Use AuditService for unified audit logging
        audit_service = AuditService(self.db)

        # Map event_type to operation
        operation_map = {
            'created': 'CREDENTIAL_CREATED',
            'updated': 'CREDENTIAL_UPDATED',
            'deleted': 'CREDENTIAL_DELETED',
            'rotated': 'CREDENTIAL_ROTATED',
            'revoked': 'CREDENTIAL_REVOKED',
            'activated': 'CREDENTIAL_ACTIVATED',
            'deactivated': 'CREDENTIAL_DEACTIVATED'
        }
        operation = operation_map.get(event_type, f'CREDENTIAL_{event_type.upper()}')

        # Create audit log message
        message = f"{event_type.capitalize()} credential for integration '{credential.integration_name}'"
        if details and 'display_name' in details:
            message += f" ({details['display_name']})"

        # Prepare metadata
        metadata = {
            'integration_name': credential.integration_name,
            'auth_type': credential.auth_type,
            **(details or {})
        }

        await audit_service._log(
            organization_id=credential.organization_id,
            category='CREDENTIALS',
            operation=operation,
            message=message,
            actor_id=uuid.UUID(str(user_id)) if user_id else None,
            target_id=credential_id,
            metadata=metadata
        )

    async def log_credential_usage(
        self,
        credential_id: uuid.UUID,
        action: str,
        success: bool,
        metadata: Optional[Dict[str, Any]] = None
    ):
        """
        Log credential usage for analytics.

        Args:
            credential_id: Credential ID
            action: Action performed (e.g., "list_repositories")
            success: Whether action succeeded
            metadata: Additional metadata
        """
        # Get credential to get organization_id and integration_name
        try:
            result = await self.db.execute(
                select(OrganizationToolCredential).where(
                    OrganizationToolCredential.credential_id == credential_id
                )
            )
            credential = result.scalar_one_or_none()

            if not credential:
                return  # Don't fail if credential not found

            now = datetime.utcnow()
            self.db.add(CredentialUsageLog(
                credential_id=credential_id,
                organization_id=credential.organization_id,
                integration_name=credential.integration_name,
                integration_type=credential.integration_type,
                auth_type=credential.auth_type,
                service_name="test_credential",
                month_offset=now.year * 12 + now.month,
                executed_at=now,
                success=success,
                error_message=None if success else "Credential check failed",
            ))
            await self.db.commit()
        except Exception:
            await self.db.rollback()
            logging.getLogger(__name__).warning("Credential usage recording failed")

    async def get_usage_statistics(
        self,
        credential_id: uuid.UUID,
        organization_id: str,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None
    ) -> Dict[str, Any]:
        """
        Get usage statistics for a credential.

        Args:
            credential_id: Credential ID
            organization_id: Organization ID
            start_date: Start of time range
            end_date: End of time range

        Returns:
            Usage statistics dictionary
        """
        # Validate access
        await self._validate_organization_access(credential_id, organization_id)

        query = select(CredentialUsageLog).where(
            CredentialUsageLog.credential_id == credential_id
        )

        if start_date:
            query = query.where(CredentialUsageLog.executed_at >= start_date)
        if end_date:
            query = query.where(CredentialUsageLog.executed_at <= end_date)

        result = await self.db.execute(query)
        logs = result.scalars().all()

        # Calculate statistics
        total_calls = len(logs)
        successful_calls = sum(1 for log in logs if log.success)
        failed_calls = total_calls - successful_calls

        # Action breakdown
        action_counts = {}
        for log in logs:
            action_counts[log.service_name] = action_counts.get(log.service_name, 0) + 1

        return {
            "credential_id": credential_id,
            "total_calls": total_calls,
            "successful_calls": successful_calls,
            "failed_calls": failed_calls,
            "success_rate": (successful_calls / total_calls * 100) if total_calls > 0 else 0,
            "action_breakdown": action_counts,
            "start_date": start_date.isoformat() if start_date else None,
            "end_date": end_date.isoformat() if end_date else None
        }

    async def get_audit_logs(
        self,
        credential_id: uuid.UUID,
        organization_id: str,
        limit: int = 100,
        offset: int = 0
    ) -> List[Dict[str, Any]]:
        """
        Get audit logs for a credential from unified AuditLog system.

        Args:
            credential_id: Credential ID
            organization_id: Organization ID
            limit: Max results
            offset: Pagination offset

        Returns:
            List of audit log dictionaries
        """
        from app.models.audit_log import AuditLog

        # Validate access
        await self._validate_organization_access(credential_id, organization_id)

        # Query unified audit logs for this credential
        query = select(AuditLog).where(
            and_(
                AuditLog.target_id == credential_id,
                AuditLog.category == 'CREDENTIALS',
                AuditLog.organization_id == uuid.UUID(organization_id)
            )
        ).order_by(
            AuditLog.audit_time.desc()
        ).limit(limit).offset(offset)

        result = await self.db.execute(query)
        logs = result.scalars().all()

        return [
            {
                "id": str(log.id),
                "credential_id": str(log.target_id),
                "event_type": log.operation,
                "user_id": str(log.actor_id) if log.actor_id else None,
                "message": log.message,
                "changes": {},
                "ip_address": None,
                "user_agent": None,
                "timestamp": log.audit_time.isoformat() if log.audit_time else None
            }
            for log in logs
        ]

    # ==================== API Key Credentials ====================

    async def create_api_key_credential(
        self,
        organization_id: str,
        integration_name: str,
        auth_data: Dict[str, Any],
        display_name: Optional[str] = None,
        created_by: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        make_default: bool = False
    ) -> Dict[str, Any]:
        """
        Create an API Key credential.

        Args:
            organization_id: Organization ID
            integration_name: Name of the tool (e.g., "openai", "anthropic")
            auth_data: Authentication data (must contain "api_key")
            display_name: Display name for this credential (must be slug format)
            created_by: User ID who created this
            metadata: Additional metadata
            make_default: Whether to make this the default credential for the tool

        Returns:
            Created credential dictionary

        Raises:
            CredentialValidationError: If auth_data or display_name is invalid

        Example:
            credential = await service.create_api_key_credential(
                organization_id="org_123",
                integration_name="openai",
                auth_data={
                    "api_key": "sk-...",
                    "organization_id": "org-..."  # optional
                },
                display_name="production-openai-key",
                make_default=True
            )
        """
        try:
            custom_base(integration_name, auth_data)
        except ModelEndpointError as exc:
            raise CredentialValidationError(str(exc)) from None

        # Validate auth_data
        if "api_key" not in auth_data:
            raise CredentialValidationError(
                "auth_data must contain 'api_key'"
            )

        # Get integration_type from catalog
        from ..models.integration import IntegrationCatalog
        from sqlalchemy import select

        result = await self.db.execute(
            select(IntegrationCatalog.integration_type).where(
                IntegrationCatalog.name == integration_name
            )
        )
        integration_type = result.scalar_one_or_none()

        # Default to 'tool' if not found in catalog
        if not integration_type:
            integration_type = 'tool'

        # Generate default display_name if not provided
        if not display_name:
            display_name = append_unique_suffix(f"{integration_name.title()} API Key")

        # Generate credential ID
        credential_id = self.generate_credential_id(integration_name)

        # Encrypt auth data
        encrypted_auth_data = encrypt_credential_data(
            organization_id=organization_id,
            credential_id=credential_id,
            data=auth_data
        )

        # Create credential
        credential = OrganizationToolCredential(
            credential_id=credential_id,
            organization_id=uuid.UUID(organization_id),
            integration_name=integration_name,
            integration_type=integration_type,
            display_name=display_name,
            encrypted_auth_data=encrypted_auth_data,
            encrypted_oauth_config=None,
            auth_type="api_key",
            created_by=uuid.UUID(created_by) if created_by else None,
            # Mapped column is 'credentials_metadata'; 'metadata' is SQLAlchemy's reserved
            # MetaData attr — passing it silently discarded the value (never persisted).
            credentials_metadata=metadata or {}
        )

        self.db.add(credential)

        # Log audit event BEFORE commit (same transaction)
        if created_by:
            from ..services.audit_service import AuditService
            from ..models.user import User
            from sqlalchemy import select

            # Get user email for audit log
            user_result = await self.db.execute(
                select(User.email).where(User.id == uuid.UUID(created_by))
            )
            user_email = user_result.scalar_one_or_none() or "Unknown"

            audit = AuditService(self.db)
            await audit.log_credential_created(
                organization_id=uuid.UUID(organization_id),
                actor_id=uuid.UUID(created_by),
                actor_email=user_email,
                credential_id=credential_id,
                integration_name=integration_name,
                display_name=display_name,
                auth_type="api_key"
            )

        await self.db.commit()
        await self.db.refresh(credential)

        # Invalidate org credentials cache
        from ..core.redis_client import redis_client
        await redis_client.delete_org_credentials_cache(organization_id)

        # Handle default credential logic (separate transaction)
        await self._handle_default_credential(
            organization_id=organization_id,
            integration_name=integration_name,
            make_default=make_default,
            new_credential_id=credential_id
        )

        return await self.get_credential_by_id(credential_id, organization_id)

    # ==================== Custom Credentials ====================

    async def create_custom_credential(
        self,
        organization_id: str,
        integration_name: str,
        auth_data: Dict[str, Any],
        display_name: Optional[str] = None,
        created_by: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        make_default: bool = False
    ) -> Dict[str, Any]:
        """
        Create a custom credential with arbitrary auth_data fields.

        Used for integrations that require multiple authentication fields
        (e.g., AWS Bedrock with access_key_id, secret_access_key, region).

        Args:
            organization_id: Organization ID
            integration_name: Name of the integration (e.g., "bedrock")
            auth_data: Authentication data (arbitrary key-value pairs)
            display_name: Display name for this credential
            created_by: User ID who created this
            metadata: Additional metadata
            make_default: Whether to make this the default credential

        Returns:
            Created credential dictionary

        Raises:
            CredentialValidationError: If auth_data is empty or display_name is invalid
        """
        if not auth_data:
            raise CredentialValidationError("auth_data must not be empty for custom credentials")

        # Get integration_type from catalog
        from ..models.integration import IntegrationCatalog
        from sqlalchemy import select

        result = await self.db.execute(
            select(IntegrationCatalog.integration_type).where(
                IntegrationCatalog.name == integration_name
            )
        )
        integration_type = result.scalar_one_or_none()

        if not integration_type:
            integration_type = 'tool'

        # Generate default display_name if not provided
        if not display_name:
            display_name = append_unique_suffix(f"{integration_name.title()} Custom Credential")

        # Generate credential ID
        credential_id = self.generate_credential_id(integration_name)

        # Encrypt auth data
        encrypted_auth_data = encrypt_credential_data(
            organization_id=organization_id,
            credential_id=credential_id,
            data=auth_data
        )

        # Create credential
        credential = OrganizationToolCredential(
            credential_id=credential_id,
            organization_id=uuid.UUID(organization_id),
            integration_name=integration_name,
            integration_type=integration_type,
            display_name=display_name,
            encrypted_auth_data=encrypted_auth_data,
            encrypted_oauth_config=None,
            auth_type="custom",
            created_by=uuid.UUID(created_by) if created_by else None,
            # 'credentials_metadata' is the mapped column ('metadata' is reserved).
            credentials_metadata=metadata or {}
        )

        self.db.add(credential)

        # Log audit event
        if created_by:
            from ..services.audit_service import AuditService
            from ..models.user import User
            from sqlalchemy import select

            user_result = await self.db.execute(
                select(User.email).where(User.id == uuid.UUID(created_by))
            )
            user_email = user_result.scalar_one_or_none() or "Unknown"

            audit = AuditService(self.db)
            await audit.log_credential_created(
                organization_id=uuid.UUID(organization_id),
                actor_id=uuid.UUID(created_by),
                actor_email=user_email,
                credential_id=credential_id,
                integration_name=integration_name,
                display_name=display_name,
                auth_type="custom"
            )

        await self.db.commit()
        await self.db.refresh(credential)

        # Invalidate org credentials cache
        from ..core.redis_client import redis_client
        await redis_client.delete_org_credentials_cache(organization_id)

        # Handle default credential logic
        await self._handle_default_credential(
            organization_id=organization_id,
            integration_name=integration_name,
            make_default=make_default,
            new_credential_id=credential_id
        )

        return await self.get_credential_by_id(credential_id, organization_id)

    # ==================== Bearer Token Credentials ====================

    async def create_bearer_credential(
        self,
        organization_id: str,
        integration_name: str,
        auth_data: Dict[str, Any],
        display_name: Optional[str] = None,
        created_by: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        expires_at: Optional[datetime] = None,
        make_default: bool = False
    ) -> Dict[str, Any]:
        """
        Create a Bearer Token credential.

        Args:
            organization_id: Organization ID
            integration_name: Name of the tool
            auth_data: Authentication data (must contain "token")
            display_name: Display name for this credential (must be slug format)
            created_by: User ID who created this
            metadata: Additional metadata
            expires_at: Optional expiration date
            make_default: Whether to make this the default credential for the tool

        Returns:
            Created credential dictionary

        Raises:
            CredentialValidationError: If auth_data or display_name is invalid

        Example:
            credential = await service.create_bearer_credential(
                organization_id="org_123",
                integration_name="slack",
                auth_data={"token": "xoxb-..."},
                display_name="slack-bot-token",
                make_default=True
            )
        """
        # Validate auth_data - support both "token" and "bearer_token" keys
        if "token" not in auth_data and "bearer_token" not in auth_data:
            raise CredentialValidationError("auth_data must contain 'token' or 'bearer_token'")

        # Normalize to use "token" key internally
        if "bearer_token" in auth_data and "token" not in auth_data:
            auth_data["token"] = auth_data["bearer_token"]

        # Get integration_type from catalog
        from ..models.integration import IntegrationCatalog
        from sqlalchemy import select

        result = await self.db.execute(
            select(IntegrationCatalog.integration_type).where(
                IntegrationCatalog.name == integration_name
            )
        )
        integration_type = result.scalar_one_or_none()

        # Default to 'tool' if not found in catalog
        if not integration_type:
            integration_type = 'tool'

        # Generate default display_name if not provided
        if not display_name:
            display_name = append_unique_suffix(f"{integration_name.title()} Bearer Token")

        # Generate credential ID
        credential_id = self.generate_credential_id(integration_name)

        # Encrypt auth data
        encrypted_auth_data = encrypt_credential_data(
            organization_id=organization_id,
            credential_id=credential_id,
            data=auth_data
        )

        # Create credential
        credential = OrganizationToolCredential(
            credential_id=credential_id,
            organization_id=uuid.UUID(organization_id),
            integration_name=integration_name,
            integration_type=integration_type,
            display_name=display_name,
            encrypted_auth_data=encrypted_auth_data,
            encrypted_oauth_config=None,
            auth_type="bearer_token",
            created_by=uuid.UUID(created_by) if created_by else None,
            expires_at=expires_at,
            # 'credentials_metadata' is the mapped column ('metadata' is reserved).
            credentials_metadata=metadata or {}
        )

        self.db.add(credential)

        # Log audit event BEFORE commit (same transaction)
        if created_by:
            from ..services.audit_service import AuditService
            from ..models.user import User
            from sqlalchemy import select

            # Get user email for audit log
            user_result = await self.db.execute(
                select(User.email).where(User.id == uuid.UUID(created_by))
            )
            user_email = user_result.scalar_one_or_none() or "Unknown"

            audit = AuditService(self.db)
            await audit.log_credential_created(
                organization_id=uuid.UUID(organization_id),
                actor_id=uuid.UUID(created_by),
                actor_email=user_email,
                credential_id=credential_id,
                integration_name=integration_name,
                display_name=display_name,
                auth_type="bearer_token"
            )

        await self.db.commit()
        await self.db.refresh(credential)

        # Invalidate org credentials cache
        from ..core.redis_client import redis_client
        await redis_client.delete_org_credentials_cache(organization_id)

        # Handle default credential logic (separate transaction)
        await self._handle_default_credential(
            organization_id=organization_id,
            integration_name=integration_name,
            make_default=make_default,
            new_credential_id=credential_id
        )

        return await self.get_credential_by_id(credential_id, organization_id)

    # ==================== OAuth2 Credentials ====================

    async def create_oauth2_credential(
        self,
        organization_id: str,
        integration_name: str,
        auth_data: Dict[str, Any],
        oauth_config: Dict[str, Any],
        display_name: Optional[str] = None,
        created_by: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        make_default: bool = False
    ) -> Dict[str, Any]:
        """
        Create an OAuth2 credential.

        Args:
            organization_id: Organization ID
            integration_name: Name of the tool
            auth_data: OAuth2 tokens (access_token, refresh_token, expires_at)
            oauth_config: OAuth2 configuration (client_id, client_secret, token_url)
            display_name: Display name for this credential (must be slug format)
            created_by: User ID who created this
            metadata: Additional metadata
            make_default: Whether to make this the default credential for the tool

        Returns:
            Created credential dictionary

        Raises:
            CredentialValidationError: If data or display_name is invalid

        Example:
            credential = await service.create_oauth2_credential(
                organization_id="org_123",
                integration_name="github",
                auth_data={
                    "access_token": "gho_...",
                    "refresh_token": "ghr_...",
                    "expires_at": "2025-01-19T10:00:00",
                    "token_type": "bearer",
                    "scope": "repo,user"
                },
                oauth_config={
                    "client_id": "Iv1...",
                    "client_secret": "...",
                    "token_url": "https://github.com/login/oauth/access_token"
                },
                display_name="company-github",
                make_default=True
            )
        """
        # Validate auth_data
        required_auth_fields = ["access_token"]
        for field in required_auth_fields:
            if field not in auth_data:
                raise CredentialValidationError(f"auth_data must contain '{field}'")

        # Validate oauth_config
        required_config_fields = ["token_url"]
        for field in required_config_fields:
            if field not in oauth_config:
                raise CredentialValidationError(f"oauth_config must contain '{field}'")

        # Get integration_type from catalog
        from ..models.integration import IntegrationCatalog
        from sqlalchemy import select

        result = await self.db.execute(
            select(IntegrationCatalog.integration_type).where(
                IntegrationCatalog.name == integration_name
            )
        )
        integration_type = result.scalar_one_or_none()

        # Default to 'tool' if not found in catalog
        if not integration_type:
            integration_type = 'tool'

        # Generate default display_name if not provided
        if not display_name:
            display_name = append_unique_suffix(f"{integration_name.title()} OAuth2")

        # Generate credential ID
        credential_id = self.generate_credential_id(integration_name)

        # Encrypt auth data
        encrypted_auth_data = encrypt_credential_data(
            organization_id=organization_id,
            credential_id=credential_id,
            data=auth_data
        )

        # Encrypt OAuth config
        encrypted_oauth_config = encrypt_credential_data(
            organization_id=organization_id,
            credential_id=credential_id,
            data=oauth_config
        )

        # Calculate expires_at if provided
        expires_at = None
        if "expires_at" in auth_data:
            if isinstance(auth_data["expires_at"], str):
                expires_at = datetime.fromisoformat(auth_data["expires_at"])
            elif isinstance(auth_data["expires_at"], datetime):
                expires_at = auth_data["expires_at"]

        # Create credential
        credential = OrganizationToolCredential(
            credential_id=credential_id,
            organization_id=uuid.UUID(organization_id),
            integration_name=integration_name,
            integration_type=integration_type,
            display_name=display_name or f"{integration_name.title()} OAuth2",
            encrypted_auth_data=encrypted_auth_data,
            encrypted_oauth_config=encrypted_oauth_config,
            auth_type="oauth2",
            created_by=uuid.UUID(created_by) if created_by else None,
            expires_at=expires_at,
            # 'credentials_metadata' is the mapped column ('metadata' is reserved).
            credentials_metadata=metadata or {}
        )

        self.db.add(credential)

        # Log audit event BEFORE commit (same transaction)
        if created_by:
            from ..services.audit_service import AuditService
            from ..models.user import User
            from sqlalchemy import select

            # Get user email for audit log
            user_result = await self.db.execute(
                select(User.email).where(User.id == uuid.UUID(created_by))
            )
            user_email = user_result.scalar_one_or_none() or "Unknown"

            audit = AuditService(self.db)
            await audit.log_credential_created(
                organization_id=uuid.UUID(organization_id),
                actor_id=uuid.UUID(created_by),
                actor_email=user_email,
                credential_id=credential_id,
                integration_name=integration_name,
                display_name=display_name or f"{integration_name.title()} OAuth2",
                auth_type="oauth2"
            )

        await self.db.commit()
        await self.db.refresh(credential)

        # Invalidate org credentials cache
        from ..core.redis_client import redis_client
        await redis_client.delete_org_credentials_cache(organization_id)

        # Handle default credential logic (separate transaction)
        await self._handle_default_credential(
            organization_id=organization_id,
            integration_name=integration_name,
            make_default=make_default,
            new_credential_id=credential_id
        )

        return await self.get_credential_by_id(credential_id, organization_id)

    # ==================== Credential verification ====================

    async def test_temporary_credential(
        self,
        organization_id: str,
        integration_name: str,
        auth_type: str,
        auth_data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Test a credential WITHOUT saving it to database.

        This is used for pre-validation before credential creation.
        User can test their API key/bearer token to ensure it works
        before actually saving it.

        Args:
            organization_id: Organization ID (for audit logging only)
            integration_name: Name of the tool (e.g., "github", "linear")
            auth_type: Type of auth ("oauth2", "api_key", "bearer_token")
            auth_data: Authentication data to test

        Returns:
            Test result dictionary

        Example:
            result = await service.test_temporary_credential(
                organization_id="org_123",
                integration_name="linear",
                auth_type="bearer_token",
                auth_data={"token": "lin_api_xxxxx"}
            )
        """
        import httpx
        from app.services.integration_loader import get_integration_loader

        try:
            # Load integration schema
            loader = get_integration_loader()
            integration = await loader.get_integration(integration_name)

            # Find the matching auth_schema
            auth_schemas = integration.get("auth_schemas", [])
            matched_schema: dict[str, Any] | None = None
            test_endpoint = None

            for schema in auth_schemas:
                if schema.get("auth_type") == auth_type:
                    matched_schema = schema
                    test_endpoint = schema.get("test_endpoint")
                    break

            if integration_name in ("mysql", "postgresql"):
                return await _check_database_login(integration_name, auth_data, matched_schema, auth_type)

            if not test_endpoint:
                # Special handling for MCP Server - test via discovery
                if integration_name == "mcp_server":
                    return await self._test_mcp_server_connection(
                        auth_data=auth_data,
                        integration_name=integration_name,
                        auth_type=auth_type
                    )

                # No test endpoint defined - can't test without saving
                return {
                    "is_valid": False,
                    "message": f"No test endpoint defined for {integration_name} {auth_type}. Save credential to test.",
                    "tested_at": datetime.utcnow().isoformat(),
                    "test_method": "none",
                    "integration_name": integration_name,
                    "auth_type": auth_type
                }

            # Special handling for AWS Bedrock (requires SigV4 signing)
            if integration_name == "bedrock":
                return await self._test_bedrock_credential(auth_data)

            # Prepare test request
            url = test_endpoint["url"]
            method = test_endpoint.get("method", "GET").upper()
            headers = test_endpoint.get("headers", {}).copy()
            body = test_endpoint.get("body", {})
            params = test_endpoint.get("params", {})

            # Import logging
            import logging
            logger = logging.getLogger(__name__)
            logger.info(f"[TEST_CREDENTIAL] Testing {integration_name} with auth_type={auth_type}")
            logger.info(f"[TEST_CREDENTIAL] Original URL: {url}")
            logger.info(f"[TEST_CREDENTIAL] Auth data keys: {list(auth_data.keys())}")

            # Canonicalise the schema's sensitive secret to api_key/token+
            # bearer_token BEFORE the strip-bridge, so a pre-save Test matches
            # what Save persists (the FE keys auth_data by the schema field
            # name verbatim — e.g. a bearer SENTRY_AUTH_TOKEN strips to
            # auth_token, never the canonical token the {bearer_token}
            # test_endpoint placeholder needs). Same rule as the create path.
            auth_data = canonicalize_secret_field(
                auth_data, integration_name, matched_schema
            )
            # Bridge raw <-> stripped key forms so UI and tools.py agree (brief #016).
            augmented_auth_data = normalize_auth_data(
                auth_data, integration_name, matched_schema
            )
            # Second pass: inject defaults for optional env_vars / fields not supplied.
            if matched_schema:
                env_vars = matched_schema.get("setup_environment_variables", [])
                fields = matched_schema.get("fields", [])

                if env_vars:
                    prefix = f"{integration_name.upper()}_"
                    for env_var in env_vars:
                        default_value = env_var.get("default")
                        if default_value and not env_var.get("required", True):
                            env_name = env_var.get("name", "")
                            if env_name.upper().startswith(prefix):
                                placeholder_key = env_name[len(prefix):].lower()
                            else:
                                placeholder_key = env_name.lower()
                            if placeholder_key not in augmented_auth_data:
                                augmented_auth_data[placeholder_key] = default_value

                if fields:
                    for field in fields:
                        default_value = field.get("default")
                        if default_value and not field.get("required", True):
                            field_name = field.get("name", "")
                            if field_name not in augmented_auth_data:
                                augmented_auth_data[field_name] = default_value

            # Final pass: bridge any defaults-injected stripped keys back to raw form
            # so test_endpoint URL placeholders like {POSTHOG_BASE_URL} resolve.
            augmented_auth_data = normalize_auth_data(
                augmented_auth_data, integration_name, matched_schema
            )

            # Normalize URL-shaped credential values so manifests don't break on
            # missing-scheme / duplicate-path user input (brief #019).
            for _k, _v in list(augmented_auth_data.items()):
                if isinstance(_v, str) and any(h in _k.lower() for h in URL_LIKE_HINTS):
                    augmented_auth_data[_k] = normalize_url_envvar(_v)

            # Replace placeholders in URL, headers, and body using auth_data keys
            # Supports both {placeholder} and {{placeholder}} formats
            # For custom auth types, all auth_data keys are available as placeholders

            # Replace placeholders in URL
            for placeholder, value in augmented_auth_data.items():
                if value and isinstance(value, str):
                    # Try both single and double brace patterns
                    # IMPORTANT: Check double braces FIRST (more specific pattern)
                    # Otherwise {{api_key}} gets partially matched by {api_key}
                    double_pattern = f"{{{{{placeholder}}}}}"  # {{placeholder}}
                    single_pattern = f"{{{placeholder}}}"  # {placeholder}

                    if double_pattern in url:
                        url = url.replace(double_pattern, value)
                        logger.info(f"[TEST_CREDENTIAL] Replaced {{{{{placeholder}}}}} in URL")
                    elif single_pattern in url:
                        url = url.replace(single_pattern, value)
                        logger.info(f"[TEST_CREDENTIAL] Replaced {{{placeholder}}} in URL")

            # NOTE: do not log the final URL — after placeholder substitution it
            # can contain the api_key in the path/query. The per-placeholder
            # "Replaced ... in URL" lines above preserve the diagnostic signal.
            logger.info(f"[TEST_CREDENTIAL] Header placeholders: {list(headers.keys())}")

            # Replace placeholders in headers
            # IMPORTANT: Check double braces FIRST (more specific pattern)
            for key, header_value in headers.items():
                if isinstance(header_value, str):
                    for placeholder, auth_value in augmented_auth_data.items():
                        if auth_value and isinstance(auth_value, str):
                            double_pattern = f"{{{{{placeholder}}}}}"  # {{placeholder}}
                            single_pattern = f"{{{placeholder}}}"  # {placeholder}
                            if double_pattern in header_value:
                                headers[key] = header_value.replace(double_pattern, auth_value)
                                header_value = headers[key]
                                logger.info(f"[TEST_CREDENTIAL] Replaced {{{{{placeholder}}}}} in header")
                            elif single_pattern in header_value:
                                headers[key] = header_value.replace(single_pattern, auth_value)
                                header_value = headers[key]
                                logger.info(f"[TEST_CREDENTIAL] Replaced {{{placeholder}}} in header")

            logger.info(f"[TEST_CREDENTIAL] Final headers: {list(headers.keys())}")

            # Replace placeholders in body
            # IMPORTANT: Check double braces FIRST (more specific pattern)
            if body:
                import json
                body_str = json.dumps(body)
                for placeholder, auth_value in augmented_auth_data.items():
                    if auth_value and isinstance(auth_value, str):
                        double_pattern = f"{{{{{placeholder}}}}}"  # {{placeholder}}
                        single_pattern = f"{{{placeholder}}}"  # {placeholder}
                        if double_pattern in body_str:
                            body_str = body_str.replace(double_pattern, auth_value)
                        elif single_pattern in body_str:
                            body_str = body_str.replace(single_pattern, auth_value)
                body = json.loads(body_str)

            # Replace placeholders in params (brief #015)
            if params:
                new_params = {}
                for key, value in params.items():
                    if isinstance(value, str):
                        for placeholder, auth_value in augmented_auth_data.items():
                            if auth_value and isinstance(auth_value, str):
                                double_pattern = f"{{{{{placeholder}}}}}"
                                single_pattern = f"{{{placeholder}}}"
                                if double_pattern in value:
                                    value = value.replace(double_pattern, auth_value)
                                elif single_pattern in value:
                                    value = value.replace(single_pattern, auth_value)
                    new_params[key] = value
                params = new_params

            # Synthesise Basic Auth header from test_endpoint.auth (brief #015)
            auth_spec = test_endpoint.get("auth")
            if auth_spec and auth_spec.get("type") == "basic":
                spec = BasicAuthSpec.model_validate(auth_spec)
                user_val = augmented_auth_data.get(spec.username_placeholder, spec.username_placeholder)
                pass_val = augmented_auth_data.get(spec.password_placeholder, spec.password_placeholder)
                b64 = base64.b64encode(f"{user_val}:{pass_val}".encode()).decode()
                headers["Authorization"] = f"Basic {b64}"

            # Make the test API request
            url, transport = credential_check(integration_name, auth_data, url)
            async with httpx.AsyncClient(transport=transport, trust_env=False, timeout=10.0) as client:
                if method == "GET":
                    response = await client.get(url, headers=headers, params=params if params else None)
                elif method == "POST":
                    response = await client.post(url, headers=headers, json=body if body else None, params=params if params else None)
                elif method == "PUT":
                    response = await client.put(url, headers=headers, json=body if body else None, params=params if params else None)
                else:
                    raise ValueError(f"Unsupported HTTP method: {method}")

            # Validate response
            success_indicators = test_endpoint.get("success_indicators", {})
            expected_status_codes = success_indicators.get("status_codes", [200])
            expected_fields = success_indicators.get("response_fields", [])
            expected_values = success_indicators.get("response_values", {})

            is_valid = True
            validation_errors = []

            # Check status code
            if response.status_code not in expected_status_codes:
                is_valid = False
                validation_errors.append(
                    f"Unexpected status code: {response.status_code} (expected: {expected_status_codes})"
                )

            # Check response fields and values
            if is_valid and expected_fields:
                try:
                    response_data = response.json()

                    # Check required fields exist (supports nested fields with dot notation)
                    for field in expected_fields:
                        if "." in field:
                            # Nested field - traverse the path
                            field_value = get_nested_field(response_data, field)
                            if field_value is None:
                                is_valid = False
                                validation_errors.append(f"Missing expected field: {field}")
                        else:
                            # Top-level field
                            if field not in response_data:
                                is_valid = False
                                validation_errors.append(f"Missing expected field: {field}")

                    # Check expected values (supports nested fields with dot notation)
                    for field, expected_value in expected_values.items():
                        if "." in field:
                            field_value = get_nested_field(response_data, field)
                            if field_value is not None and field_value != expected_value:
                                is_valid = False
                                validation_errors.append(
                                    f"Field '{field}' has unexpected value: {field_value} (expected: {expected_value})"
                                )
                        elif field in response_data and response_data[field] != expected_value:
                            is_valid = False
                            validation_errors.append(
                                f"Field '{field}' has unexpected value: {response_data[field]} (expected: {expected_value})"
                            )

                except Exception as e:
                    is_valid = False
                    validation_errors.append(f"Failed to parse response JSON: {str(e)}")

            if is_valid:
                message = f"Credential is valid for {integration_name}"
                if test_endpoint.get("cost_level"):
                    message += f" (test cost: {test_endpoint['cost_level']})"
            else:
                message = _provider_failure_message(response.status_code)

            return {
                "is_valid": is_valid,
                "message": message,
                "tested_at": datetime.utcnow().isoformat(),
                "test_method": "api_call",
                "status_code": response.status_code,
                "cost_level": test_endpoint.get("cost_level", "unknown"),
                "integration_name": integration_name,
                "auth_type": auth_type
            }

        except httpx.TimeoutException:
            return {
                "is_valid": False,
                "message": "Test request timed out - API may be unavailable",
                "tested_at": datetime.utcnow().isoformat(),
                "test_method": "api_call",
                "integration_name": integration_name,
                "auth_type": auth_type
            }
        except httpx.HTTPError as e:
            return {
                "is_valid": False,
                "message": "Could not reach the provider. Check connectivity and TLS settings.",
                "tested_at": datetime.utcnow().isoformat(),
                "test_method": "api_call",
                "integration_name": integration_name,
                "auth_type": auth_type
            }
        except Exception as e:
            return {
                "is_valid": False,
                "message": "ModuleX could not complete the credential check.",
                "tested_at": datetime.utcnow().isoformat(),
                "test_method": "api_call",
                "integration_name": integration_name,
                "auth_type": auth_type
            }

    async def test_credential(
        self,
        credential_id: uuid.UUID,
        organization_id: str
    ) -> Dict[str, Any]:
        """
        Test if a credential is valid by making a real API call to the tool's test endpoint.

        This method:
        1. Loads the integration schema for the tool
        2. Retrieves the test_endpoint configuration from the auth_schema
        3. Makes an actual API request using the credential
        4. Validates the response based on success_indicators

        Args:
            credential_id: Credential ID
            organization_id: Organization ID

        Returns:
            Test result dictionary with validation details

        Raises:
            CredentialNotFoundError: If not found
            CredentialAccessDeniedError: If access denied
        """
        import httpx
        from app.services.integration_loader import get_integration_loader

        try:
            # Get credential for execution
            cred_data = await self.get_credential_for_execution(
                credential_id, organization_id
            )

            # Check if expired
            credential = await self._validate_organization_access(
                credential_id, organization_id
            )

            # tz-safe expiry check: expires_at is timezone-AWARE (DateTime(
            # timezone=True)); comparing to naive datetime.utcnow() raised
            # "can't compare offset-naive and offset-aware datetimes", which the
            # outer try/except surfaced as "Test failed: ..." and broke OAuth2
            # credential testing (e.g. Gmail) even after a successful consent.
            _exp = credential.expires_at
            if _exp is not None and _exp.tzinfo is None:
                _exp = _exp.replace(tzinfo=timezone.utc)
            if _exp is not None and _exp < datetime.now(timezone.utc):
                return {
                    "credential_id": credential_id,
                    "is_valid": False,
                    "message": "Credential has expired",
                    "tested_at": datetime.now(timezone.utc).isoformat()
                }

            # Load integration schema
            loader = get_integration_loader()
            integration = await loader.get_integration(cred_data["integration_name"])

            # Find the matching auth_schema
            auth_schemas = integration.get("auth_schemas", [])
            matched_schema: dict[str, Any] | None = None
            test_endpoint = None

            for schema in auth_schemas:
                if schema.get("auth_type") == cred_data["auth_type"]:
                    matched_schema = schema
                    test_endpoint = schema.get("test_endpoint")
                    break

            if cred_data["integration_name"] in ("mysql", "postgresql"):
                result = await _check_database_login(
                    cred_data["integration_name"], cred_data["auth_data"], matched_schema, cred_data["auth_type"]
                )
                return {"credential_id": credential_id, **result}

            if not test_endpoint:
                # No test endpoint defined - fall back to basic validation
                return {
                    "credential_id": credential_id,
                    "is_valid": True,
                    "message": f"Credential data retrieved successfully (no test endpoint defined for {cred_data['integration_name']} {cred_data['auth_type']})",
                    "tested_at": datetime.utcnow().isoformat(),
                    "test_method": "basic"
                }

            # Prepare test request
            url = test_endpoint["url"]
            method = test_endpoint.get("method", "GET").upper()
            headers = test_endpoint.get("headers", {}).copy()
            body = test_endpoint.get("body", {})
            params = test_endpoint.get("params", {})

            # Get auth data
            auth_data = cred_data["auth_data"]
            integration_name = cred_data["integration_name"]

            # Bridge raw <-> stripped key forms so UI and tools.py agree (brief #016).
            augmented_auth_data = normalize_auth_data(
                auth_data, integration_name, matched_schema
            )

            # Normalize URL-shaped credential values (brief #019).
            for _k, _v in list(augmented_auth_data.items()):
                if isinstance(_v, str) and any(h in _k.lower() for h in URL_LIKE_HINTS):
                    augmented_auth_data[_k] = normalize_url_envvar(_v)

            # Replace placeholders in URL (double-brace first; supports any auth_data key)
            for placeholder, value in augmented_auth_data.items():
                if value and isinstance(value, str):
                    double_pattern = f"{{{{{placeholder}}}}}"
                    single_pattern = f"{{{placeholder}}}"
                    if double_pattern in url:
                        url = url.replace(double_pattern, value)
                    elif single_pattern in url:
                        url = url.replace(single_pattern, value)

            # Replace placeholders in headers
            for key, header_value in headers.items():
                if isinstance(header_value, str):
                    for placeholder, auth_value in augmented_auth_data.items():
                        if auth_value and isinstance(auth_value, str):
                            double_pattern = f"{{{{{placeholder}}}}}"
                            single_pattern = f"{{{placeholder}}}"
                            if double_pattern in header_value:
                                headers[key] = header_value.replace(double_pattern, auth_value)
                                header_value = headers[key]
                            elif single_pattern in header_value:
                                headers[key] = header_value.replace(single_pattern, auth_value)
                                header_value = headers[key]

            # Replace placeholders in body
            if body:
                import json
                body_str = json.dumps(body)
                for placeholder, auth_value in augmented_auth_data.items():
                    if auth_value and isinstance(auth_value, str):
                        double_pattern = f"{{{{{placeholder}}}}}"
                        single_pattern = f"{{{placeholder}}}"
                        if double_pattern in body_str:
                            body_str = body_str.replace(double_pattern, auth_value)
                        elif single_pattern in body_str:
                            body_str = body_str.replace(single_pattern, auth_value)
                body = json.loads(body_str)

            # Replace placeholders in params (brief #015)
            if params:
                new_params = {}
                for key, value in params.items():
                    if isinstance(value, str):
                        for placeholder, auth_value in augmented_auth_data.items():
                            if auth_value and isinstance(auth_value, str):
                                double_pattern = f"{{{{{placeholder}}}}}"
                                single_pattern = f"{{{placeholder}}}"
                                if double_pattern in value:
                                    value = value.replace(double_pattern, auth_value)
                                elif single_pattern in value:
                                    value = value.replace(single_pattern, auth_value)
                    new_params[key] = value
                params = new_params

            # Synthesise Basic Auth header from test_endpoint.auth (brief #015)
            auth_spec = test_endpoint.get("auth")
            if auth_spec and auth_spec.get("type") == "basic":
                spec = BasicAuthSpec.model_validate(auth_spec)
                user_val = augmented_auth_data.get(spec.username_placeholder, spec.username_placeholder)
                pass_val = augmented_auth_data.get(spec.password_placeholder, spec.password_placeholder)
                b64 = base64.b64encode(f"{user_val}:{pass_val}".encode()).decode()
                headers["Authorization"] = f"Basic {b64}"

            # Make the test API request
            url, transport = credential_check(integration_name, auth_data, url)
            async with httpx.AsyncClient(transport=transport, trust_env=False, timeout=10.0) as client:
                if method == "GET":
                    response = await client.get(url, headers=headers, params=params if params else None)
                elif method == "POST":
                    response = await client.post(url, headers=headers, json=body if body else None, params=params if params else None)
                elif method == "PUT":
                    response = await client.put(url, headers=headers, json=body if body else None, params=params if params else None)
                else:
                    raise ValueError(f"Unsupported HTTP method: {method}")

            # Validate response
            success_indicators = test_endpoint.get("success_indicators", {})
            expected_status_codes = success_indicators.get("status_codes", [200])
            expected_fields = success_indicators.get("response_fields", [])
            expected_values = success_indicators.get("response_values", {})

            is_valid = True
            validation_errors = []

            # Check status code
            if response.status_code not in expected_status_codes:
                is_valid = False
                validation_errors.append(
                    f"Unexpected status code: {response.status_code} (expected: {expected_status_codes})"
                )

            # Check response fields and values
            if is_valid and expected_fields:
                try:
                    response_data = response.json()

                    # Check required fields exist (supports nested fields with dot notation)
                    for field in expected_fields:
                        if "." in field:
                            # Nested field - traverse the path
                            field_value = get_nested_field(response_data, field)
                            if field_value is None:
                                is_valid = False
                                validation_errors.append(f"Missing expected field: {field}")
                        else:
                            # Top-level field
                            if field not in response_data:
                                is_valid = False
                                validation_errors.append(f"Missing expected field: {field}")

                    # Check expected values (supports nested fields with dot notation)
                    for field, expected_value in expected_values.items():
                        if "." in field:
                            field_value = get_nested_field(response_data, field)
                            if field_value is not None and field_value != expected_value:
                                is_valid = False
                                validation_errors.append(
                                    f"Field '{field}' has unexpected value: {field_value} (expected: {expected_value})"
                                )
                        elif field in response_data and response_data[field] != expected_value:
                            is_valid = False
                            validation_errors.append(
                                f"Field '{field}' has unexpected value: {response_data[field]} (expected: {expected_value})"
                            )

                except Exception as e:
                    is_valid = False
                    validation_errors.append(f"Failed to parse response JSON: {str(e)}")

            # Log usage
            await self.log_credential_usage(
                credential_id=credential_id,
                action="test_credential",
                success=is_valid,
                metadata={
                    "status_code": response.status_code,
                }
            )

            if is_valid:
                message = f"Credential validated successfully via {cred_data['integration_name']} API"
                if test_endpoint.get("cost_level"):
                    message += f" (cost: {test_endpoint['cost_level']})"
            else:
                message = _provider_failure_message(response.status_code)

            return {
                "credential_id": credential_id,
                "is_valid": is_valid,
                "message": message,
                "tested_at": datetime.utcnow().isoformat(),
                "test_method": "api_call",
                "status_code": response.status_code,
                "cost_level": test_endpoint.get("cost_level", "unknown")
            }

        except httpx.TimeoutException:
            return {
                "credential_id": credential_id,
                "is_valid": False,
                "message": "Test request timed out - API may be unavailable",
                "tested_at": datetime.utcnow().isoformat(),
                "test_method": "api_call"
            }
        except httpx.HTTPError as e:
            return {
                "credential_id": credential_id,
                "is_valid": False,
                "message": "Could not reach the provider. Check connectivity and TLS settings.",
                "tested_at": datetime.utcnow().isoformat(),
                "test_method": "api_call"
            }
        except Exception as e:
            return {
                "credential_id": credential_id,
                "is_valid": False,
                "message": "ModuleX could not complete the credential check.",
                "tested_at": datetime.utcnow().isoformat()
            }

    async def _test_bedrock_credential(
        self,
        auth_data: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Test AWS Bedrock credentials using boto3 (SigV4 signed request).

        Calls bedrock:ListFoundationModels to validate credentials and access.
        """
        import logging
        logger = logging.getLogger(__name__)

        try:
            import boto3
            from botocore.exceptions import ClientError, NoCredentialsError

            session = boto3.Session(
                aws_access_key_id=auth_data.get("aws_access_key_id"),
                aws_secret_access_key=auth_data.get("aws_secret_access_key"),
                aws_session_token=auth_data.get("aws_session_token"),
                region_name=auth_data.get("region_name", "us-east-1"),
            )
            client = session.client("bedrock")
            response = client.list_foundation_models(byOutputModality="TEXT")

            model_count = len(response.get("modelSummaries", []))
            return {
                "is_valid": True,
                "message": f"AWS Bedrock credentials valid. {model_count} models available.",
                "tested_at": datetime.utcnow().isoformat(),
                "test_method": "boto3_api_call",
                "cost_level": "free",
                "integration_name": "bedrock",
                "auth_type": "custom"
            }
        except (ClientError, NoCredentialsError) as e:
            logger.warning("Bedrock credential check failed")
            return {
                "is_valid": False,
                "message": "AWS Bedrock credential validation failed",
                "tested_at": datetime.utcnow().isoformat(),
                "test_method": "boto3_api_call",
                "cost_level": "free",
                "integration_name": "bedrock",
                "auth_type": "custom"
            }
        except ImportError:
            return {
                "is_valid": False,
                "message": "boto3 package not installed. Cannot test Bedrock credentials.",
                "tested_at": datetime.utcnow().isoformat(),
                "test_method": "none",
                "integration_name": "bedrock",
                "auth_type": "custom"
            }

    async def _test_mcp_server_connection(
        self,
        auth_data: Dict[str, Any],
        integration_name: str,
        auth_type: str
    ) -> Dict[str, Any]:
        """
        Test MCP server connection by attempting tool discovery.

        Args:
            auth_data: Contains server_url and optional headers
            integration_name: Should be "mcp_server"
            auth_type: Auth type (usually "custom")

        Returns:
            Test result dictionary
        """
        from ..services.mcp_discovery_service import (
            MCPDiscoveryService,
            MCPDiscoveryError,
            MCPConnectionError,
            MCPTimeoutError
        )

        server_url = auth_data.get("server_url")
        if not server_url:
            return {
                "is_valid": False,
                "message": "server_url is required for MCP server connection",
                "tested_at": datetime.utcnow().isoformat(),
                "test_method": "mcp_discovery",
                "integration_name": integration_name,
                "auth_type": auth_type
            }

        headers = auth_data.get("headers")
        transport_type = auth_data.get("transport_type", "streamable_http")
        discovery_service = MCPDiscoveryService()

        try:
            # Attempt to discover tools - this validates the connection
            metadata = await discovery_service.discover_tools(
                server_url=server_url,
                headers=headers,
                transport_type=transport_type
            )

            tool_count = metadata.get("tool_count", 0)
            server_name = metadata.get("server_info", {}).get("name", "MCP")

            return {
                "is_valid": True,
                "message": f"Successfully connected to MCP server '{server_name}'. Discovered {tool_count} tools.",
                "tested_at": datetime.utcnow().isoformat(),
                "test_method": "mcp_discovery",
                "integration_name": integration_name,
                "auth_type": auth_type,
                "tool_count": tool_count,
                "server_name": server_name
            }

        except MCPConnectionError as e:
            return {
                "is_valid": False,
                "message": "Connection failed",
                "tested_at": datetime.utcnow().isoformat(),
                "test_method": "mcp_discovery",
                "integration_name": integration_name,
                "auth_type": auth_type
            }

        except MCPTimeoutError as e:
            return {
                "is_valid": False,
                "message": "Connection timed out",
                "tested_at": datetime.utcnow().isoformat(),
                "test_method": "mcp_discovery",
                "integration_name": integration_name,
                "auth_type": auth_type
            }

        except MCPDiscoveryError as e:
            return {
                "is_valid": False,
                "message": "Discovery failed",
                "tested_at": datetime.utcnow().isoformat(),
                "test_method": "mcp_discovery",
                "integration_name": integration_name,
                "auth_type": auth_type
            }

        except Exception as e:
            return {
                "is_valid": False,
                "message": "Test failed",
                "tested_at": datetime.utcnow().isoformat(),
                "test_method": "mcp_discovery",
                "integration_name": integration_name,
                "auth_type": auth_type
            }

    # ==================== MCP Server Credentials ====================

    async def create_mcp_server_credential(
        self,
        organization_id: str,
        server_url: str,
        headers: Optional[Dict[str, str]] = None,
        transport_type: str = "streamable_http",
        display_name: Optional[str] = None,
        created_by: Optional[str] = None,
        make_default: bool = False
    ) -> Dict[str, Any]:
        """
        Create an MCP Server credential with automatic tool discovery.

        This method:
        1. Connects to the MCP server
        2. Discovers available tools
        3. Creates the credential with tools stored in credentials_metadata
        4. Returns the credential with discovered tools

        Args:
            organization_id: Organization ID
            server_url: URL of the MCP server (e.g., https://my-mcp.com/sse)
            headers: HTTP headers including auth (e.g., {"Authorization": "Bearer token"})
            transport_type: MCP transport type ('sse' or 'streamable_http'). Default: 'sse'
            display_name: Display name for this MCP server credential
            created_by: User ID who created this
            make_default: Whether to make this the default credential

        Returns:
            Created credential dictionary with credentials_metadata containing
            discovered tools

        Raises:
            CredentialValidationError: If MCP server connection or discovery fails

        Example:
            credential = await service.create_mcp_server_credential(
                organization_id="org_123",
                server_url="https://my-mcp-server.com/sse",
                headers={"Authorization": "Bearer my-token"},
                display_name="My GitHub MCP Server"
            )
        """
        from ..services.mcp_discovery_service import (
            MCPDiscoveryService,
            MCPDiscoveryError
        )

        discovery_service = MCPDiscoveryService()

        # Step 1: Discover tools from MCP server
        try:
            credentials_metadata = await discovery_service.discover_tools(
                server_url=server_url,
                headers=headers,
                server_name=display_name,
                transport_type=transport_type
            )
        except MCPDiscoveryError as e:
            raise CredentialValidationError(
                "Failed to connect to MCP server."
            )

        # Step 2: Prepare auth_data
        auth_data = {
            "server_url": server_url,
            "transport_type": transport_type
        }

        if headers:
            auth_data["headers"] = headers

        # Step 3: Generate default display_name if not provided
        if not display_name:
            server_name = credentials_metadata.get("server_info", {}).get("name", "")
            tool_count = credentials_metadata.get("tool_count", 0)
            display_name = f"MCP Server - {server_name} ({tool_count} tools)"

        # Step 4: Generate credential ID
        credential_id = self.generate_credential_id()

        # Step 5: Encrypt auth data
        encrypted_auth_data = encrypt_credential_data(
            organization_id=organization_id,
            credential_id=credential_id,
            data=auth_data
        )

        # Step 6: Create credential with credentials_metadata
        credential = OrganizationToolCredential(
            credential_id=credential_id,
            organization_id=uuid.UUID(organization_id),
            integration_name="mcp_server",
            integration_type="tool",
            display_name=display_name,
            encrypted_auth_data=encrypted_auth_data,
            encrypted_oauth_config=None,
            auth_type="custom",
            created_by=uuid.UUID(created_by) if created_by else None,
            credentials_metadata=credentials_metadata
        )

        self.db.add(credential)

        # Step 7: Log audit event
        if created_by:
            from ..services.audit_service import AuditService
            from ..models.user import User

            user_result = await self.db.execute(
                select(User.email).where(User.id == uuid.UUID(created_by))
            )
            user_email = user_result.scalar_one_or_none() or "Unknown"

            audit = AuditService(self.db)
            await audit.log_credential_created(
                organization_id=uuid.UUID(organization_id),
                actor_id=uuid.UUID(created_by),
                actor_email=user_email,
                credential_id=credential_id,
                integration_name="mcp_server",
                display_name=display_name,
                auth_type="custom"
            )

        await self.db.commit()
        await self.db.refresh(credential)

        # Invalidate org credentials cache
        from ..core.redis_client import redis_client
        await redis_client.delete_org_credentials_cache(organization_id)

        # Step 8: Handle default credential logic
        await self._handle_default_credential(
            organization_id=organization_id,
            integration_name="mcp_server",
            make_default=make_default,
            new_credential_id=credential_id
        )

        # Return credential with metadata
        result = await self.get_credential_by_id(credential_id, organization_id)
        result["credentials_metadata"] = credentials_metadata

        return result

    async def refresh_mcp_discovery(
        self,
        credential_id: uuid.UUID,
        organization_id: str,
        refreshed_by: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Refresh tool discovery for an existing MCP Server credential.

        This method:
        1. Retrieves the existing credential
        2. Reconnects to the MCP server
        3. Discovers current tools
        4. Updates credentials_metadata with new tools
        5. Returns changes summary

        Args:
            credential_id: Credential ID to refresh
            organization_id: Organization ID
            refreshed_by: User ID who initiated the refresh

        Returns:
            Dictionary with refresh results:
            {
                "credential_id": "...",
                "refreshed_at": "...",
                "changes": {
                    "added": ["new_tool"],
                    "removed": ["old_tool"],
                    "total_before": 5,
                    "total_after": 6
                },
                "total_tools": 6
            }

        Raises:
            CredentialNotFoundError: If credential not found
            CredentialValidationError: If not an MCP Server credential
            MCPDiscoveryError: If refresh fails
        """
        from ..services.mcp_discovery_service import (
            MCPDiscoveryService,
            MCPDiscoveryError
        )

        # Get credential
        credential = await self._validate_organization_access(
            credential_id, organization_id
        )

        # Validate it's an MCP Server credential
        if credential.integration_name != "mcp_server":
            raise CredentialValidationError(
                f"Credential is not an MCP Server credential. "
                f"Integration: {credential.integration_name}"
            )

        # Decrypt auth data
        auth_data = decrypt_credential_data(
            organization_id=organization_id,
            credential_id=credential_id,
            encrypted_data=credential.encrypted_auth_data
        )

        # Get existing metadata
        existing_metadata = credential.credentials_metadata or {}

        # Get headers and transport_type from auth_data
        discovery_service = MCPDiscoveryService()
        headers = auth_data.get("headers")
        transport_type = auth_data.get("transport_type", "streamable_http")

        # Refresh discovery
        try:
            new_metadata = await discovery_service.refresh_discovery(
                server_url=auth_data["server_url"],
                headers=headers,
                existing_metadata=existing_metadata,
                transport_type=transport_type
            )
        except MCPDiscoveryError as e:
            raise CredentialValidationError(
                "Failed to refresh MCP discovery."
            )

        # Update credential with new metadata
        await self.db.execute(
            update(OrganizationToolCredential)
            .where(OrganizationToolCredential.credential_id == credential_id)
            .values(
                credentials_metadata=new_metadata,
                updated_at=datetime.utcnow()
            )
        )

        # Log audit event
        if refreshed_by:
            from ..services.audit_service import AuditService

            audit = AuditService(self.db)
            await audit._log(
                organization_id=uuid.UUID(organization_id),
                category='CREDENTIALS',
                operation='MCP_DISCOVERY_REFRESHED',
                message=f"Refreshed MCP discovery for {credential.display_name}",
                actor_id=uuid.UUID(refreshed_by),
                target_id=credential_id,
                metadata={
                    "changes": new_metadata.get("last_refresh_changes", {}),
                    "tool_count": new_metadata.get("tool_count", 0)
                }
            )

        await self.db.commit()

        # Return refresh result
        changes = new_metadata.get("last_refresh_changes", {})
        return {
            "credential_id": credential_id,
            "refreshed_at": new_metadata.get("last_refreshed_at"),
            "changes": changes,
            "total_tools": new_metadata.get("tool_count", len(new_metadata.get("tools", []))),
            "success": True
        }

    async def get_mcp_tools(
        self,
        credential_id: uuid.UUID,
        organization_id: str
    ) -> List[Dict[str, Any]]:
        """
        Get discovered tools for an MCP Server credential.

        Args:
            credential_id: Credential ID
            organization_id: Organization ID

        Returns:
            List of tool definitions from credentials_metadata
        """
        credential = await self._validate_organization_access(
            credential_id, organization_id
        )

        if credential.integration_name != "mcp_server":
            raise CredentialValidationError(
                "Credential is not an MCP Server credential"
            )

        metadata = credential.credentials_metadata or {}
        return metadata.get("tools", [])
