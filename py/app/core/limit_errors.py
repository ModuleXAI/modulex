"""Shared HTTP response format for resource and rate limits."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional

from fastapi import Request
from fastapi.responses import JSONResponse

# Layer vocabulary (item 38). Kept as a plain tuple (not an Enum) so the envelope

@dataclass
class DenialEnvelope:
    """Stable wire format used by the UI and project clients."""

    code: str
    layer: str
    key: Optional[str] = None
    current: Optional[float] = None
    limit: Optional[float] = None
    reason: Optional[str] = None

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


class LimitExceeded(Exception):
    """Raised by a synchronous gate to reject a request (CC4 reject-before-write).

    Carries the ``DenialEnvelope``, the HTTP status to emit, and optional response
    headers (used for the rate-limit ``X-RateLimit-*`` / ``Retry-After`` set).
    More specific than ``Exception``, so Starlette routes it to
    ``limit_exceeded_handler`` ahead of the catch-all handler in ``main.py``.
    """

    def __init__(
        self,
        envelope: DenialEnvelope,
        http_status: int,
        headers: Optional[Dict[str, str]] = None,
    ) -> None:
        self.envelope = envelope
        self.http_status = http_status
        self.headers = headers or {}
        super().__init__(f"{envelope.layer}:{envelope.code}")


# --- Per-layer factories (bake in the correct status, item 38) -----------------


def rate_denied(
    *,
    key: str,
    limit: Optional[int] = None,
    remaining: Optional[int] = None,
    reset_at: Optional[int] = None,
    retry_after: Optional[int] = None,
    current: Optional[float] = None,
) -> LimitExceeded:
    """429. Includes the rate-limit headers (shape mirrors ``core/auth.py:161-170``).

    A numeric header is OMITTED when its value is None (so a client never parses an
    empty string into NaN); ``Retry-After`` always defaults to 60.
    """
    envelope = DenialEnvelope(
        code="rate_limit_exceeded",
        layer="rate",
        key=key,
        current=current,
        limit=limit,
        reason="rate_limit_exceeded",
    )
    headers: Dict[str, str] = {
        "Retry-After": str(retry_after if retry_after is not None else 60),
    }
    if limit is not None:
        headers["X-RateLimit-Limit"] = str(limit)
    if remaining is not None:
        headers["X-RateLimit-Remaining"] = str(remaining)
    if reset_at is not None:
        headers["X-RateLimit-Reset"] = str(reset_at)
    return LimitExceeded(envelope, 429, headers)


def quota_denied(
    *,
    key: str,
    current: Optional[float] = None,
    limit: Optional[float] = None,
    reason: str = "quota_exceeded",
) -> LimitExceeded:
    """403. A per-resource quota (seats, knowledge bases, …) was hit."""
    envelope = DenialEnvelope(
        code="quota_exceeded",
        layer="quota",
        key=key,
        current=current,
        limit=limit,
        reason=reason,
    )
    return LimitExceeded(envelope, 403)


async def limit_exceeded_handler(request: Request, exc: LimitExceeded) -> JSONResponse:
    """FastAPI handler: emit the envelope with its status + any headers."""
    return JSONResponse(
        status_code=exc.http_status,
        content=exc.envelope.as_dict(),
        headers=exc.headers or None,
    )
