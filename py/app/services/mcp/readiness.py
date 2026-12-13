"""Process-local readiness gate for the inbound MCP schema."""

import uuid

from fastapi import HTTPException, status

from app.core.config import settings

# Unit tests and local route-contract tests do not run the application lifespan.
# Deployed environments are closed until startup verifies the canonical schema.
_schema_ready = settings.ENVIRONMENT not in {"production", "staging"}


def set_mcp_schema_ready(ready: bool) -> None:
    global _schema_ready
    _schema_ready = ready


def is_mcp_schema_ready() -> bool:
    return _schema_ready


async def require_mcp_schema_ready() -> None:
    if not _schema_ready:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="MCP publishing is temporarily unavailable",
            headers={
                "Retry-After": "30",
                "Cache-Control": "no-store",
                "X-Correlation-ID": str(uuid.uuid4()),
            },
        )
