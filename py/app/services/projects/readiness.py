"""Process-local readiness gate for the Projects runtime schema.

Startup swallows migration failures (they only print a warning, and production
runs at LOG_LEVEL=WARNING), so a replica can come up with a half-applied schema.
The external-facing Projects runtime must stay CLOSED in that case rather than
serve end-user traffic without its attribution constraints.

Mirrors app/services/mcp/readiness.py.
"""

from __future__ import annotations

import uuid

from fastapi import HTTPException, status

from app.core.config import settings

# Unit tests and local route-contract tests do not run the application lifespan.
# Deployed environments are closed until startup verifies the schema.
_schema_ready = settings.ENVIRONMENT not in {"production", "staging"}


def set_projects_schema_ready(ready: bool) -> None:
    global _schema_ready
    _schema_ready = ready


def is_projects_schema_ready() -> bool:
    return _schema_ready


async def require_projects_schema_ready() -> None:
    if not _schema_ready:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Projects are temporarily unavailable",
            headers={
                "Retry-After": "30",
                "Cache-Control": "no-store",
                "X-Correlation-ID": str(uuid.uuid4()),
            },
        )
