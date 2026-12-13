"""Short-lived HMAC authorizations for this installation's same-origin upload API."""
import base64
import hashlib
import hmac
import json
import time
from typing import Any, Dict

from app.core.config import settings

# Token schema version — bump if the bound-field set changes.
TOKEN_VERSION = 1
DEFAULT_TTL_SECONDS = 3600


class UploadTokenError(Exception):
    """Raised when an upload token is missing, malformed, tampered, or expired."""


def _secret() -> bytes:
    secret = settings.INTERNAL_API_SECRET
    if not secret:
        raise UploadTokenError("INTERNAL_API_SECRET is not configured")
    return secret.encode("utf-8")


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def sign_upload_token(payload: Dict[str, Any], ttl_seconds: int = DEFAULT_TTL_SECONDS) -> str:
    """Bind the authenticated user, workspace, purpose, exact size and server-generated key."""
    body = dict(payload)
    body.setdefault("v", TOKEN_VERSION)
    body.setdefault("exp", int(time.time()) + ttl_seconds)

    encoded = _b64url(json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signature = hmac.new(_secret(), encoded.encode("ascii"), hashlib.sha256).digest()
    return f"{encoded}.{_b64url(signature)}"


def verify_upload_token(token: str) -> Dict[str, Any]:
    """
    Verify signature (constant-time, BEFORE parsing), version, and expiry; return the payload.

    Raises UploadTokenError on any failure.
    """
    if not token or len(token) > 16_384 or not token.isascii() or token.count(".") != 1:
        raise UploadTokenError("Malformed upload token")

    encoded, _, signature_part = token.partition(".")
    expected = hmac.new(_secret(), encoded.encode("ascii"), hashlib.sha256).digest()
    try:
        provided = _b64url_decode(signature_part)
    except Exception:  # noqa: BLE001
        raise UploadTokenError("Malformed upload token signature") from None

    # Constant-time compare BEFORE we json.loads anything from the payload.
    if not hmac.compare_digest(expected, provided) or _b64url(provided) != signature_part:
        raise UploadTokenError("Invalid upload token signature")

    try:
        payload = json.loads(_b64url_decode(encoded))
    except Exception:  # noqa: BLE001
        raise UploadTokenError("Malformed upload token payload") from None

    if not isinstance(payload, dict) or payload.get("v") != TOKEN_VERSION:
        raise UploadTokenError("Unsupported upload token version")
    if int(payload.get("exp", 0)) <= int(time.time()):
        raise UploadTokenError("Upload token has expired")

    return payload
