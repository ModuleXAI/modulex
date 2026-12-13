"""
Credential Resolution Service

Handles credential resolution logic for both tools and LLM providers.
Determines which credential to use based on:
1. Explicit credential_id provided
2. Default credential selection
3. Integration type (tool vs llm_provider)

Author: ModuleX Team
Date: 2025-01-24
"""

from app.services.http_egress import GuardedTransport
import uuid
import logging
from typing import Dict, Any, Optional, Tuple

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_

from app.models.credential import OrganizationIntegrationCredential
from app.core.encryption import decrypt_credential_data

logger = logging.getLogger(__name__)

class CredentialResolutionError(Exception):
    """Base exception for credential resolution errors"""


class NoCredentialFoundError(CredentialResolutionError):
    """Raised when no suitable credential is found"""


class CredentialResolutionService:
    """
    Service for resolving which credential to use for integration execution.

    This is the central service that implements the credential resolution logic:

    1. If credential_id is provided → use that specific credential
    2. If no credential_id → find default credential for the integration
    3. Validate credential exists and belongs to organization
    5. For user credentials → no usage limits, just track usage
    6. Return decrypted credential data ready for execution
    """

    def __init__(self, db: AsyncSession):
        """
        Initialize credential resolution service.

        Args:
            db: Database session
        """
        self.db = db

    async def resolve_credential(
        self,
        organization_id: str,
        integration_name: str,
        integration_type: str,
        credential_id: Optional[str] = None
    ) -> Tuple[OrganizationIntegrationCredential, Dict[str, Any]]:
        """
        Resolve which credential to use for an integration.

        Resolution logic:
        1. If credential_id provided → fetch that specific credential
        2. If no credential_id → fetch default credential for integration
        3. Validate credential exists and belongs to organization
        4. Return credential model and metadata

        Args:
            organization_id: Organization ID
            integration_name: Integration name (e.g., 'github', 'openai')
            integration_type: 'tool' or 'llm_provider'
            credential_id: Optional specific credential ID to use

        Returns:
            Tuple of (credential_model, metadata_dict)
            metadata includes the selected provider and default status.

        Raises:
            NoCredentialFoundError: If no suitable credential found
        """
        import logging
        logger = logging.getLogger(__name__)
        logger.info(
            f"[CREDENTIAL RESOLUTION] resolve_credential called with: "
            f"org={organization_id}, integration={integration_name}, "
            f"type={integration_type}, credential_id={credential_id}"
        )

        if credential_id:
            # Explicit credential ID provided
            logger.info(f"[CREDENTIAL RESOLUTION] Using explicit credential_id: {credential_id}")
            credential = await self._get_credential_by_id(
                credential_id,
                organization_id,
                integration_name
            )
        else:
            # No credential ID → use default for this integration
            logger.info(f"[CREDENTIAL RESOLUTION] No credential_id provided, fetching default")
            credential = await self._get_default_credential(
                organization_id,
                integration_name,
                integration_type
            )

        if not credential:
            raise NoCredentialFoundError(
                f"No credential found for integration '{integration_name}' "
                f"in organization '{organization_id}'"
            )

        # Build metadata
        metadata = {
            "credential_id": str(credential.credential_id),
            "integration_name": credential.integration_name,
            "integration_type": credential.integration_type,
            "auth_type": credential.auth_type,
            "is_default": credential.is_default,
            "is_user_credential": credential.is_user_credential,
        }

        return credential, metadata

    async def _get_credential_by_id(
        self,
        credential_id: str,
        organization_id: str,
        integration_name: str
    ) -> Optional[OrganizationIntegrationCredential]:
        """
        Get a specific credential by ID.

        Validates:
        - Credential exists
        - Belongs to the organization
        - Matches the integration name

        Args:
            credential_id: Credential ID
            organization_id: Organization ID
            integration_name: Integration name

        Returns:
            Credential or None if not found
        """
        import logging
        logger = logging.getLogger(__name__)
        logger.info(
            f"[CREDENTIAL RESOLUTION] _get_credential_by_id querying: "
            f"credential_id={credential_id}, org={organization_id}, integration={integration_name}"
        )

        result = await self.db.execute(
            select(OrganizationIntegrationCredential)
            .where(
                and_(
                    OrganizationIntegrationCredential.credential_id == uuid.UUID(credential_id),
                    OrganizationIntegrationCredential.organization_id == uuid.UUID(organization_id),
                    OrganizationIntegrationCredential.integration_name == integration_name
                )
            )
        )
        credential = result.scalar_one_or_none()

        if credential:
            logger.info(
                f"[CREDENTIAL RESOLUTION] Found credential: {credential.credential_id} "
                f"(auth_type: {credential.auth_type})"
            )
        else:
            logger.warning(
                f"[CREDENTIAL RESOLUTION] Credential NOT FOUND for credential_id={credential_id}"
            )

        return credential

    async def _get_default_credential(
        self,
        organization_id: str,
        integration_name: str,
        integration_type: str
    ) -> Optional[OrganizationIntegrationCredential]:
        """
        Get the default credential for an integration.

        Selection priority:
        1. Credential with is_default=True
        2. If no default, select any valid credential (is_valid=True)
        4. If multiple, choose most recently created

        Args:
            organization_id: Organization ID
            integration_name: Integration name
            integration_type: 'tool' or 'llm_provider'

        Returns:
            Default credential or None if no credentials exist
        """
        # First try: Get default credential.
        # Defensive .limit(1)/.first() instead of scalar_one_or_none(): the partial unique
        # index uq_org_integration_creds_one_default normally guarantees ≤1 default per group,
        # but if a stray duplicate ever exists (e.g. the index step was skipped on a dirty DB)
        # scalar_one_or_none() would raise MultipleResultsFound → a hard 500 on every resolve.
        # Deterministic tie-break (newest valid) keeps selection stable in that edge case.
        result = await self.db.execute(
            select(OrganizationIntegrationCredential)
            .where(
                and_(
                    OrganizationIntegrationCredential.organization_id == uuid.UUID(organization_id),
                    OrganizationIntegrationCredential.integration_name == integration_name,
                    OrganizationIntegrationCredential.integration_type == integration_type,
                    OrganizationIntegrationCredential.is_default == True
                )
            )
            .order_by(
                OrganizationIntegrationCredential.is_valid.desc(),
                OrganizationIntegrationCredential.created_at.desc()
            )
            .limit(1)
        )
        default_credential = result.scalars().first()

        if default_credential:
            return default_credential

        # Second try: Get any valid credential (prioritize user credentials)
        result = await self.db.execute(
            select(OrganizationIntegrationCredential)
            .where(
                and_(
                    OrganizationIntegrationCredential.organization_id == uuid.UUID(organization_id),
                    OrganizationIntegrationCredential.integration_name == integration_name,
                    OrganizationIntegrationCredential.integration_type == integration_type,
                    OrganizationIntegrationCredential.is_valid == True
                )
            )
            .order_by(
                OrganizationIntegrationCredential.created_at.desc()
            ).limit(1)
        )
        return result.scalars().first()

    async def prepare_credential_for_execution(
        self,
        credential: OrganizationIntegrationCredential,
        user_id: str,
        organization_id: str,
        service_name: str
    ) -> Dict[str, Any]:
        """
        Prepare credential for execution.

        Decrypt only the selected workspace credential, then refresh OAuth if needed.
        """
        execution_data = {
            "credential_id": str(credential.credential_id),
            "auth_type": credential.auth_type,
            "integration_name": credential.integration_name,
            "integration_type": credential.integration_type,
            "service_name": service_name,
        }

        auth_data = decrypt_credential_data(
            organization_id=organization_id,
            credential_id=credential.credential_id,
            encrypted_data=credential.encrypted_auth_data
        )

        # Check if OAuth2 token needs refresh
        if credential.auth_type == "oauth2":
            auth_data = await self._refresh_oauth_token_if_needed(
                credential=credential,
                auth_data=auth_data,
                organization_id=organization_id
            )

        execution_data["auth_data"] = auth_data

        # User credentials require post-execution logging for tools
        execution_data["requires_post_execution_logging"] = (
            credential.integration_type == "tool"
        )

        # Metadata for post-execution logging
        execution_data["metadata"] = {
            "is_user_credential": True,
            "user_id": user_id,
            "organization_id": organization_id
        }

        return execution_data

    async def _mark_credential_invalid(
        self,
        credential: OrganizationIntegrationCredential
    ) -> None:
        """Persist is_valid=False for a credential whose token can no longer be refreshed.

        This implements the column contract the model documents ("False if token refresh
        fails"), which was previously never honoured — so a credential with a revoked refresh
        token stayed is_valid=True forever and kept being selected. Once demoted, it drops out
        of the org default-credential display map (which filters is_valid==True), signalling the
        user to re-authenticate or pick another credential.

        Called ONLY on PERMANENT failures (revoked/rejected refresh, unrecoverable config,
        HTTP 4xx) — never on transient network/5xx errors, so a momentary provider outage can't
        quarantine a working credential. Best-effort and isolated: a failure to record the
        demotion must not mask the refresh error the caller is about to raise. Deliberately does
        NOT auto-substitute a sibling credential — an explicitly-chosen credential may serve a
        distinct purpose, so resolution must fail loudly rather than silently use a different one.
        """
        try:
            credential.is_valid = False
            await self.db.commit()
        except Exception:
            await self.db.rollback()

    async def _refresh_oauth_token_if_needed(
        self,
        credential: OrganizationIntegrationCredential,
        auth_data: Dict[str, Any],
        organization_id: str
    ) -> Dict[str, Any]:
        """
        Check if OAuth2 token needs refresh and refresh if necessary.

        Args:
            credential: Credential model
            auth_data: Decrypted auth data
            organization_id: Organization ID

        Returns:
            Updated auth_data (refreshed if needed, original otherwise)

        Raises:
            CredentialResolutionError: If token refresh fails
        """
        from datetime import datetime, timedelta, timezone
        import httpx

        # Check if token has expires_at field
        expires_at_str = auth_data.get("expires_at")
        if not expires_at_str:
            # No expiry info, return as is
            return auth_data

        # Parse expiry datetime
        try:
            if isinstance(expires_at_str, str):
                expires_at = datetime.fromisoformat(expires_at_str.replace('Z', '+00:00'))
            else:
                expires_at = expires_at_str
        except (ValueError, AttributeError):
            # Invalid format, return as is
            return auth_data

        # Check if token expires in next 5 minutes. tz-safe: expires_at is
        # parsed tz-aware above (the 'Z'→'+00:00' normalization); compare against
        # an aware now and coerce any naive value to UTC, else
        # "can't compare offset-naive and offset-aware datetimes" is raised.
        now = datetime.now(timezone.utc)
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at > now + timedelta(minutes=5):
            # Token still valid, no refresh needed
            return auth_data

        # Token expired or expiring soon - refresh it
        refresh_token = auth_data.get("refresh_token")
        if not refresh_token:
            # Permanent: an expired token with no refresh_token can never recover.
            await self._mark_credential_invalid(credential)
            raise CredentialResolutionError(
                f"OAuth2 token expired but no refresh_token available for credential {credential.credential_id}"
            )

        # Decrypt OAuth config to get token URL and client credentials
        if not credential.encrypted_oauth_config:
            # Permanent: without oauth_config the token can never be refreshed.
            await self._mark_credential_invalid(credential)
            raise CredentialResolutionError(
                f"OAuth2 credential missing oauth_config for token refresh: {credential.credential_id}"
            )

        oauth_config = decrypt_credential_data(
            organization_id=organization_id,
            credential_id=credential.credential_id,
            encrypted_data=credential.encrypted_oauth_config
        )

        token_url = oauth_config.get("token_url")
        client_id = oauth_config.get("client_id")
        client_secret = oauth_config.get("client_secret")

        if not all([token_url, client_id, client_secret]):
            # Permanent: incomplete oauth_config (no token_url/client creds) cannot refresh.
            await self._mark_credential_invalid(credential)
            raise CredentialResolutionError(
                f"OAuth2 config incomplete for token refresh: {credential.credential_id}"
            )

        # Request new access token
        try:
            async with httpx.AsyncClient(transport=GuardedTransport(), trust_env=False) as client:
                response = await client.post(
                    token_url,
                    data={
                        "grant_type": "refresh_token",
                        "refresh_token": refresh_token,
                        "client_id": client_id,
                        "client_secret": client_secret
                    },
                    timeout=30.0
                )

                # Parse body first to surface provider error details. Slack-style
                # providers return HTTP 200 even on failure (`{"ok": false, "error": "..."}`),
                # so a status check alone is insufficient.
                try:
                    token_data = response.json()
                except ValueError:
                    token_data = None
                if response.status_code != 200:
                    # 4xx = provider rejected the refresh (e.g. invalid_grant / revoked) →
                    # the token is permanently dead. 5xx/timeouts are transient: don't demote,
                    # so a provider outage can't quarantine an otherwise-good credential.
                    if 400 <= response.status_code < 500:
                        await self._mark_credential_invalid(credential)
                    raise CredentialResolutionError(
                        f"Failed to refresh OAuth2 token, HTTP {response.status_code}"
                    )

                if isinstance(token_data, dict) and token_data.get("ok") is False:
                    # Permanent: provider explicitly rejected the refresh (Slack-style {ok:false}).
                    await self._mark_credential_invalid(credential)
                    raise CredentialResolutionError("Provider rejected token refresh")

                if not isinstance(token_data, dict):
                    raise CredentialResolutionError(
                        "Invalid refresh response"
                    )

                new_access_token = token_data.get("access_token")

                if not new_access_token:
                    # Permanent: a 200 with no access_token means the provider declined to
                    # re-issue one (typically a silently-rejected/expired grant).
                    await self._mark_credential_invalid(credential)
                    raise CredentialResolutionError(
                        "No access_token in refresh response"
                    )

        except CredentialResolutionError:
            # Already enriched above — re-raise without re-wrapping.
            raise
        except httpx.HTTPError as e:
            raise CredentialResolutionError(
                "HTTP error during token refresh."
            )
        except Exception as e:
            raise CredentialResolutionError(
                "Unexpected error during token refresh."
            )

        # Update auth_data with new token
        updated_auth_data = auth_data.copy()
        updated_auth_data["access_token"] = new_access_token

        # Update expiry if provided. Use aware UTC so the stored isoformat string
        # carries an explicit offset (+00:00) and round-trips unambiguously.
        if "expires_in" in token_data:
            new_expires_at = datetime.now(timezone.utc) + timedelta(seconds=token_data["expires_in"])
            updated_auth_data["expires_at"] = new_expires_at.isoformat()

        # Update refresh_token if a new one was provided
        if "refresh_token" in token_data:
            updated_auth_data["refresh_token"] = token_data["refresh_token"]

        # Save updated token to database
        from app.core.encryption import encrypt_credential_data

        try:
            encrypted_data = encrypt_credential_data(
                organization_id=organization_id,
                credential_id=credential.credential_id,
                data=updated_auth_data
            )

            credential.encrypted_auth_data = encrypted_data
            credential.last_used_at = datetime.utcnow()
            # Re-validate: a successful refresh proves the credential is healthy again,
            # clearing any prior is_valid=False set by a transient demotion.
            credential.is_valid = True

            await self.db.commit()

            # Invalidate Redis cache for this credential
            from app.core.redis_client import redis_client
            cache_key = f"credential:{credential.credential_id}"
            try:
                await redis_client.delete(cache_key)
            except Exception:
                # Cache invalidation failure is not critical
                pass

        except Exception as e:
            await self.db.rollback()
            raise CredentialResolutionError(
                "Failed to save refreshed token."
            )

        return updated_auth_data

    async def resolve_and_prepare(
        self,
        organization_id: str,
        integration_name: str,
        integration_type: str,
        user_id: str,
        service_name: str,
        credential_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Convenience method: Resolve credential and prepare for execution in one call.

        This is the main entry point for most use cases.

        Args:
            organization_id: Organization ID
            integration_name: Integration name
            integration_type: 'tool' or 'llm_provider'
            user_id: User performing action
            service_name: Service/action/model being used
            credential_id: Optional specific credential ID

        Returns:
            Execution data ready to use

        Raises:
            NoCredentialFoundError: If no credential found
        """
        # Step 1: Resolve credential
        credential, metadata = await self.resolve_credential(
            organization_id=organization_id,
            integration_name=integration_name,
            integration_type=integration_type,
            credential_id=credential_id
        )

        execution_data = await self.prepare_credential_for_execution(
            credential=credential,
            user_id=user_id,
            organization_id=organization_id,
            service_name=service_name
        )

        return execution_data


# ==================== Helper Functions ====================

async def get_credential_for_integration(
    db: AsyncSession,
    organization_id: str,
    integration_name: str,
    integration_type: str,
    user_id: str,
    service_name: str,
    credential_id: Optional[str] = None
) -> Dict[str, Any]:
    """
    Convenience function for getting credential ready for execution.

    This is a shorthand for the common pattern:
    # These two catalog entries target public APIs. No credential or key pool exists.
    if integration_type == "tool" and integration_name in {"hackernews", "instacart"}:
        return {
            "auth_type": "public", "auth_data": {}, "credential_id": None,
            "integration_type": integration_type, "integration_name": integration_name,
            "service_name": service_name, "requires_post_execution_logging": False,
        }
    service = CredentialResolutionService(db)
    return await service.resolve_and_prepare(...)

    Args:
        db: Database session
        organization_id: Organization ID
        integration_name: Integration name (e.g., 'github', 'openai')
        integration_type: 'tool' or 'llm_provider'
        user_id: User ID
        service_name: Service/action/model name
        credential_id: Optional specific credential ID

    Returns:
        Execution data with decrypted credentials

    Example:
        >>> # For a tool
        >>> cred_data = await get_credential_for_integration(
        ...     db=db,
        ...     organization_id="org_123",
        ...     integration_name="github",
        ...     integration_type="tool",
        ...     user_id="user_456",
        ...     service_name="create_issue"
        ... )
        >>>
        >>> # For an LLM provider
        >>> cred_data = await get_credential_for_integration(
        ...     db=db,
        ...     organization_id="org_123",
        ...     integration_name="openai",
        ...     integration_type="llm_provider",
        ...     user_id="user_456",
        ...     service_name="gpt-4"
        ... )
    """
    # These two catalog entries target public APIs. No credential or key pool exists.
    if integration_type == "tool" and integration_name in {"hackernews", "instacart"}:
        return {
            "auth_type": "public", "auth_data": {}, "credential_id": None,
            "integration_type": integration_type, "integration_name": integration_name,
            "service_name": service_name, "requires_post_execution_logging": False,
        }
    service = CredentialResolutionService(db)
    return await service.resolve_and_prepare(
        organization_id=organization_id,
        integration_name=integration_name,
        integration_type=integration_type,
        user_id=user_id,
        service_name=service_name,
        credential_id=credential_id
    )
