"""
ModuleX API
"""
from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from starlette.exceptions import HTTPException as StarletteHTTPException
from .core.safe_logging import configure_logging
from contextlib import asynccontextmanager
from fastapi.responses import JSONResponse
import logging

from .core.config import settings
from .config import normalize_environment


class SecurityHeadersMiddleware:
    """Set response headers without buffering streaming responses."""

    _HEADERS = (
        (b"x-content-type-options", b"nosniff"),
        (b"x-frame-options", b"DENY"),
        (b"referrer-policy", b"no-referrer"),
        (b"cache-control", b"no-store"),
        (b"strict-transport-security", b"max-age=31536000; includeSubDomains"),
    )

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                present = {k.lower() for k, _ in headers}
                for name, value in self._HEADERS:
                    if name not in present:
                        headers.append((name, value))
            await send(message)

        await self.app(scope, receive, send_wrapper)
from .api import (
    auth, system, dashboard,
    organization, notifications, workflows, chats
)
# Agent gateway removed - migrated to LangChain @tool pattern
from .api import workflow_webhooks
from .api.system import run_startup_sequence
from .core.redis_client import redis_client
from .core.event_worker import init_event_worker
from .core.redis_subscriber import init_redis_subscriber

# Import credential system modules
from .api import integrations as integrations_api
from .api import credentials as credentials_api

# Import knowledge base module
from .api import knowledge as knowledge_api
from .api import files as files_api
from .api import storage as storage_api

# Import API keys module
from .api import api_keys as api_keys_api
from .api import mcp_gateway as mcp_gateway_api
from .api import mcp_servers as mcp_servers_api
from .api import mcp_serve as mcp_serve_api
from .api import mcp_workflow_candidates as mcp_workflow_candidates_api

# Import Projects module (org-admin control plane for externally-callable backends)
from .api import projects as projects_api
from .api import project_runtime as project_runtime_api

# Import schedules module
from .api import schedules as schedules_api

# Import workflow-runs module (durable run history — Track C)
from .api import workflow_runs as workflow_runs_api

# Import composer module
from .api import composer as composer_api
# Import assistant module (agentic standard chat — shares composer infra)
from .api import assistant as assistant_api


# Import system health-check module (API-key gated diagnostics)
from .api import health as health_api



# Import first-run onboarding module (per-user bootstrap eligibility + mutations)
from .api import onboarding as onboarding_api


@asynccontextmanager
async def lifespan(app: FastAPI):
    from .services.checkpointer_service import get_checkpointer, CheckpointerService
    from .core.database import engine

    configure_logging()
    settings.validate_security_settings()
    if not await redis_client.connect():
        raise RuntimeError("The local queue is unavailable")
    worker = init_event_worker(redis_client)
    subscriber = init_redis_subscriber(redis_client)
    try:
        await run_startup_sequence()
        await get_checkpointer(engine)
        await worker.start()
        await subscriber.start()
        from .workers.procrastinate_app import app as jobs
        from .services.storage.pending import upload_cleanup
        async with jobs.open_async(), upload_cleanup():
            yield
    finally:
        await subscriber.stop()
        await worker.stop()
        await CheckpointerService.cleanup()
        await redis_client.disconnect()
        await engine.dispose()


_is_prod = normalize_environment() == "production"
app = FastAPI(
    title="ModuleX",
    description="Simple tool authentication and execution server",
    version="0.1.2",
    docs_url=None if _is_prod else "/docs",
    redoc_url=None if _is_prod else "/redoc",
    openapi_url=None if _is_prod else "/openapi.json",
    lifespan=lifespan,
    redirect_slashes=False  # Prevent automatic redirects for trailing slashes
)

# CORS middleware. allow_origins now comes from the hardened, fail-closed ALLOWED_HOSTS (no more
# "*" in prod/staging — incident §7).
#
# PlatformCORSMiddleware, not CORSMiddleware: identical behaviour except that it
# declines to answer preflights for /api/v1/*, which are the project runtime's to
# answer from the CUSTOMER's origin list. See its docstring — the plain version
# broke every browser-based project call in production, and only in production.
from .core.project_host_middleware import PlatformCORSMiddleware  # noqa: E402

app.add_middleware(
    PlatformCORSMiddleware,
    allow_origins=settings.ALLOWED_HOSTS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],  # Allow response headers to be read by browser
)

# Baseline security response headers (cheap defense-in-depth — incident §17).
app.add_middleware(SecurityHeadersMiddleware)

# Project hostnames serve ONLY the project runtime. Without this, pointing
# {label}.modulex.example at the ingress would expose /auth/*, /admin/*, the
# unauthenticated endpoint map at / and (outside production) /docs on a
# customer-facing host, since every route is mounted on this one app and
from .core.project_host_middleware import ProjectHostMiddleware  # noqa: E402

app.add_middleware(ProjectHostMiddleware)


from fastapi.exceptions import RequestValidationError


@app.exception_handler(StarletteHTTPException)
async def safe_http_error(request: Request, exc: StarletteHTTPException):
    # Several providers include request URLs, SQL parameters or tokens in exception details.
    if exc.status_code >= 500:
        return JSONResponse(status_code=exc.status_code, content={"detail": "The operation failed."})
    return await http_exception_handler(request, exc)


@app.exception_handler(RequestValidationError)
async def invalid_input(request: Request, exc: RequestValidationError):
    # Validation errors can include the entire request, including passwords.
    return JSONResponse(status_code=422, content={"detail": "Check the supplied fields."})


# --- Global Exception Handler ---
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """
    Catch-all exception handler to log unhandled errors.
    """
    logging.error("Unhandled request error (%s)", type(exc).__name__)

    # Return a generic server error response
    return JSONResponse(
        status_code=500,
        content={"detail": "An unexpected internal server error occurred."},
    )


from .core.limit_errors import LimitExceeded, limit_exceeded_handler  # noqa: E402

app.add_exception_handler(LimitExceeded, limit_exceeded_handler)


# --- Uncompilable workflow ---
# A record that cannot run is the author's problem to fix, not a server fault, so it must not reach
# the catch-all above and be reported as a 500 with no detail. Registered centrally because every
# run surface raises it — the run endpoint, resume, the scheduler, the MCP gateway and a project's
# runtime — and each one previously surfaced a raw Pydantic location instead.
from .services.workflow_compile import WorkflowNotRunnable  # noqa: E402


@app.exception_handler(WorkflowNotRunnable)
async def workflow_not_runnable_handler(request: Request, exc: WorkflowNotRunnable):
    logging.info("Refused to run an uncompilable workflow at %s: %s", request.url, exc.summary())
    return JSONResponse(status_code=422, content=exc.as_dict())


# Include routers
from .api import local_auth, installation
app.include_router(installation.router)
app.include_router(local_auth.router)
app.include_router(auth.router)
app.include_router(system.router)
app.include_router(dashboard.router)
app.include_router(organization.router)
# Public, unauthenticated ingress. Mounted beside the other webhook router for
# the same reason: it authenticates by token in the path, not by a session.
app.include_router(workflow_webhooks.router)
# The authenticated half — reading a webhook URL and rotating it. Mounted separately so an
# auth dependency can never be dropped by sharing a prefix with the public ingress above.
app.include_router(workflow_webhooks.management_router)
app.include_router(notifications.router)

# Workflow engine router
app.include_router(workflows.router)

# Chat history router
app.include_router(chats.router)

# Credential system routers
app.include_router(integrations_api.router)
app.include_router(credentials_api.router)

# Knowledge Base router
app.include_router(knowledge_api.router)

# Organization Files product (durable org-scoped file store + folder tree)
app.include_router(files_api.router)
app.include_router(storage_api.router)

# API Keys router (user API key management)
app.include_router(api_keys_api.router)
app.include_router(mcp_servers_api.router)
app.include_router(mcp_workflow_candidates_api.router)
app.include_router(mcp_serve_api.router)
app.include_router(mcp_serve_api.metadata_router)
app.include_router(mcp_gateway_api.router)
app.include_router(mcp_gateway_api.metadata_router)

# Projects: org-admin control plane, then the public per-project runtime. The
# runtime 404s unless the request Host resolves to a live project, so mounting
# it on the shared app does not expose /api/v1/* on the platform hostname.
app.include_router(projects_api.router)
app.include_router(project_runtime_api.router)

# Workflow Schedules router
app.include_router(schedules_api.router)

# Workflow Runs router (durable run history — Track C)
app.include_router(workflow_runs_api.router)

# Workflow Composer router
app.include_router(composer_api.router)

# Assistant router (agentic standard chat — /assistant/*)
app.include_router(assistant_api.router)

# User Requests router (Help & Support + integration requests).
# Mounted canonically under /requests; /support is a deprecated alias kept so
# the existing FE Help dialog keeps working until it migrates to /requests.

# System Health-check router (API-key gated diagnostics for CI/monitoring)
app.include_router(health_api.router)


# First-run onboarding (per-user; also mirrored into GET /auth/me)
app.include_router(onboarding_api.router)



@app.get("/")
async def index():
    return {"service": "ModuleX"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, access_log=False)
