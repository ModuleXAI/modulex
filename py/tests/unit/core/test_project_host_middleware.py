"""A project hostname must expose the project runtime and nothing else.

Every ModuleX route is mounted on one FastAPI app and TrustedHostMiddleware is
deliberately absent, so the moment a project hostname points at the ingress the
whole route table would answer on it. This middleware is the only thing making
hostnames one-way, and it runs on every request — so its behaviour is pinned
here rather than left to an integration test that may not exercise each path.
"""

from __future__ import annotations

import pytest

from app.core import project_host_middleware as mod
from app.core.config import settings
from app.core.project_host_middleware import ProjectHostMiddleware

pytestmark = pytest.mark.unit

APEX = "projects-staging.modulex.example"


@pytest.fixture(autouse=True)
def _apex(monkeypatch):
    monkeypatch.setattr(settings, "PROJECTS_BASE_DOMAIN", APEX)
    yield


async def _call(host: str, path: str) -> tuple[int, bytes]:
    """Drive the middleware directly and report what the client would see."""
    reached_app = False

    async def app(scope, receive, send):
        nonlocal reached_app
        reached_app = True
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"APP"})

    sent: list[dict] = []

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "path": path,
        "headers": [(b"host", host.encode())],
    }
    await ProjectHostMiddleware(app)(scope, lambda: None, send)

    status = next(m["status"] for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    assert reached_app == (status == 200 and body == b"APP")
    return status, body


# ------------------------------------------------------- project hostnames


@pytest.mark.parametrize(
    "path",
    [
        "/projects",
        "/admin/organizations",
        "/auth/me",
        "/credentials",
        "/openapi.json",
        "/docs",
        "/",
    ],
)
async def test_platform_routes_404_on_a_project_host(path):
    status, body = await _call(f"acme.{APEX}", path)
    assert status == 404
    assert b"No such endpoint on this host" in body


async def test_health_is_not_reachable_on_a_project_host():
    """Health leaks the platform's identity, and nothing needs it here.

    An earlier version allowed it so container probes 'would not depend on Host'.
    The Container Apps probes are tcpSocket and the image HEALTHCHECK calls
    localhost, so no probe ever arrives with a project Host — the carve-out only
    disclosed {"service": "ModuleX", "version": ...} on a customer's own domain.
    """
    for path in ("/system/health", "/health", "/system/health/mcp"):
        status, _ = await _call(f"acme.{APEX}", path)
        assert status == 404, f"{path} still answers on a project host"


async def test_the_project_runtime_is_reachable():
    status, body = await _call(f"acme.{APEX}", "/api/v1/hello-world")
    assert (status, body) == (200, b"APP")


# ------------------------------------------------------ platform hostnames


@pytest.mark.parametrize(
    "host",
    [
        "api.staging.modulex.example",
        f"api.{APEX}",          # reserved label
        APEX,                    # the apex itself
        "localhost:8000",        # the image's own HEALTHCHECK
        "10.0.0.4",              # an internal probe
    ],
)
async def test_platform_hosts_are_untouched(host):
    """The middleware must not narrow anything that is not a project host.

    Health in particular has to keep working off-project, which is the half of
    the original concern that was real.
    """
    for path in ("/system/health", "/projects", "/docs"):
        status, body = await _call(host, path)
        assert (status, body) == (200, b"APP"), f"{host}{path} was wrongly blocked"


async def test_unconfigured_apex_disables_the_middleware_entirely():
    """With no base domain there are no project hosts, so nothing may be blocked."""
    settings.PROJECTS_BASE_DOMAIN = ""
    try:
        status, body = await _call("anything.example.com", "/projects")
        assert (status, body) == (200, b"APP")
    finally:
        settings.PROJECTS_BASE_DOMAIN = APEX


async def test_multi_label_hosts_are_not_project_hosts():
    """a.b.<apex> is not a project host — labels must be exactly one deep."""
    status, body = await _call(f"a.b.{APEX}", "/projects")
    assert (status, body) == (200, b"APP")


def test_the_allowlist_constant_is_gone():
    """Guards against the carve-out being reintroduced by a revert.

    The leak was a named constant, so its absence is the durable signal; a future
    edit restoring it would pass every behavioural test above only if it also
    rewired the check, which this catches earlier and more legibly.
    """
    assert not hasattr(mod, "_ALWAYS_ALLOWED_PREFIXES")
