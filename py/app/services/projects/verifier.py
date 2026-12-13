"""Per-project third-party JWT verification (Clerk / Firebase / Auth0 / Supabase).

Structural template: app/services/mcp/oauth_token.py — typed failure reasons, no
token material in logs, a frozen output DTO. What is generalized here:

* **Config is data, per project**, not process-global settings. Two projects in
  the same organization can verify against different providers and tenants.
* **``jwks_uri`` is stored, never derived.** ``{issuer}/.well-known/jwks.json``
  is right for Clerk and Auth0 but wrong for Firebase (an x509 cert map at a
  Google endpoint) and Supabase (``/auth/v1/...``).
* **The issuer is matched trailing-slash-insensitively.** Auth0 alone mints
  ``iss`` with a trailing slash, and we normalize it away on write — so an exact
  comparison would reject every Auth0 token no matter how the project is
  configured.
* **The algorithm allowlist is per-project data**, not an ``RS256`` literal.
* **Audience policy is per-provider.** Clerk omits ``aud`` on access tokens, so
  it needs enforce-if-present; Firebase and Auth0 always populate it and must
  require it — there the audience IS the tenant discriminator.
* **The JWKS cache is keyed**, not a single slot. Both existing verifiers hold
  one JWKS for the whole process, which N projects would thrash into a
  fetch-per-request.

ALGORITHM-CONFUSION DEFENSE is preserved exactly: the
verification key is selected by ``kid`` from the issuer's TRUSTED key set and its
type is derived from that key set, NEVER from the token's own ``alg`` header;
the token's ``alg`` is additionally checked against the project's allowlist
before anything else; and ``jwt.decode`` always receives an explicit
``algorithms=`` list. An RS256-configured project can never accept an HS256
token forged with the public key.
"""

from __future__ import annotations

from app.services.http_egress import EgressBlocked, GuardedTransport
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

import httpx
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import serialization
from cryptography.x509 import load_pem_x509_certificate
import jwt
from jwt.exceptions import ExpiredSignatureError, InvalidIssuerError as JWTClaimsError, InvalidTokenError as JWTError, InvalidSignatureError

logger = logging.getLogger(__name__)

_JWKS_CACHE_TTL_SECONDS = 300
_JWKS_FETCH_TIMEOUT_SECONDS = 10.0
# External end-user devices have far worse clock hygiene than server-side OAuth
# clients, and python-jose defaults to zero leeway.
DEFAULT_LEEWAY_SECONDS = 60
MAX_LEEWAY_SECONDS = 300

SUPPORTED_ALGORITHMS = frozenset({"RS256", "ES256", "HS256"})
_ASYMMETRIC_ALGORITHMS = frozenset({"RS256", "ES256"})

# Firebase publishes x509 certificates keyed by kid instead of a JWKS document.
_X509_KEY_SOURCE_HOSTS = ("www.googleapis.com", "securetoken.google.com")


class ProjectTokenError(ValueError):
    """Verification failure carrying a stable, machine-readable reason.

    ``reason`` is safe for logs and metrics; the message never contains token
    contents. Callers surface an opaque ``invalid_token`` to the end user and
    keep the reason server-side.
    """

    def __init__(self, reason: str):
        super().__init__(f"Invalid project access token ({reason})")
        self.reason = reason


@dataclass(frozen=True, slots=True)
class VerifiedSubject:
    """The identity a verified token proves.

    Carries the third-party subject ONLY. Organization and project are resolved
    from the request Host against our own database and MUST NOT be inferred from
    the token — the same discipline as McpOAuthClaims.
    """

    subject: str
    email: Optional[str] = None
    display_name: Optional[str] = None
    claims_digest: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class VerifierConfig:
    """Per-project verifier configuration, read from project_auth_verifiers."""

    provider: str
    issuer: str
    jwks_uri: str
    audience: Optional[str] = None
    aud_policy: str = "required"
    algorithms: tuple[str, ...] = ("RS256",)
    leeway_seconds: int = DEFAULT_LEEWAY_SECONDS
    shared_secret: Optional[str] = None

    @classmethod
    def from_row(cls, row: Any, *, shared_secret: Optional[str] = None) -> VerifierConfig:
        algorithms = tuple(
            str(a).upper() for a in (row.algorithms or ["RS256"]) if str(a).strip()
        )
        return cls(
            provider=row.provider,
            issuer=(row.issuer or "").rstrip("/"),
            jwks_uri=row.jwks_uri,
            audience=row.audience,
            aud_policy=row.aud_policy,
            algorithms=algorithms or ("RS256",),
            leeway_seconds=min(
                max(int(row.leeway_seconds or DEFAULT_LEEWAY_SECONDS), 0), MAX_LEEWAY_SECONDS
            ),
            shared_secret=shared_secret,
        )


class _KeySetCache:
    """TTL cache of verification key sets, keyed by source URL.

    Keyed (unlike app/core/clerk_jwt.py's single unkeyed slot and
    app/services/mcp/oauth_token.py's single-URL slot) because a deployment
    serves many projects against many issuers concurrently.
    """

    def __init__(self) -> None:
        self._entries: dict[str, tuple[float, dict[str, Any]]] = {}

    def get(self, url: str) -> Optional[dict[str, Any]]:
        entry = self._entries.get(url)
        if entry is None:
            return None
        expires_at, keys = entry
        if time.time() >= expires_at:
            self._entries.pop(url, None)
            return None
        return keys

    def set(self, url: str, keys: dict[str, Any], ttl_seconds: int = _JWKS_CACHE_TTL_SECONDS) -> None:
        self._entries[url] = (time.time() + ttl_seconds, keys)

    def clear(self) -> None:
        self._entries.clear()


_key_cache = _KeySetCache()


def _algorithm_for_jwk(key_data: Mapping[str, Any]) -> Optional[str]:
    """Pick the algorithm from the TRUSTED key material, never from the token."""
    declared = key_data.get("alg")
    if isinstance(declared, str) and declared.upper() in SUPPORTED_ALGORITHMS:
        return declared.upper()
    kty = (key_data.get("kty") or "").upper()
    if kty == "RSA":
        return "RS256"
    if kty == "EC":
        return "ES256"
    return None


async def _fetch(url: str) -> Any:
    async with httpx.AsyncClient(transport=GuardedTransport(), trust_env=False, timeout=_JWKS_FETCH_TIMEOUT_SECONDS) as client:
        response = await client.get(url)
        response.raise_for_status()
        return response.json()


def _is_x509_key_source(jwks_uri: str) -> bool:
    lowered = jwks_uri.lower()
    return any(host in lowered for host in _X509_KEY_SOURCE_HOSTS) and not lowered.endswith(
        "jwks.json"
    )


async def _load_key_set(jwks_uri: str) -> dict[str, Any]:
    """Return ``{kid: (jose_key, algorithm)}`` for the issuer's published keys.

    Two shapes are supported: a JWKS document (``{"keys": [...]}``) and
    Firebase's x509 certificate map (``{kid: "-----BEGIN CERTIFICATE-----..."}``).
    """
    cached = _key_cache.get(jwks_uri)
    if cached is not None:
        return cached

    try:
        payload = await _fetch(jwks_uri)
    except (httpx.HTTPError, EgressBlocked, ValueError):
        logger.warning("Project key retrieval failed")
        raise ProjectTokenError("jwks_unavailable") from None

    keys: dict[str, Any] = {}
    if isinstance(payload, dict) and isinstance(payload.get("keys"), list):
        for key_data in payload["keys"]:
            if not isinstance(key_data, dict):
                continue
            kid = key_data.get("kid")
            algorithm = _algorithm_for_jwk(key_data)
            if not kid or algorithm is None:
                continue
            try:
                keys[str(kid)] = (jwt.PyJWK.from_dict(key_data, algorithm=algorithm).key, algorithm)
            except Exception:
                continue
    elif isinstance(payload, dict):
        # Firebase x509 certificate map.
        for kid, pem in payload.items():
            if not isinstance(pem, str) or "CERTIFICATE" not in pem:
                continue
            try:
                certificate = load_pem_x509_certificate(pem.encode(), default_backend())
                public_pem = certificate.public_key().public_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PublicFormat.SubjectPublicKeyInfo,
                )
                keys[str(kid)] = (public_pem, "RS256")
            except Exception:
                continue

    if not keys:
        raise ProjectTokenError("jwks_unavailable")
    _key_cache.set(jwks_uri, keys)
    return keys


def _parse_audiences(claims: Mapping[str, Any]) -> tuple[str, ...]:
    raw = claims.get("aud")
    if isinstance(raw, str):
        return (raw.strip(),) if raw.strip() else ()
    if isinstance(raw, list):
        return tuple(a.strip() for a in raw if isinstance(a, str) and a.strip())
    return ()


def _claims_digest(claims: Mapping[str, Any]) -> dict[str, Any]:
    """A small, non-secret slice of the token for the Authentication tab.

    Deliberately an allowlist: an arbitrary third-party token may carry custom
    claims we must not persist.
    """
    allowed = ("email", "name", "given_name", "family_name", "picture", "phone_number", "iss")
    digest: dict[str, Any] = {}
    for key in allowed:
        value = claims.get(key)
        if isinstance(value, (str, int, float, bool)):
            digest[key] = value
    return digest


async def verify_project_token(token: str, config: VerifierConfig) -> VerifiedSubject:
    """Verify an inbound end-user JWT against one project's verifier.

    Fails closed: a missing claim is treated exactly like a wrong one, and every
    rejection carries a stable machine reason rather than a bare None.
    """
    if not token or not isinstance(token, str):
        raise ProjectTokenError("malformed_token")

    allowed_algorithms = {a.upper() for a in config.algorithms} & SUPPORTED_ALGORITHMS
    if not allowed_algorithms:
        raise ProjectTokenError("verifier_not_configured")
    if not config.issuer.startswith("https://"):
        raise ProjectTokenError("issuer_not_configured")

    try:
        headers = jwt.get_unverified_header(token)
    except Exception:
        raise ProjectTokenError("malformed_token")

    # Reject a foreign `alg` BEFORE touching key material. The header is
    # attacker-controlled, so it may only ever narrow, never select.
    token_alg = (headers.get("alg") or "").upper()
    if token_alg not in allowed_algorithms:
        raise ProjectTokenError("unsupported_algorithm")

    if config.provider == "local":
        from .local_key import public_key

        if token_alg != "ES256" or config.aud_policy != "required":
            raise ProjectTokenError("unsupported_algorithm")
        try:
            verification_key = public_key(config.jwks_uri)
        except ValueError:
            raise ProjectTokenError("verifier_not_configured") from None
        decode_algorithms = ["ES256"]
    elif token_alg == "HS256":
        # Symmetric verification is opt-in per project and uses the stored
        # shared secret. It can never be reached by a project configured for an
        # asymmetric algorithm, because of the allowlist check above.
        if not config.shared_secret:
            raise ProjectTokenError("shared_secret_not_configured")
        verification_key = config.shared_secret
        decode_algorithms = ["HS256"]
    else:
        kid = headers.get("kid")
        if not kid:
            raise ProjectTokenError("missing_kid")
        key_set = await _load_key_set(config.jwks_uri)
        entry = key_set.get(str(kid))
        if entry is None:
            raise ProjectTokenError("unknown_kid")
        public_key, key_algorithm = entry
        # The algorithm comes from the TRUSTED key set. If the issuer publishes
        # an RSA key, an ES256-claiming token cannot borrow it.
        if key_algorithm not in allowed_algorithms or key_algorithm != token_alg:
            raise ProjectTokenError("unsupported_algorithm")

        # LOAD-BEARING — DO NOT DELETE. Manual verification with the key selected
        # by `kid` from the issuer's published key set (never from the token
        # header) is the algorithm-confusion defense: a forgery that claims a
        # different algorithm and is signed with the PUBLIC key must fail here.
        # Same pattern, same rationale, as app/core/clerk_jwt.py and
        # app/services/mcp/oauth_token.py.
        verification_key = public_key
        decode_algorithms = [key_algorithm]

    try:
        claims = jwt.decode(
            token,
            verification_key,
            # REQUIRED: without an explicit list python-jose derives the key type
            # from the token's own `alg` header, which is the confusion bug.
            algorithms=decode_algorithms,
            # Issuer and audience are both checked manually below, so the
            # per-provider policies are explicit rather than delegated.
            options={"verify_aud": False}, leeway=config.leeway_seconds,
        )
    except ExpiredSignatureError:
        raise ProjectTokenError("token_expired")
    except InvalidSignatureError:
        raise ProjectTokenError("invalid_signature")
    except JWTClaimsError:
        raise ProjectTokenError("invalid_claims")
    except JWTError:
        raise ProjectTokenError("invalid_token")

    # Issuer, compared trailing-slash-insensitively — deliberately NOT delegated
    # to python-jose's `issuer=` kwarg, which is an exact string comparison.
    # Auth0 mints `iss` as `https://tenant.auth0.com/` WITH a trailing slash,
    # while both the write path (ProjectService._build_verifier) and
    # VerifierConfig.from_row rstrip it off — so an exact match rejects every
    # Auth0 token as a foreign issuer, with no configuration able to fix it.
    # The same normalization is already applied to `aud` below.
    claim_issuer = claims.get("iss")
    if not isinstance(claim_issuer, str) or claim_issuer.strip().rstrip("/") != config.issuer:
        raise ProjectTokenError("invalid_issuer")

    # python-jose validates `exp` only when present — its absence must fail too.
    if "exp" not in claims:
        raise ProjectTokenError("missing_exp")

    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject.strip():
        raise ProjectTokenError("missing_subject")

    audiences = _parse_audiences(claims)
    expected = (config.audience or "").strip().rstrip("/")
    if config.aud_policy == "required":
        # Firebase and Auth0 always populate `aud`, and there the audience IS the
        # tenant discriminator — so a missing one is a rejection, not a pass.
        if not expected:
            raise ProjectTokenError("expected_audience_not_configured")
        if not audiences:
            raise ProjectTokenError("missing_audience")
        if expected not in {a.rstrip("/") for a in audiences}:
            raise ProjectTokenError("audience_mismatch")
    elif expected and audiences:
        # enforce-if-present: Clerk omits `aud` entirely, but a token that DOES
        # carry one must still match.
        if expected not in {a.rstrip("/") for a in audiences}:
            raise ProjectTokenError("audience_mismatch")

    email = claims.get("email")
    name = claims.get("name") or claims.get("given_name")
    return VerifiedSubject(
        subject=subject.strip(),
        email=email if isinstance(email, str) and email.strip() else None,
        display_name=name if isinstance(name, str) and name.strip() else None,
        claims_digest=_claims_digest(claims),
    )


def reset_key_cache() -> None:
    """Test hook; also used when a project rotates its verifier configuration."""
    _key_cache.clear()
