"""Resource limits retain rate headers and survive a catch-all handler."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.limit_errors import (
    LimitExceeded,
    DenialEnvelope,
    limit_exceeded_handler,
    quota_denied,
    rate_denied,
)


# ---- Factory unit tests (status + layer + code + reason) --------------------


def test_rate_denied_is_429_with_headers():
    exc = rate_denied(key="sync_exec", limit=150, remaining=0, reset_at=999, retry_after=42)
    assert exc.http_status == 429
    assert exc.envelope.layer == "rate"
    assert exc.envelope.code == "rate_limit_exceeded"
    assert exc.headers["X-RateLimit-Limit"] == "150"
    assert exc.headers["X-RateLimit-Remaining"] == "0"
    assert exc.headers["X-RateLimit-Reset"] == "999"
    assert exc.headers["Retry-After"] == "42"


def test_rate_denied_default_retry_after():
    exc = rate_denied(key="api")
    assert exc.headers["Retry-After"] == "60"


def test_quota_denied_is_403():
    exc = quota_denied(key="max_knowledge_bases", current=3, limit=3)
    assert exc.http_status == 403
    assert exc.envelope.layer == "quota"
    assert exc.envelope.code == "quota_exceeded"


def test_envelope_has_exact_field_set():
    env = DenialEnvelope(code="c", layer="quota", key="k", current=1, limit=2, reason="r")
    assert set(env.as_dict().keys()) == {"code", "layer", "key", "current", "limit", "reason"}


# ---- Handler integration via Starlette TestClient ---------------------------


def _app_with_routes() -> FastAPI:
    app = FastAPI()
    app.add_exception_handler(LimitExceeded, limit_exceeded_handler)

    # Mirror main.py: ALSO register a broad catch-all Exception handler so the test
    # exercises the real coexistence (specific LimitExceeded handler must win over
    # the catch-all; a generic error must fall to the catch-all).
    async def _catch_all(request, exc):
        from fastapi.responses import JSONResponse

        return JSONResponse(status_code=500, content={"detail": "internal"})

    app.add_exception_handler(Exception, _catch_all)

    @app.get("/rate")
    async def _rate():
        raise rate_denied(key="sync_exec", limit=50, remaining=0, reset_at=123, retry_after=7)

    @app.get("/quota")
    async def _quota():
        raise quota_denied(key="seats", current=5, limit=5)

    @app.get("/boom")
    async def _boom():
        raise RuntimeError("kaboom")

    return app


def test_handler_returns_each_variant():
    client = TestClient(_app_with_routes(), raise_server_exceptions=False)

    r = client.get("/rate")
    assert r.status_code == 429
    assert r.json()["layer"] == "rate"
    assert r.headers["X-RateLimit-Limit"] == "50"
    assert r.headers["Retry-After"] == "7"

    r = client.get("/quota")
    assert r.status_code == 403 and r.json()["code"] == "quota_exceeded"


def test_specific_limit_handler_wins_over_catchall():
    client = TestClient(_app_with_routes(), raise_server_exceptions=False)

    response = client.get("/rate")
    assert response.status_code == 429
    assert response.json()["layer"] == "rate"

    r_generic = client.get("/boom")
    assert r_generic.status_code == 500  # generic error fell to the catch-all
    body = r_generic.json()
    assert body.get("detail") == "internal"
    assert body.get("layer") is None  # NOT a limit envelope
