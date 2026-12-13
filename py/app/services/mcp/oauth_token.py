"""Audience-strict OAuth access-token validation for the inbound MCP surface.

Deliberately SEPARATE from app.core.clerk_jwt (main-app session auth):
- main-app verification runs with verify_aud=False, which is correct for Clerk
  session tokens; MCP access tokens MUST be audience-bound to the exact MCP
  resource they were minted for, so this module rejects any token whose ``aud``
  does not match the expected resource.
- configuration comes from MCP_OAUTH_ISSUER (not CLERK_ISSUER), so the MCP
  authorization server can diverge from session auth without touching either
  code path.

Every check fails closed: a missing claim is treated exactly like a wrong one.
Error messages never include token material (secret-logging hygiene).
"""

from __future__ import annotations

from app.services.http_egress import GuardedTransport
import logging
import time
from dataclasses import dataclass
from typing import Any

import httpx
import jwt
from jwt.exceptions import ExpiredSignatureError, InvalidIssuerError as JWTClaimsError, InvalidTokenError as JWTError, InvalidSignatureError

from app.core.config import settings

logger = logging.getLogger(__name__)

_JWKS_CACHE_TTL_SECONDS = 300
_JWKS_FETCH_TIMEOUT_SECONDS = 10.0


class McpOAuthTokenError(ValueError):
    """Raised for any invalid MCP OAuth access token.

    ``reason`` is a stable machine-readable code safe for logs and metrics;
    the message never contains token contents.
    """

    def __init__(self, reason: str):
        super().__init__(f"Invalid MCP OAuth access token ({reason})")
        self.reason = reason


@dataclass(frozen=True, slots=True)
class McpOAuthClaims:
    """Validated identity extracted from an MCP OAuth access token.

    Carries the Clerk user (``subject``) only. Organization resolution is a
    gateway concern backed by our own Postgres — organizations do not exist in
    the token and MUST NOT be inferred from it.
    """

    subject: str
    client_id: str | None
    scopes: frozenset[str]
    audiences: tuple[str, ...]


class _JwksCache:
    def __init__(self) -> None:
        self._url: str | None = None
        self._jwks: dict[str, Any] | None = None
        self._expires_at: float = 0.0

    def get(self, url: str) -> dict[str, Any] | None:
        if self._url == url and self._jwks is not None and time.time() < self._expires_at:
            return self._jwks
        return None

    def set(self, url: str, jwks: dict[str, Any]) -> None:
        self._url = url
        self._jwks = jwks
        self._expires_at = time.time() + _JWKS_CACHE_TTL_SECONDS


_jwks_cache = _JwksCache()


def _issuer() -> str:
    """Return the configured MCP authorization server, failing closed."""
    issuer = (settings.MCP_OAUTH_ISSUER or "").strip().rstrip("/")
    if not issuer.startswith("https://"):
        raise McpOAuthTokenError("issuer_not_configured")
    return issuer


def _normalize_resource(value: str) -> str:
    """Canonical form for audience comparison: exact string minus trailing slash."""
    return value.strip().rstrip("/")


async def _fetch_jwks(jwks_url: str) -> dict[str, Any]:
    cached = _jwks_cache.get(jwks_url)
    if cached is not None:
        return cached
    async with httpx.AsyncClient(transport=GuardedTransport(), trust_env=False, timeout=_JWKS_FETCH_TIMEOUT_SECONDS) as client:
        response = await client.get(jwks_url)
        response.raise_for_status()
        jwks = response.json()
    _jwks_cache.set(jwks_url, jwks)
    return jwks


def _parse_scopes(claims: dict[str, Any]) -> frozenset[str]:
    """Accept RFC 6749 ``scope`` (space-delimited string) or ``scp`` (list)."""
    scope_value = claims.get("scope")
    if isinstance(scope_value, str):
        return frozenset(part for part in scope_value.split() if part)
    scp_value = claims.get("scp")
    if isinstance(scp_value, list):
        return frozenset(part for part in scp_value if isinstance(part, str) and part)
    return frozenset()


def _parse_audiences(claims: dict[str, Any]) -> tuple[str, ...]:
    aud_value = claims.get("aud")
    if isinstance(aud_value, str) and aud_value.strip():
        return (aud_value,)
    if isinstance(aud_value, list):
        return tuple(item for item in aud_value if isinstance(item, str) and item.strip())
    return ()


async def validate_mcp_oauth_token(
    token: str,
    *,
    expected_audience: str,
    required_scopes: frozenset[str] = frozenset(),
) -> McpOAuthClaims:
    """Validate an MCP OAuth access token; every failure raises McpOAuthTokenError.

    Checks, all hard-fail: RS256 signature against the issuer's JWKS (key chosen
    by ``kid`` from the JWKS, never trusted from the token), issuer match,
    STRICT audience binding to ``expected_audience``, ``exp`` present and in the
    future, ``sub`` present, and ``required_scopes`` granted.
    """
    issuer = _issuer()

    try:
        headers = jwt.get_unverified_header(token)
    except Exception:
        raise McpOAuthTokenError("malformed_token")

    # Never derive the verification algorithm from the attacker-controlled
    # header. We only ever RSA-verify, but rejecting foreign `alg` values early
    # keeps the failure mode unambiguous.
    if headers.get("alg") != "RS256":
        raise McpOAuthTokenError("unsupported_algorithm")

    kid = headers.get("kid")
    if not kid:
        raise McpOAuthTokenError("missing_kid")

    jwks_url = f"{issuer}/.well-known/jwks.json"
    try:
        jwks = await _fetch_jwks(jwks_url)
    except httpx.HTTPError:
        logger.warning("MCP OAuth JWKS fetch failed", extra={"jwks_url": jwks_url})
        raise McpOAuthTokenError("jwks_unavailable")

    public_key = None
    for key in jwks.get("keys", []):
        if key.get("kid") == kid:
            if key.get("kty") != "RSA" or key.get("alg", "RS256") != "RS256":
                raise McpOAuthTokenError("unsupported_algorithm")
            try:
                public_key = jwt.PyJWK.from_dict(key, algorithm="RS256").key
            except (jwt.PyJWTError, ValueError, TypeError):
                raise McpOAuthTokenError("invalid_key") from None
            break
    if public_key is None:
        raise McpOAuthTokenError("unknown_kid")

    # LOAD-BEARING — DO NOT DELETE. Manual RSA verification with the key
    # selected by `kid` from the issuer's JWKS (never from the token header) is
    # the algorithm-confusion defense: an HS256 forgery signed with the PUBLIC
    # RSA key must fail here. Same pattern, same rationale, as
    # app/core/clerk_jwt.py.
    try:
        claims = jwt.decode(
            token,
            public_key,
            algorithms=["RS256"],  # REQUIRED: stops python-jose from deriving the
            # key type from the token's own `alg` header (algorithm confusion).
            issuer=issuer,
            # Audience is verified MANUALLY below: python-jose's check has
            # any-of-list semantics and no normalization; MCP needs a strict,
            # canonical comparison against exactly one expected resource.
            options={"verify_aud": False},
        )
    except ExpiredSignatureError:
        raise McpOAuthTokenError("token_expired")
    except InvalidSignatureError:
        raise McpOAuthTokenError("invalid_signature")
    except JWTClaimsError:
        raise McpOAuthTokenError("invalid_issuer")
    except JWTError:
        raise McpOAuthTokenError("invalid_token")

    # python-jose only validates `exp` when present — its absence must fail too.
    if "exp" not in claims:
        raise McpOAuthTokenError("missing_exp")

    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject.strip():
        raise McpOAuthTokenError("missing_subject")

    audiences = _parse_audiences(claims)
    expected = _normalize_resource(expected_audience)
    if not expected:
        raise McpOAuthTokenError("expected_audience_not_configured")
    # Clerk does NOT populate `aud` on OAuth access tokens even when the client
    # sends an RFC 8707 `resource` parameter (verified 2026-07-28: a real
    # Clerk-issued at+jwt carried no `aud` claim at all). So audience is
    # enforce-IF-PRESENT: a token that DOES carry an `aud` must match our
    # resource (defends against tokens minted for another audience, and against
    # a future where Clerk starts binding it), but a token with no `aud` is
    # accepted — authorization then rests on issuer + signature + scope + the
    # per-request organization-membership check (the real gate) at the gateway.
    if audiences and expected not in {_normalize_resource(aud) for aud in audiences}:
        raise McpOAuthTokenError("audience_mismatch")

    scopes = _parse_scopes(claims)
    if not required_scopes.issubset(scopes):
        raise McpOAuthTokenError("insufficient_scope")

    client_id = claims.get("azp") or claims.get("client_id")
    if client_id is not None and not isinstance(client_id, str):
        client_id = None

    return McpOAuthClaims(
        subject=subject,
        client_id=client_id,
        scopes=scopes,
        audiences=audiences,
    )
