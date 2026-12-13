"""Keep the platform surface off customer-facing project hostnames.

Every ModuleX route is mounted on one FastAPI app and ``TrustedHostMiddleware``
is deliberately absent (app/main.py), so the moment ``{label}.modulex.example`` or a
customer's ``api.example.com`` points at the ingress, the ENTIRE route table —
``/auth/*``, ``/admin/*``, ``/credentials/*``, the unauthenticated ``/`` endpoint
map, and ``/docs`` outside production — starts answering on that hostname.

This middleware makes hostnames one-way: on a project host ONLY the project
runtime is reachable; everything else 404s. The converse direction is handled
inside the runtime itself, which 404s when the Host resolves to no project.

Pure ASGI on purpose, not BaseHTTPMiddleware: this app streams
``text/event-stream`` from the composer and assistant endpoints, and
BaseHTTPMiddleware breaks streaming responses.
"""

from __future__ import annotations

import logging

from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.services.projects.host_resolver import normalize_host, split_project_subdomain

logger = logging.getLogger(__name__)

# Reachable on a project host. Nothing else is — deliberately including health.
#
# An earlier version carved out /system/health on the reasoning that container
# probes must not depend on Host. That reasoning was wrong: the Container Apps
# readiness and startup probes are `tcpSocket`, so they never issue an HTTP
# request at all, and the image's own HEALTHCHECK calls localhost. Neither ever
# arrives with a project Host, so the carve-out bought nothing and cost the
# white-label premise — anyone hitting a customer's own domain got back
# {"service": "ModuleX", "version": ...}, disclosing both the underlying platform
# and a version number to that customer's end users.
_PROJECT_PATH_PREFIXES = ("/api/v1/",)

_NOT_FOUND_BODY = b'{"error":{"code":"not_found","message":"No such endpoint on this host"}}'


class ProjectHostMiddleware:
    """404 platform routes when the request arrives on a project hostname."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        host = ""
        for key, value in scope.get("headers") or ():
            if key == b"host":
                host = normalize_host(value.decode("latin-1"))
                break

        if host and self._is_project_host(host):
            path = scope.get("path") or "/"
            if not path.startswith(_PROJECT_PATH_PREFIXES):
                await send(
                    {
                        "type": "http.response.start",
                        "status": 404,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"content-length", str(len(_NOT_FOUND_BODY)).encode()),
                            (b"cache-control", b"no-store"),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": _NOT_FOUND_BODY})
                return

        await self.app(scope, receive, send)

    @staticmethod
    def _is_project_host(host: str) -> bool:
        """Cheap, synchronous, allocation-free classification.

        Only the ModuleX-minted subdomain shape is recognised here, because this
        runs on EVERY request and must not touch the database. Custom domains
        are handled by the runtime's own resolver: a customer domain reaching a
        platform route still fails there (no session, no org header), and the
        default-subdomain case is the one that would otherwise expose /admin on
        a ModuleX-branded host.
        """
        apex = (settings.PROJECTS_BASE_DOMAIN or "").strip().strip(".").lower()
        if not apex:
            return False
        # The platform's own hosts sit at the apex or on reserved labels.
        if host == apex:
            return False
        label = split_project_subdomain(host)
        if label is None:
            return False
        return label not in _RESERVED_LABELS


class PlatformCORSMiddleware(CORSMiddleware):
    """The platform's CORS policy, minus the project runtime's preflights.

    Starlette's ``CORSMiddleware`` answers every OPTIONS preflight itself, from
    the app-level ``ALLOWED_HOSTS``. Project endpoints have their own per-project
    origin list and their own OPTIONS route
    (``api/project_runtime.py:preflight``) — and that shortcut made the route
    unreachable, so a customer's browser app got ``400 Disallowed CORS origin``
    from the platform's policy on a hostname the platform does not own.

    Which is to say: every browser-based use of Projects was broken in
    production, and only in production. staging runs ``ALLOWED_HOSTS="*"``, which
    accepts any preflight and hid this through the entire staging campaign —
    twelve green tests across four identity providers, none of which could have
    caught it. Server-to-server callers were unaffected throughout: no Origin
    header means no preflight, which is exactly why every curl check passed.

    ONLY the preflight is delegated. The actual POST still goes through the
    global policy, which adds nothing for an origin it does not know and leaves
    the runtime's own ``Access-Control-Allow-Origin`` in place.
    """

    async def __call__(self, scope, receive, send):
        if (
            scope.get("type") == "http"
            and scope.get("method") == "OPTIONS"
            and (scope.get("path") or "").startswith(_PROJECT_PATH_PREFIXES)
            # A bare OPTIONS with no Access-Control-Request-Method is not a
            # preflight; leave those to the global policy rather than widening
            # this hole by one more request shape.
            and any(
                key == b"access-control-request-method"
                for key, _ in (scope.get("headers") or ())
            )
        ):
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


# Labels that belong to ModuleX itself and must keep serving the platform even
# though they sit under the same apex.
_RESERVED_LABELS = frozenset(
    {
        "api",
        "app",
        "www",
        "connect",
        "connect-staging",
        "staging",
        "admin",
        "docs",
        "auth",
        "cdn",
        "assets",
    }
)
