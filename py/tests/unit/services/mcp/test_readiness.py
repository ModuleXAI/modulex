from __future__ import annotations

import uuid

import pytest
from fastapi import HTTPException

from app.services.mcp import readiness


@pytest.mark.asyncio
async def test_schema_readiness_dependency_fails_closed() -> None:
    prior = readiness.is_mcp_schema_ready()
    try:
        readiness.set_mcp_schema_ready(False)
        with pytest.raises(HTTPException) as exc_info:
            await readiness.require_mcp_schema_ready()
        assert exc_info.value.status_code == 503
        assert exc_info.value.headers["Retry-After"] == "30"
        assert exc_info.value.headers["Cache-Control"] == "no-store"
        assert uuid.UUID(exc_info.value.headers["X-Correlation-ID"])
    finally:
        readiness.set_mcp_schema_ready(prior)


@pytest.mark.asyncio
async def test_schema_readiness_dependency_allows_verified_schema() -> None:
    prior = readiness.is_mcp_schema_ready()
    try:
        readiness.set_mcp_schema_ready(True)
        assert await readiness.require_mcp_schema_ready() is None
    finally:
        readiness.set_mcp_schema_ready(prior)
