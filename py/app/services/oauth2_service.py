"""
OAuth2 Service

Handles OAuth2 authorization flows, token exchange, and refresh.
Works with CredentialService to create and manage OAuth2 credentials.

Supports:
- Authorization Code flow
- PKCE (Proof Key for Code Exchange)
- Token refresh
- State validation

Example:
    service = OAuth2Service()

    # Generate authorization URL
    auth_url, state = await service.generate_authorization_url(
        client_id="...",
        redirect_uri="https://app.modulex.example/oauth/callback",
        scope="repo user",
        auth_url="https://github.com/login/oauth/authorize"
    )

    # Exchange code for tokens
    tokens = await service.exchange_code_for_token(
        code="code_from_callback",
        client_id="...",
        client_secret="...",
        redirect_uri="https://app.modulex.example/oauth/callback",
        token_url="https://github.com/login/oauth/access_token"
    )

    # Refresh access token
    new_tokens = await service.refresh_access_token(
        refresh_token="...",
        client_id="...",
        client_secret="...",
        token_url="https://github.com/login/oauth/access_token"
    )
"""

from app.services.http_egress import GuardedTransport
import secrets
import hashlib
import base64
from typing import Dict, Optional, Any, Tuple
from urllib.parse import urlencode
import httpx


class OAuth2ServiceError(Exception):
    """Base exception for OAuth2 service errors"""


class OAuth2TokenExchangeError(OAuth2ServiceError):
    """Raised when token exchange fails"""


class OAuth2RefreshError(OAuth2ServiceError):
    """Raised when token refresh fails"""


class OAuth2Service:
    """
    Service for OAuth2 operations.

    Handles authorization URLs, token exchange, and refresh.
    Does NOT handle credential storage - that's CredentialService's job.
    """

    def __init__(self):
        """Initialize OAuth2 service."""

    # ==================== PKCE Support ====================

    @staticmethod
    def generate_pkce_pair() -> Tuple[str, str]:
        """
        Generate PKCE code_verifier and code_challenge.

        Returns:
            Tuple of (code_verifier, code_challenge)

        Example:
            verifier, challenge = OAuth2Service.generate_pkce_pair()
        """
        # Generate code_verifier (random string 43-128 characters)
        code_verifier = base64.urlsafe_b64encode(
            secrets.token_bytes(32)
        ).decode('utf-8').rstrip('=')

        # Generate code_challenge (SHA256 hash of verifier)
        code_challenge = base64.urlsafe_b64encode(
            hashlib.sha256(code_verifier.encode('utf-8')).digest()
        ).decode('utf-8').rstrip('=')

        return code_verifier, code_challenge

    # ==================== Authorization URL ====================

    async def generate_authorization_url(
        self,
        client_id: str,
        redirect_uri: str,
        auth_url: str,
        scope: Optional[str] = None,
        state: Optional[str] = None,
        use_pkce: bool = False,
        additional_params: Optional[Dict[str, str]] = None
    ) -> Tuple[str, str, Optional[str]]:
        """
        Generate OAuth2 authorization URL.

        Args:
            client_id: OAuth2 client ID
            redirect_uri: Callback URL
            auth_url: Authorization endpoint URL
            scope: Space-separated scopes
            state: Optional state parameter (generated if not provided)
            use_pkce: Whether to use PKCE
            additional_params: Additional query parameters

        Returns:
            Tuple of (authorization_url, state, code_verifier)
            code_verifier is None if not using PKCE

        Example:
            url, state, verifier = await service.generate_authorization_url(
                client_id="Iv1.xxx",
                redirect_uri="https://app.modulex.example/oauth/callback",
                auth_url="https://github.com/login/oauth/authorize",
                scope="repo user",
                use_pkce=True
            )
        """
        # Generate state if not provided
        if not state:
            state = secrets.token_urlsafe(32)

        # Build query parameters
        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "state": state
        }

        if scope:
            params["scope"] = scope

        # Add PKCE if requested
        code_verifier = None
        if use_pkce:
            code_verifier, code_challenge = self.generate_pkce_pair()
            params["code_challenge"] = code_challenge
            params["code_challenge_method"] = "S256"

        # Add additional params
        if additional_params:
            params.update(additional_params)

        # Build URL
        authorization_url = f"{auth_url}?{urlencode(params)}"

        return authorization_url, state, code_verifier

    # ==================== Token Exchange ====================

    async def exchange_code_for_token(
        self,
        code: str,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        token_url: str,
        code_verifier: Optional[str] = None,
        additional_params: Optional[Dict[str, str]] = None,
        token_auth_method: str = "body",
    ) -> Dict[str, Any]:
        """
        Exchange authorization code for access token.

        Args:
            code: Authorization code from callback
            client_id: OAuth2 client ID
            client_secret: OAuth2 client secret
            redirect_uri: Callback URL (must match authorization request)
            token_url: Token endpoint URL
            code_verifier: PKCE code verifier (if PKCE was used)
            additional_params: Additional parameters
            token_auth_method: How to send client credentials to the token
                endpoint — "body" (RFC 6749 client_secret_post, default) or
                "basic" (client_secret_basic, required by Notion).

        Returns:
            Token response dictionary containing:
                - access_token: Access token
                - refresh_token: Refresh token (if provided)
                - token_type: Token type (usually "bearer")
                - expires_in: Expiration time in seconds
                - scope: Granted scopes

        Raises:
            OAuth2TokenExchangeError: If exchange fails

        Example:
            tokens = await service.exchange_code_for_token(
                code="code_from_callback",
                client_id="Iv1.xxx",
                client_secret="secret",
                redirect_uri="https://app.modulex.example/oauth/callback",
                token_url="https://github.com/login/oauth/access_token"
            )
        """
        # Build base request data (grant_type + code + redirect_uri are
        # always present; client credentials placement depends on
        # token_auth_method, decided below).
        data = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
        }

        # Add PKCE verifier if provided
        if code_verifier:
            data["code_verifier"] = code_verifier

        # Add additional params
        if additional_params:
            data.update(additional_params)

        # Notion (and any provider declaring token_auth_method="basic")
        # rejects credentials sent in the form body — they must arrive in
        # the HTTP Basic Authorization header, and the body must NOT
        # duplicate them (RFC 6749 §2.3.1).
        if token_auth_method == "body":
            data["client_id"] = client_id
            data["client_secret"] = client_secret
            request_auth = None
        elif token_auth_method == "basic":
            request_auth = (client_id, client_secret)
        else:
            raise OAuth2TokenExchangeError(
                f"Unknown token_auth_method: {token_auth_method!r} "
                f"(expected 'body' or 'basic')"
            )

        # Make request
        try:
            async with httpx.AsyncClient(transport=GuardedTransport(), trust_env=False) as client:
                response = await client.post(
                    token_url,
                    data=data,
                    headers={"Accept": "application/json"},
                    auth=request_auth,
                )

                # Providers can echo authorization codes and tokens even on failure.
                if response.status_code != 200:
                    raise OAuth2TokenExchangeError(
                        f"Provider returned HTTP {response.status_code}."
                    )
                try:
                    body = response.json()
                except ValueError:
                    body = None
                if isinstance(body, dict) and body.get("ok") is False:
                    raise OAuth2TokenExchangeError("Provider rejected token exchange.")
                if not isinstance(body, dict) or not body.get("access_token"):
                    raise OAuth2TokenExchangeError("Token response missing access_token.")

                return body

        except OAuth2TokenExchangeError:
            raise
        except httpx.HTTPError:
            raise OAuth2TokenExchangeError("HTTP error during token exchange.") from None
        except Exception:
            raise OAuth2TokenExchangeError("Token exchange failed.") from None

    # ==================== Token Refresh ====================

    async def refresh_access_token(
        self,
        refresh_token: str,
        client_id: str,
        client_secret: str,
        token_url: str,
        scope: Optional[str] = None,
        additional_params: Optional[Dict[str, str]] = None,
        token_auth_method: str = "body",
    ) -> Dict[str, Any]:
        """
        Refresh an access token using refresh token.

        Args:
            refresh_token: Refresh token
            client_id: OAuth2 client ID
            client_secret: OAuth2 client secret
            token_url: Token endpoint URL
            scope: Optional scope (some providers require this)
            additional_params: Additional parameters
            token_auth_method: How to send client credentials — "body"
                (default) or "basic". Must match the value used at
                exchange time; otherwise the provider will return
                invalid_client.

        Returns:
            New token response dictionary

        Raises:
            OAuth2RefreshError: If refresh fails

        Example:
            new_tokens = await service.refresh_access_token(
                refresh_token="ghr_xxx",
                client_id="Iv1.xxx",
                client_secret="secret",
                token_url="https://github.com/login/oauth/access_token"
            )
        """
        # Build base request data; client credentials placement is decided
        # by the branching block below.
        data = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        }

        if scope:
            data["scope"] = scope

        # Add additional params
        if additional_params:
            data.update(additional_params)

        # Must mirror exchange_code_for_token: refreshing under a
        # different auth scheme than the original exchange used will be
        # rejected by the provider even if credentials are valid.
        if token_auth_method == "body":
            data["client_id"] = client_id
            data["client_secret"] = client_secret
            request_auth = None
        elif token_auth_method == "basic":
            request_auth = (client_id, client_secret)
        else:
            raise OAuth2RefreshError(
                f"Unknown token_auth_method: {token_auth_method!r} "
                f"(expected 'body' or 'basic')"
            )

        # Make request
        try:
            async with httpx.AsyncClient(transport=GuardedTransport(), trust_env=False) as client:
                response = await client.post(
                    token_url,
                    data=data,
                    headers={"Accept": "application/json"},
                    auth=request_auth,
                )

                if response.status_code != 200:
                    raise OAuth2RefreshError(
                        f"Provider returned HTTP {response.status_code}."
                    )

                tokens = response.json()

                # Validate response
                if "access_token" not in tokens:
                    raise OAuth2RefreshError(
                        "Token response missing access_token"
                    )

                return tokens

        except OAuth2RefreshError:
            raise
        except httpx.HTTPError:
            raise OAuth2RefreshError("HTTP error during token refresh.") from None
        except Exception:
            raise OAuth2RefreshError("Token refresh failed.") from None

    # ==================== Token Validation ====================

    async def validate_token(
        self,
        access_token: str,
        validation_url: Optional[str] = None,
        headers: Optional[Dict[str, str]] = None
    ) -> Dict[str, Any]:
        """
        Validate an access token (if provider supports it).

        Args:
            access_token: Access token to validate
            validation_url: Token validation endpoint
            headers: Additional headers

        Returns:
            Validation response

        Raises:
            OAuth2ServiceError: If validation fails

        Note:
            Not all OAuth2 providers support token validation endpoints.
            This is mainly for providers like Google, Microsoft, etc.
        """
        if not validation_url:
            raise OAuth2ServiceError(
                "validation_url is required for token validation"
            )

        request_headers = {"Authorization": f"Bearer {access_token}"}
        if headers:
            request_headers.update(headers)

        try:
            async with httpx.AsyncClient(transport=GuardedTransport(), trust_env=False) as client:
                response = await client.get(
                    validation_url,
                    headers=request_headers
                )

                if response.status_code != 200:
                    raise OAuth2ServiceError(
                        f"Token validation failed: {response.status_code}"
                    )

                return response.json()

        except httpx.HTTPError:
            raise OAuth2ServiceError("HTTP error during token validation.") from None
        except Exception:
            raise OAuth2ServiceError("Token validation failed.") from None

    # ==================== Utility Methods ====================

    @staticmethod
    def validate_state(provided_state: str, expected_state: str) -> bool:
        """
        Validate OAuth2 state parameter.

        Args:
            provided_state: State from callback
            expected_state: State that was generated

        Returns:
            True if states match

        Example:
            is_valid = OAuth2Service.validate_state(
                provided_state=request.query_params["state"],
                expected_state=stored_state
            )
        """
        return secrets.compare_digest(provided_state, expected_state)

    @staticmethod
    def calculate_token_expiry(expires_in: int) -> str:
        """
        Calculate token expiry timestamp from expires_in seconds.

        Args:
            expires_in: Seconds until token expires

        Returns:
            ISO format timestamp

        Example:
            expires_at = OAuth2Service.calculate_token_expiry(3600)
            # Returns something like "2025-01-19T11:00:00"
        """
        from datetime import datetime, timedelta
        expires_at = datetime.utcnow() + timedelta(seconds=expires_in)
        return expires_at.isoformat()
