"""Resolve an inbound request Host to the project that owns it.

This is the tenant boundary for external end-user traffic. The application does
not read the Host header anywhere else (``TrustedHostMiddleware`` is
deliberately absent — app/main.py), so per-project hostnames are net-new and
everything downstream trusts what this returns: organization, verifier, CORS
policy, and the endpoint namespace.

Because the resolved Host is the sole authority, hostnames are never recycled
across organizations (see app/models/project.py) and the cache below is
invalidated whenever a project's host or verifier configuration changes.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.project import Project, ProjectAuthVerifier
from app.services.projects.storage import storage_limits

# Short TTL: a control-plane change busts the cache explicitly, and this only
# bounds the window for changes made by another replica.
_CACHE_TTL_SECONDS = 30


@dataclass(frozen=True, slots=True)
class ResolvedHost:
    organization_id: uuid.UUID
    project_id: uuid.UUID
    project_slug: str
    auth_epoch: int
    allowed_origins: tuple[str, ...]
    is_custom_domain: bool
    # Parsed here rather than carried raw: the host cache already reads
    # `project.settings` once per TTL, and handing the runtime the raw blob would
    # invite every caller to re-parse it differently.
    project_storage_limit: int | None = None
    per_user_storage_limit: int = 0


class _HostCache:
    def __init__(self) -> None:
        self._entries: dict[str, tuple[float, Optional[ResolvedHost]]] = {}

    def get(self, host: str) -> tuple[bool, Optional[ResolvedHost]]:
        entry = self._entries.get(host)
        if entry is None:
            return False, None
        expires_at, value = entry
        if time.time() >= expires_at:
            self._entries.pop(host, None)
            return False, None
        return True, value

    def set(self, host: str, value: Optional[ResolvedHost]) -> None:
        self._entries[host] = (time.time() + _CACHE_TTL_SECONDS, value)

    def invalidate(self, host: Optional[str] = None) -> None:
        if host is None:
            self._entries.clear()
        else:
            self._entries.pop(host, None)


_cache = _HostCache()


def invalidate_host_cache(host: Optional[str] = None) -> None:
    """Bust the resolver cache after a control-plane change."""
    _cache.invalidate(host)


def normalize_host(raw_host: Optional[str]) -> str:
    """Lowercase, strip the port, strip a trailing dot."""
    if not raw_host:
        return ""
    host = raw_host.strip().lower()
    # IPv6 literals arrive bracketed; they can never be a project host.
    if host.startswith("["):
        return ""
    if ":" in host:
        host = host.split(":", 1)[0]
    return host.rstrip(".")


def split_project_subdomain(host: str) -> Optional[str]:
    """Return the project label when ``host`` sits under PROJECTS_BASE_DOMAIN."""
    apex = (settings.PROJECTS_BASE_DOMAIN or "").strip().strip(".").lower()
    if not apex or not host.endswith(f".{apex}"):
        return None
    label = host[: -(len(apex) + 1)]
    # Exactly one label: a.b.modulex.example is not a project host.
    if not label or "." in label:
        return None
    return label


async def resolve_host(db: AsyncSession, raw_host: Optional[str]) -> Optional[ResolvedHost]:
    """Map a Host header to a live project, or None.

    Returns None for anything unrecognized so the caller can 404 — the
    fail-closed house style. Never raises on an unknown host.
    """
    host = normalize_host(raw_host)
    if not host:
        return None

    cached, value = _cache.get(host)
    if cached:
        return value

    label = split_project_subdomain(host)
    conditions = (
        Project.subdomain_label == label
        if label is not None
        else Project.custom_domain == host
    )
    row = (
        await db.execute(
            select(Project, ProjectAuthVerifier)
            .join(
                ProjectAuthVerifier,
                (ProjectAuthVerifier.project_id == Project.id)
                & (ProjectAuthVerifier.organization_id == Project.organization_id),
            )
            .where(conditions, Project.deleted_at.is_(None))
            .limit(1)
        )
    ).first()

    if row is None:
        # Negative-cache too: an unknown host is the common case under scanning
        # traffic and must not become a database query per request.
        _cache.set(host, None)
        return None

    project, _verifier = row
    # A custom domain only routes once it is verified; before that the project is
    # reachable on its ModuleX subdomain only.
    is_custom = label is None
    if is_custom and project.custom_domain_status != "active":
        _cache.set(host, None)
        return None

    origins = tuple(
        str(origin)
        for origin in (project.settings or {}).get("allowed_origins", [])
        if isinstance(origin, str) and origin.strip()
    )
    project_storage_limit, per_user_storage_limit = storage_limits(project.settings)
    resolved = ResolvedHost(
        organization_id=project.organization_id,
        project_id=project.id,
        project_slug=project.slug,
        auth_epoch=project.auth_epoch,
        allowed_origins=origins,
        is_custom_domain=is_custom,
        project_storage_limit=project_storage_limit,
        per_user_storage_limit=per_user_storage_limit,
    )
    _cache.set(host, resolved)
    return resolved


def origin_allowed(resolved: ResolvedHost, origin: Optional[str]) -> bool:
    """Per-project CORS.

    The global ``ALLOWED_HOSTS`` origin list cannot express customer origins, and
    widening it re-opens the credentialed-wildcard hole from incident §7. A
    request with no Origin (server-to-server) is allowed; a browser request must
    match the project's configured list.
    """
    if not origin:
        return True
    candidate = origin.strip().rstrip("/")
    return any(candidate == allowed.strip().rstrip("/") for allowed in resolved.allowed_origins)
