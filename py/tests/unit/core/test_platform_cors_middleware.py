"""The CORS shortcut that broke every browser call to a project, in prod only.

Starlette's ``CORSMiddleware`` answers preflights itself from the app-level
``ALLOWED_HOSTS``. Project endpoints have their own per-project origin list and
their own OPTIONS route, so that shortcut rejected exactly the origins Projects
exists to serve — `400 Disallowed CORS origin`, from the platform's policy, on a
hostname the platform does not own.

It could not be found on staging. staging runs ``ALLOWED_HOSTS="*"``, which
accepts any preflight; twelve green tests across four identity providers all
passed through a policy that would refuse them in production. Server-to-server
callers never saw it either — no Origin header means no preflight — which is why
every curl check was green as well.

These tests run the middleware directly over a stub app: what matters is which
side answers, and that question is decided before any route exists.
"""

from __future__ import annotations

import pytest

from app.core.project_host_middleware import PlatformCORSMiddleware

pytestmark = pytest.mark.unit

PLATFORM_ORIGIN = "https://app.modulex.example"
CUSTOMER_ORIGIN = "http://localhost:5173"


async def _run(path: str, method: str, headers: list[tuple[bytes, bytes]]):
    """Drive the middleware and report who answered.

    Returns (reached_app, status). `reached_app` True means the middleware
    delegated — which for a preflight is the whole point, because the route
    behind it is the one holding the customer's origin list.
    """
    reached = False
    # A status no CORS path ever produces, so "the app answered" and "the policy
    # answered" can never be confused for one another.
    STUB_STATUS = 299

    async def stub_app(scope, receive, send):
        nonlocal reached
        reached = True
        await send({"type": "http.response.start", "status": STUB_STATUS, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    status: list[int] = []
    out_headers: dict[bytes, bytes] = {}

    async def send(message):
        if message["type"] == "http.response.start":
            status.append(message["status"])
            out_headers.update(dict(message.get("headers") or []))

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    # Mirrors main.py: without allow_methods the Starlette default is GET only,
    # and every POST preflight would 400 for reasons unrelated to this middleware.
    mw = PlatformCORSMiddleware(
        stub_app,
        allow_origins=[PLATFORM_ORIGIN],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    await mw(
        {"type": "http", "method": method, "path": path, "headers": headers},
        receive,
        send,
    )
    return reached, (status[0] if status else None), out_headers


def _preflight(origin: str) -> list[tuple[bytes, bytes]]:
    return [
        (b"origin", origin.encode()),
        (b"access-control-request-method", b"POST"),
    ]


async def test_a_project_preflight_from_an_unknown_origin_is_delegated():
    """The case that was broken.

    `http://localhost:5173` is not in the platform's ALLOWED_HOSTS and never will
    be — it belongs to a customer. The platform policy must not get to refuse it;
    the project's own route decides.
    """
    reached, status, _h = await _run("/api/v1/ask", "OPTIONS", _preflight(CUSTOMER_ORIGIN))
    assert reached, (
        "the platform's CORS policy answered a project preflight — this is the "
        "defect: it rejects every customer origin, and no route behind it runs"
    )
    assert status == 299, "the app answered, not the policy"


async def test_a_platform_preflight_from_an_unknown_origin_is_still_refused():
    """The half that must NOT change.

    Widening the platform's own CORS is what incident §7 was about. Only
    /api/v1/* is delegated.
    """
    reached, status, _h = await _run("/projects", "OPTIONS", _preflight("https://evil.example"))
    assert not reached
    assert status == 400


async def test_a_platform_preflight_from_a_known_origin_still_works():
    reached, status, _h = await _run("/projects", "OPTIONS", _preflight(PLATFORM_ORIGIN))
    assert not reached
    assert status == 200


async def test_a_bare_OPTIONS_still_passes_through_the_global_policy():
    """Why the Access-Control-Request-Method gate earns its place.

    Mutation testing caught this: deleting the gate changed nothing observable,
    because a bare OPTIONS reaches the app either way — delegated, or passed
    through by the global policy. Status alone cannot tell those apart.

    The HEADERS can. Passed through, the global policy still decorates a request
    from an origin it DOES know; delegated, it never sees it and that header is
    lost. So the gate is not decoration: without it, every OPTIONS to /api/v1/*
    silently opts out of the platform's own CORS handling.
    """
    reached, status, headers = await _run(
        "/api/v1/ask", "OPTIONS", [(b"origin", PLATFORM_ORIGIN.encode())]
    )
    assert reached and status == 299
    assert headers.get(b"access-control-allow-origin") == PLATFORM_ORIGIN.encode(), (
        "the global policy did not decorate a non-preflight it should have seen — "
        "the bypass is catching more than preflights"
    )


async def test_the_real_call_is_not_delegated():
    """Only the preflight. A POST keeps the global behaviour, and the runtime
    adds its own Access-Control-Allow-Origin on top for origins the platform does
    not know."""
    reached, _s, _h = await _run(
        "/api/v1/ask", "POST", [(b"origin", CUSTOMER_ORIGIN.encode())]
    )
    assert reached, "a POST must reach the app regardless"


@pytest.mark.parametrize(
    "path,delegated",
    [
        ("/api/v1/ask", True),
        ("/api/v1/", True),
        ("/api/v1", False),      # not the prefix — no trailing slash, not a project path
        ("/api/v2/ask", False),
        ("/projects", False),
        ("/auth/me", False),
    ],
)
async def test_only_the_project_runtime_prefix_is_delegated(path, delegated):
    reached, _s, _h = await _run(path, "OPTIONS", _preflight(CUSTOMER_ORIGIN))
    assert reached is delegated
