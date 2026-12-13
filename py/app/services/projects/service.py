"""Organization-admin control plane for Projects.

Phase 1 scope: CRUD over projects, their auth verifier, their endpoints, and the
per-endpoint credential allowlist, plus the ``quota.projects`` entitlement gate.
Nothing here serves external end-user traffic — the runtime (host resolution,
JWT verification, rate limits, execution) lands in Phase 2.

Tenancy: every read filters ``organization_id`` explicitly. That predicate is the
ONLY tenant guard on reads (there is no RLS); the composite foreign keys declared
in app/models/project.py additionally make a cross-tenant WRITE unrepresentable.
"""

from __future__ import annotations

import re
import secrets
import uuid
from typing import Any, Iterable, Optional, Sequence

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.limit_errors import quota_denied
from app.core.concurrency import org_advisory_lock
from app.core.entitlements import (
    BLOCKED,
    METERED,
    interpret_limit,
    resolve_entitlement,
)
from app.models.credential import OrganizationIntegrationCredential
from app.models.project import (
    Project,
    ProjectAuthVerifier,
    ProjectEndpoint,
    ProjectEndpointCredential,
    ProjectExternalUser,
    ProjectRequestLog,
)
from app.models.workflow import Workflow
from app.models.workflow_deployment import WorkflowDeployment

# Mirrors ck_project_slug_format / ck_project_endpoint_name_format. Validated in
# Python so a bad value is a 400 with a useful message rather than a 500 from a
# CHECK violation.
_LABEL_PATTERN = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")

# A hostname, as an ALLOWLIST rather than a denylist. The old check rejected only
# "/" and " ", which was harmless for as long as nothing consumed the value in a
# shell — and then the custom-domain binding workflow started passing it to the
# Azure CLI and splitting a `|`-delimited queue on it. A boundary that was
# adequate for its original consumer is not adequate for its next one, and the
# cheap fix is to say what is allowed rather than to keep listing what is not.
# Labels may start with a digit (1.acme.com is legal), unlike our slugs.
_HOSTNAME_PATTERN = re.compile(
    r"^(?=.{4,253}$)"
    r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?"
    r"(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$"
)

# Random decimal suffix appended to a project's slug to build a globally unique
# DNS label (e.g. "myorganization" -> "myorganization2482385").
_SUBDOMAIN_SUFFIX_DIGITS = 7
_SUBDOMAIN_MAX_ATTEMPTS = 8
_MAX_DNS_LABEL = 63

_ENTITLEMENT_PROJECTS = "quota.projects"

# The log stores an outcome status, not an HTTP code. Operators triage by coarse
# class, so the two are mapped here rather than making the UI guess.
_STATUS_CLASSES: dict[str, tuple[str, ...]] = {
    "2xx": ("succeeded",),
    "4xx": ("rejected",),
    "5xx": ("failed", "timed_out", "indeterminate", "cancelled"),
    # In-flight. Filterable so an operator can isolate stuck requests.
    "pending": ("running",),
}


class ProjectServiceError(ValueError):
    """Expected control-plane rejection with a stable machine code."""

    def __init__(self, message: str, code: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


def merge_json_patch(existing: Optional[dict[str, Any]], patch: dict[str, Any]) -> dict:
    """Apply a patch to a stored JSONB object, TOP LEVEL ONLY.

    An omitted key is left untouched; a key sent as null is removed. The
    shallowness is a contract rather than an omission: the admin UI drops an
    integration's pinned arguments by sending `pinned_arguments` without it, so a
    deep merge would preserve the omitted key and un-ticking a credential would
    silently stop working — no error, just a scope outliving the grant it came
    from.

    A real function, not a pattern repeated at each call site, because the tests
    that guard this behaviour previously reimplemented it: mutating the service
    changed nothing they could see, and a deep-merge mutation passed clean.
    """
    merged = dict(existing or {})
    for key, value in patch.items():
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value
    return merged


def _validate_project_settings(settings: Optional[dict[str, Any]]) -> None:
    """Reject project settings the runtime would later have to guess about.

    ``settings`` is free-form JSONB, which is convenient right up to the moment a
    limit is stored under a misspelled key — at which point it reads as
    configured and enforces nothing.
    """
    if not settings:
        return
    from app.services.projects.storage import (
        ProjectStorageSettingsError,
        validate_storage_settings,
    )

    try:
        validate_storage_settings(settings)
    except ProjectStorageSettingsError as exc:
        raise ProjectServiceError(str(exc), code="invalid_storage_settings") from exc


def _validate_assistant_config(config: Optional[dict[str, Any]]) -> None:
    """Reject an assistant config that the runtime would refuse later.

    ``assistant_config`` is stored as free-form JSONB, which is convenient until
    a bad value only surfaces when a real external end-user calls the endpoint —
    the admin never sees the failure and the end-user cannot explain it. Checked
    here so a save fails while the person who can fix it is still looking.
    """
    if not config:
        return
    from app.services.projects.assistant import (
        PinnedArgumentError,
        validate_pinned_arguments_config,
    )

    try:
        validate_pinned_arguments_config(config.get("pinned_arguments"))
    except PinnedArgumentError as exc:
        raise ProjectServiceError(str(exc), code="invalid_pinned_arguments") from exc


def _validate_label(value: str, *, field: str, max_length: int) -> str:
    normalized = (value or "").strip().lower()
    if not _LABEL_PATTERN.match(normalized) or not (2 <= len(normalized) <= max_length):
        raise ProjectServiceError(
            f"{field} must be 2-{max_length} characters, lowercase letters, digits and "
            "single hyphens, starting with a letter",
            code=f"invalid_{field}",
        )
    return normalized


class ProjectService:
    """Organization-scoped Projects control plane."""

    def __init__(self, db: AsyncSession):
        self.db = db

    # ---------------------------------------------------------------- quota

    async def _resolve_project_quota(self, organization_id: uuid.UUID) -> Optional[int]:
        """Return the org's project cap, or None for unlimited.

        Raises LimitExceeded(403) when the plan explicitly blocks projects (0).
        A key that is ABSENT means the feature is not metered for that plan and
        the gate is a no-op — distinct from `null`, which means unlimited.
        """
        from app.services.workspace_policy import workspace_policy

        bundle = workspace_policy()
        state = interpret_limit(bundle, _ENTITLEMENT_PROJECTS)
        if state == BLOCKED:
            raise quota_denied(key="projects", current=None, limit=0)
        if state != METERED:
            # UNLIMITED (null) or NOT_METERED (absent) → no cap to enforce.
            return None
        return int(resolve_entitlement(bundle, _ENTITLEMENT_PROJECTS))

    async def _assert_project_capacity(self, organization_id: uuid.UUID) -> None:
        """Fresh in-transaction COUNT against the plan cap.

        MUST be called inside ``org_advisory_lock`` so two concurrent creates
        cannot both read count == cap - 1 and both insert.
        """
        limit = await self._resolve_project_quota(organization_id)
        if limit is None:
            return
        current = (
            await self.db.execute(
                select(func.count(Project.id)).where(
                    Project.organization_id == organization_id,
                    Project.deleted_at.is_(None),
                )
            )
        ).scalar() or 0
        if current >= limit:
            raise quota_denied(key="projects", current=float(current), limit=float(limit))

    # ------------------------------------------------------------ subdomain

    async def _mint_subdomain_label(self, slug: str) -> str:
        """Build a globally unique DNS label from the slug plus a random suffix.

        Hostnames are tombstoned (a full, non-partial unique index), so this must
        also avoid labels held by soft-deleted projects — hence the existence
        check ignores ``deleted_at``.
        """
        base = slug[: _MAX_DNS_LABEL - _SUBDOMAIN_SUFFIX_DIGITS].rstrip("-")
        for _ in range(_SUBDOMAIN_MAX_ATTEMPTS):
            suffix = "".join(
                secrets.choice("0123456789") for _ in range(_SUBDOMAIN_SUFFIX_DIGITS)
            )
            candidate = f"{base}{suffix}"
            taken = (
                await self.db.execute(
                    select(Project.id).where(Project.subdomain_label == candidate).limit(1)
                )
            ).scalar_one_or_none()
            if taken is None:
                return candidate
        raise ProjectServiceError(
            "Could not allocate a unique subdomain; please retry",
            code="subdomain_allocation_failed",
            status_code=503,
        )

    # -------------------------------------------------------------- reads

    async def count_endpoints(
        self, *, organization_id: uuid.UUID, project_id: uuid.UUID
    ) -> int:
        return int(
            (
                await self.db.execute(
                    select(func.count(ProjectEndpoint.id)).where(
                        ProjectEndpoint.organization_id == organization_id,
                        ProjectEndpoint.project_id == project_id,
                        ProjectEndpoint.deleted_at.is_(None),
                    )
                )
            ).scalar()
            or 0
        )

    async def get_project(
        self, *, organization_id: uuid.UUID, project_id: uuid.UUID
    ) -> Project:
        project = (
            await self.db.execute(
                select(Project).where(
                    Project.id == project_id,
                    Project.organization_id == organization_id,
                    Project.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if project is None:
            raise ProjectServiceError("Project not found", code="not_found", status_code=404)
        return project

    async def list_projects(
        self, *, organization_id: uuid.UUID
    ) -> Sequence[tuple[Project, int]]:
        """Projects plus their live endpoint counts.

        Counted in the same statement rather than left to the caller: the list
        view needs the badge, and a per-project follow-up query is an N+1 the
        UI would have to cap.
        """
        endpoint_count = (
            select(
                ProjectEndpoint.project_id.label("project_id"),
                func.count(ProjectEndpoint.id).label("endpoint_count"),
            )
            .where(
                ProjectEndpoint.organization_id == organization_id,
                ProjectEndpoint.deleted_at.is_(None),
            )
            .group_by(ProjectEndpoint.project_id)
            .subquery()
        )
        result = await self.db.execute(
            select(Project, func.coalesce(endpoint_count.c.endpoint_count, 0))
            .outerjoin(endpoint_count, endpoint_count.c.project_id == Project.id)
            .where(
                Project.organization_id == organization_id,
                Project.deleted_at.is_(None),
            )
            .order_by(Project.created_at.desc())
        )
        return [(project, int(count or 0)) for project, count in result.all()]

    async def get_verifier(
        self, *, organization_id: uuid.UUID, project_id: uuid.UUID
    ) -> Optional[ProjectAuthVerifier]:
        return (
            await self.db.execute(
                select(ProjectAuthVerifier).where(
                    ProjectAuthVerifier.project_id == project_id,
                    ProjectAuthVerifier.organization_id == organization_id,
                )
            )
        ).scalar_one_or_none()

    async def list_endpoints(
        self, *, organization_id: uuid.UUID, project_id: uuid.UUID
    ) -> Sequence[ProjectEndpoint]:
        await self.get_project(organization_id=organization_id, project_id=project_id)
        result = await self.db.execute(
            select(ProjectEndpoint)
            .where(
                ProjectEndpoint.organization_id == organization_id,
                ProjectEndpoint.project_id == project_id,
                ProjectEndpoint.deleted_at.is_(None),
            )
            .order_by(ProjectEndpoint.created_at.desc())
        )
        return result.scalars().all()

    async def get_endpoint(
        self,
        *,
        organization_id: uuid.UUID,
        project_id: uuid.UUID,
        endpoint_id: uuid.UUID,
    ) -> ProjectEndpoint:
        endpoint = (
            await self.db.execute(
                select(ProjectEndpoint).where(
                    ProjectEndpoint.id == endpoint_id,
                    ProjectEndpoint.project_id == project_id,
                    ProjectEndpoint.organization_id == organization_id,
                    ProjectEndpoint.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if endpoint is None:
            raise ProjectServiceError("Endpoint not found", code="not_found", status_code=404)
        return endpoint

    async def list_external_users(
        self,
        *,
        organization_id: uuid.UUID,
        project_id: uuid.UUID,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[Sequence[ProjectExternalUser], int]:
        """The Authentication tab. Most recently seen first, with a total.

        Returns a total like ``list_request_logs`` does: the endpoint takes
        limit/offset, so without one a caller can page but can never tell whether
        it has reached the end.
        """
        await self.get_project(organization_id=organization_id, project_id=project_id)
        conditions = (
            ProjectExternalUser.organization_id == organization_id,
            ProjectExternalUser.project_id == project_id,
        )
        total = int(
            (
                await self.db.execute(
                    select(func.count(ProjectExternalUser.id)).where(*conditions)
                )
            ).scalar()
            or 0
        )
        result = await self.db.execute(
            select(ProjectExternalUser)
            .where(*conditions)
            .order_by(ProjectExternalUser.last_seen_at.desc())
            .limit(min(max(limit, 1), 200))
            .offset(max(offset, 0))
        )
        return result.scalars().all(), total

    async def get_deployment_summary(
        self, *, organization_id: uuid.UUID, deployment_id: uuid.UUID
    ) -> Optional[tuple[str, str]]:
        """(name, version) of a deployment, org-scoped. Labels the schema preview."""
        return (
            await self.db.execute(
                select(WorkflowDeployment.name, WorkflowDeployment.version).where(
                    WorkflowDeployment.id == deployment_id,
                    WorkflowDeployment.organization_id == organization_id,
                )
            )
        ).first()

    async def list_request_logs(
        self,
        *,
        organization_id: uuid.UUID,
        project_id: uuid.UUID,
        endpoint_id: Optional[uuid.UUID] = None,
        external_user_id: Optional[uuid.UUID] = None,
        status_class: Optional[str] = None,
        since: Optional[Any] = None,
        until: Optional[Any] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[Sequence[Any], int]:
        """The Logs tab. Newest first, with a total for pagination.

        ``status_class`` is a coarse 2xx/4xx/5xx bucket rather than an exact
        code, matching how an operator actually triages. The log stores an
        outcome status, not an HTTP code, so the mapping lives here.
        """
        await self.get_project(organization_id=organization_id, project_id=project_id)

        conditions = [
            ProjectRequestLog.organization_id == organization_id,
            ProjectRequestLog.project_id == project_id,
        ]
        if endpoint_id is not None:
            conditions.append(ProjectRequestLog.endpoint_id == endpoint_id)
        if external_user_id is not None:
            conditions.append(ProjectRequestLog.external_user_id == external_user_id)
        if since is not None:
            conditions.append(ProjectRequestLog.created_at >= since)
        if until is not None:
            conditions.append(ProjectRequestLog.created_at <= until)
        if status_class:
            bucket = _STATUS_CLASSES.get(status_class)
            if bucket is None:
                raise ProjectServiceError(
                    "status_class must be one of 2xx, 4xx, 5xx, pending",
                    code="invalid_status_class",
                )
            conditions.append(ProjectRequestLog.status.in_(bucket))

        total = int(
            (
                await self.db.execute(
                    select(func.count(ProjectRequestLog.id)).where(*conditions)
                )
            ).scalar()
            or 0
        )
        rows = (
            await self.db.execute(
                select(ProjectRequestLog, ProjectEndpoint.name, ProjectExternalUser.subject)
                .outerjoin(
                    ProjectEndpoint, ProjectEndpoint.id == ProjectRequestLog.endpoint_id
                )
                .outerjoin(
                    ProjectExternalUser,
                    ProjectExternalUser.id == ProjectRequestLog.external_user_id,
                )
                .where(*conditions)
                .order_by(ProjectRequestLog.created_at.desc())
                .limit(min(max(limit, 1), 200))
                .offset(max(offset, 0))
            )
        ).all()
        return rows, total

    async def list_endpoint_credentials(
        self,
        *,
        organization_id: uuid.UUID,
        project_id: uuid.UUID,
        endpoint_id: uuid.UUID,
    ) -> Sequence[ProjectEndpointCredential]:
        await self.get_endpoint(
            organization_id=organization_id, project_id=project_id, endpoint_id=endpoint_id
        )
        result = await self.db.execute(
            select(ProjectEndpointCredential)
            .where(
                ProjectEndpointCredential.organization_id == organization_id,
                ProjectEndpointCredential.project_id == project_id,
                ProjectEndpointCredential.endpoint_id == endpoint_id,
            )
            .order_by(ProjectEndpointCredential.created_at.asc())
        )
        return result.scalars().all()

    # ------------------------------------------------------------- writes

    async def create_project(
        self,
        *,
        organization_id: uuid.UUID,
        actor_user_id: uuid.UUID,
        slug: str,
        name: str,
        verifier_provider: str,
        issuer: str,
        jwks_uri: str,
        description: Optional[str] = None,
        audience: Optional[str] = None,
        aud_policy: str = "required",
        algorithms: Optional[Iterable[str]] = None,
        leeway_seconds: int = 60,
        logo_file_id: Optional[uuid.UUID] = None,
        settings_payload: Optional[dict[str, Any]] = None,
    ) -> tuple[Project, ProjectAuthVerifier]:
        normalized_slug = _validate_label(slug, field="slug", max_length=64)
        _validate_project_settings(settings_payload)

        # Quota + insert under one per-org advisory lock so concurrent creates
        # cannot both pass a stale COUNT (the documented org_advisory_lock contract).
        async with org_advisory_lock(self.db, organization_id):
            await self._assert_project_capacity(organization_id)

            duplicate = (
                await self.db.execute(
                    select(Project.id).where(
                        Project.organization_id == organization_id,
                        func.lower(Project.slug) == normalized_slug,
                        Project.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if duplicate is not None:
                raise ProjectServiceError(
                    f"A project with slug '{normalized_slug}' already exists",
                    code="slug_conflict",
                    status_code=409,
                )

            subdomain_label = await self._mint_subdomain_label(normalized_slug)

            project = Project(
                organization_id=organization_id,
                created_by_user_id=actor_user_id,
                slug=normalized_slug,
                name=name.strip(),
                description=description,
                logo_file_id=logo_file_id,
                subdomain_label=subdomain_label,
                custom_domain=None,
                custom_domain_status="none",
                verifier_provider=verifier_provider,
                settings=settings_payload or {},
            )
            self.db.add(project)
            await self.db.flush()

            verifier = self._build_verifier(
                organization_id=organization_id,
                project_id=project.id,
                provider=verifier_provider,
                issuer=issuer,
                jwks_uri=jwks_uri,
                audience=audience,
                aud_policy=aud_policy,
                algorithms=algorithms,
                leeway_seconds=leeway_seconds,
            )
            self.db.add(verifier)

            try:
                await self.db.flush()
            except IntegrityError as exc:
                await self.db.rollback()
                raise ProjectServiceError(
                    "Project could not be created (slug or hostname already in use)",
                    code="conflict",
                    status_code=409,
                ) from exc

        await self.db.commit()
        await self.db.refresh(project)
        await self.db.refresh(verifier)
        return project, verifier

    @staticmethod
    def _check_offline_key(uri, audience, policy, algorithms):
        from .local_key import public_key

        if not (audience or "").strip() or policy != "required" or algorithms != ["ES256"]:
            raise ProjectServiceError(
                "Local keys require ES256 and a project-specific audience", code="invalid_algorithms"
            )
        try:
            public_key(uri)
        except ValueError:
            raise ProjectServiceError("Enter a local public key URI", code="invalid_jwks_uri") from None

    def _build_verifier(
        self,
        *,
        organization_id: uuid.UUID,
        project_id: uuid.UUID,
        provider: str,
        issuer: str,
        jwks_uri: str,
        audience: Optional[str],
        aud_policy: str,
        algorithms: Optional[Iterable[str]],
        leeway_seconds: int,
    ) -> ProjectAuthVerifier:
        issuer_value = (issuer or "").strip().rstrip("/")
        jwks_value = (jwks_uri or "").strip()
        if not issuer_value.startswith("https://"):
            raise ProjectServiceError(
                "Verifier issuer must be an https:// URL", code="invalid_issuer"
            )
        if provider != "local" and not jwks_value.startswith("https://"):
            raise ProjectServiceError(
                "Verifier JWKS URI must be an https:// URL", code="invalid_jwks_uri"
            )
        algorithm_list = [a.strip().upper() for a in (algorithms or ["RS256"]) if a and a.strip()]
        if not algorithm_list:
            raise ProjectServiceError(
                "At least one signing algorithm is required", code="invalid_algorithms"
            )
        if provider == "local":
            self._check_offline_key(jwks_value, audience, aud_policy, algorithm_list)
        return ProjectAuthVerifier(
            organization_id=organization_id,
            project_id=project_id,
            provider=provider,
            issuer=issuer_value,
            jwks_uri=jwks_value,
            audience=(audience or None),
            aud_policy=aud_policy,
            algorithms=algorithm_list,
            leeway_seconds=leeway_seconds,
        )

    async def update_project(
        self,
        *,
        organization_id: uuid.UUID,
        project_id: uuid.UUID,
        name: Optional[str] = None,
        description: Optional[str] = None,
        logo_file_id: Optional[uuid.UUID] = None,
        custom_domain: Optional[str] = None,
        clear_custom_domain: bool = False,
        settings_payload: Optional[dict[str, Any]] = None,
    ) -> Project:
        project = await self.get_project(
            organization_id=organization_id, project_id=project_id
        )
        if name is not None:
            project.name = name.strip()
        if description is not None:
            project.description = description
        if logo_file_id is not None:
            project.logo_file_id = logo_file_id
        if settings_payload is not None:
            # MERGE, not replace — same reasoning as assistant_config. Replacing
            # meant a UI that added one setting wiped every other: adding a
            # storage limit would have silently dropped allowed_origins, and a
            # project with no allowed origins answers nothing at all from a
            # browser, with no error the admin could see. A key is removed by
            # sending it as null.
            merged_settings = merge_json_patch(project.settings, settings_payload)
            _validate_project_settings(merged_settings)
            # Reassigned, not mutated: SQLAlchemy does not track in-place edits
            # to a plain JSONB column.
            project.settings = merged_settings
        if clear_custom_domain:
            # Explicitly releasing the hostname is the ONLY way it is freed;
            # deleting a project deliberately keeps it tombstoned.
            project.custom_domain = None
            project.custom_domain_status = "none"
        elif custom_domain is not None:
            normalized = custom_domain.strip().lower().rstrip(".")
            if not _HOSTNAME_PATTERN.match(normalized):
                raise ProjectServiceError(
                    "Custom domain must be a bare hostname such as api.example.com — "
                    "letters, digits, hyphens and dots only, with no scheme or path",
                    code="invalid_custom_domain",
                )
            project.custom_domain = normalized
            project.custom_domain_status = "pending"
        project.version += 1

        try:
            await self.db.commit()
        except IntegrityError as exc:
            await self.db.rollback()
            raise ProjectServiceError(
                "That custom domain is already claimed",
                code="custom_domain_conflict",
                status_code=409,
            ) from exc
        await self.db.refresh(project)
        return project

    async def update_verifier(
        self,
        *,
        organization_id: uuid.UUID,
        project_id: uuid.UUID,
        issuer: Optional[str] = None,
        jwks_uri: Optional[str] = None,
        audience: Optional[str] = None,
        aud_policy: Optional[str] = None,
        algorithms: Optional[Iterable[str]] = None,
        leeway_seconds: Optional[int] = None,
    ) -> ProjectAuthVerifier:
        project = await self.get_project(
            organization_id=organization_id, project_id=project_id
        )
        verifier = await self.get_verifier(
            organization_id=organization_id, project_id=project_id
        )
        if verifier is None:
            raise ProjectServiceError(
                "Project has no auth verifier", code="not_found", status_code=404
            )

        if issuer is not None:
            value = issuer.strip().rstrip("/")
            if not value.startswith("https://"):
                raise ProjectServiceError(
                    "Verifier issuer must be an https:// URL", code="invalid_issuer"
                )
            verifier.issuer = value
        if jwks_uri is not None:
            value = jwks_uri.strip()
            if verifier.provider != "local" and not value.startswith("https://"):
                raise ProjectServiceError(
                    "Verifier JWKS URI must be an https:// URL", code="invalid_jwks_uri"
                )
            verifier.jwks_uri = value
        if audience is not None:
            verifier.audience = audience or None
        if aud_policy is not None:
            verifier.aud_policy = aud_policy
        if algorithms is not None:
            algorithm_list = [a.strip().upper() for a in algorithms if a and a.strip()]
            if not algorithm_list:
                raise ProjectServiceError(
                    "At least one signing algorithm is required", code="invalid_algorithms"
                )
            verifier.algorithms = algorithm_list
        if leeway_seconds is not None:
            verifier.leeway_seconds = leeway_seconds

        if verifier.provider == "local":
            self._check_offline_key(
                verifier.jwks_uri, verifier.audience, verifier.aud_policy, verifier.algorithms
            )

        # Any verifier change invalidates external sessions minted under the old
        # configuration; the runtime re-checks auth_epoch on every request.
        project.auth_epoch += 1
        project.version += 1
        await self.db.commit()
        await self.db.refresh(verifier)
        return verifier

    async def delete_project(
        self, *, organization_id: uuid.UUID, project_id: uuid.UUID, actor_user_id: uuid.UUID
    ) -> None:
        project = await self.get_project(
            organization_id=organization_id, project_id=project_id
        )
        # Load the endpoints BEFORE stamping the project. Any SELECT issued after
        # that assignment autoflushes it, and the endpoint lookup re-checks
        # `deleted_at IS NULL` on the project — which would then miss and 404 on
        # the project we are in the middle of deleting.
        endpoints = await self.list_endpoints(
            organization_id=organization_id, project_id=project_id
        )
        now = func.now()
        project.deleted_at = now
        project.deleted_by_user_id = actor_user_id
        # Endpoints are soft-deleted alongside so their names free up for reuse
        # and no runtime lookup can resolve them.
        for endpoint in endpoints:
            endpoint.deleted_at = now
        await self.db.commit()

    async def create_endpoint(
        self,
        *,
        organization_id: uuid.UUID,
        project_id: uuid.UUID,
        name: str,
        kind: str,
        workflow_id: Optional[uuid.UUID] = None,
        binding_mode: Optional[str] = None,
        pinned_deployment_id: Optional[uuid.UUID] = None,
        assistant_config: Optional[dict[str, Any]] = None,
        timeout_seconds: int = 180,
    ) -> ProjectEndpoint:
        await self.get_project(organization_id=organization_id, project_id=project_id)
        normalized_name = _validate_label(name, field="name", max_length=64)

        if kind == "workflow":
            binding_mode, pinned_deployment_id = await self.validate_workflow_binding(
                organization_id=organization_id,
                workflow_id=workflow_id,
                binding_mode=binding_mode,
                pinned_deployment_id=pinned_deployment_id,
            )
        elif kind == "assistant":
            workflow_id = None
            binding_mode = None
            pinned_deployment_id = None
            _validate_assistant_config(assistant_config)
        else:
            raise ProjectServiceError(
                "kind must be 'workflow' or 'assistant'", code="invalid_kind"
            )

        duplicate = (
            await self.db.execute(
                select(ProjectEndpoint.id).where(
                    ProjectEndpoint.project_id == project_id,
                    func.lower(ProjectEndpoint.name) == normalized_name,
                    ProjectEndpoint.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if duplicate is not None:
            raise ProjectServiceError(
                f"An endpoint named '{normalized_name}' already exists in this project",
                code="endpoint_name_conflict",
                status_code=409,
            )

        endpoint = ProjectEndpoint(
            organization_id=organization_id,
            project_id=project_id,
            name=normalized_name,
            kind=kind,
            workflow_id=workflow_id,
            binding_mode=binding_mode,
            pinned_deployment_id=pinned_deployment_id,
            assistant_config=assistant_config,
            timeout_seconds=timeout_seconds,
        )
        self.db.add(endpoint)
        try:
            await self.db.commit()
        except IntegrityError as exc:
            await self.db.rollback()
            raise ProjectServiceError(
                "Endpoint could not be created", code="conflict", status_code=409
            ) from exc
        await self.db.refresh(endpoint)
        return endpoint

    async def update_endpoint(
        self,
        *,
        organization_id: uuid.UUID,
        project_id: uuid.UUID,
        endpoint_id: uuid.UUID,
        binding_mode: Optional[str] = None,
        pinned_deployment_id: Optional[uuid.UUID] = None,
        assistant_config: Optional[dict[str, Any]] = None,
        timeout_seconds: Optional[int] = None,
        is_enabled: Optional[bool] = None,
    ) -> ProjectEndpoint:
        endpoint = await self.get_endpoint(
            organization_id=organization_id, project_id=project_id, endpoint_id=endpoint_id
        )
        if binding_mode is not None:
            if endpoint.kind != "workflow":
                raise ProjectServiceError(
                    "binding_mode applies only to workflow endpoints",
                    code="invalid_binding_mode",
                )
            if binding_mode == "pinned":
                if pinned_deployment_id is None:
                    raise ProjectServiceError(
                        "binding_mode 'pinned' requires pinned_deployment_id",
                        code="deployment_required",
                    )
                await self._assert_deployment_matches(
                    organization_id, endpoint.workflow_id, pinned_deployment_id
                )
                endpoint.binding_mode = "pinned"
                endpoint.pinned_deployment_id = pinned_deployment_id
            elif binding_mode == "live":
                endpoint.binding_mode = "live"
                endpoint.pinned_deployment_id = None
            else:
                raise ProjectServiceError(
                    "binding_mode must be 'pinned' or 'live'", code="invalid_binding_mode"
                )
        if assistant_config is not None:
            if endpoint.kind != "assistant":
                raise ProjectServiceError(
                    "assistant_config applies only to assistant endpoints",
                    code="invalid_assistant_config",
                )
            # MERGE, not replace. Replacing meant every writer had to know every
            # key that would ever exist, and getting it wrong destroyed data with
            # no error anywhere: the admin UI rebuilt the object from two fields
            # and silently dropped max_iterations on every edit. A key is removed
            # by sending it as null, which is explicit and cannot happen by
            # omission.
            merged = merge_json_patch(endpoint.assistant_config, assistant_config)
            # The MERGED result is what gets stored, so it is what must be valid —
            # a patch can be individually fine and still combine into nonsense.
            _validate_assistant_config(merged)
            # Reassigned rather than mutated: SQLAlchemy does not track in-place
            # changes to a plain JSONB dict, so an in-place edit would not persist.
            endpoint.assistant_config = merged
        if timeout_seconds is not None:
            endpoint.timeout_seconds = timeout_seconds
        if is_enabled is not None:
            endpoint.is_enabled = is_enabled

        await self.db.commit()
        await self.db.refresh(endpoint)
        return endpoint

    async def delete_endpoint(
        self,
        *,
        organization_id: uuid.UUID,
        project_id: uuid.UUID,
        endpoint_id: uuid.UUID,
    ) -> None:
        endpoint = await self.get_endpoint(
            organization_id=organization_id, project_id=project_id, endpoint_id=endpoint_id
        )
        endpoint.deleted_at = func.now()
        await self.db.commit()

    async def list_project_files(
        self,
        *,
        organization_id: uuid.UUID,
        project_id: uuid.UUID,
        external_user_id: Optional[uuid.UUID] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list, int]:
        """Files stored BY this project's external end-users, for the admin.

        Read-only on purpose. The organization owns the bytes, but these are its
        customers' documents: an admin who can browse them is reasonable, one who
        can silently edit them is a surprise nobody agreed to.

        Scoped on the project columns, never on a folder, for the same reason the
        writes are — folders are ON DELETE SET NULL and a deleted parent would
        widen this query without anyone touching it.
        """
        from app.models.organization_file import OrganizationFile

        await self.get_project(organization_id=organization_id, project_id=project_id)

        conditions = [
            OrganizationFile.organization_id == organization_id,
            OrganizationFile.project_id == project_id,
            OrganizationFile.deleted_at.is_(None),
        ]
        if external_user_id is not None:
            conditions.append(
                OrganizationFile.project_external_user_id == external_user_id
            )

        total = (
            await self.db.execute(
                select(func.count()).select_from(OrganizationFile).where(*conditions)
            )
        ).scalar_one()
        rows = (
            (
                await self.db.execute(
                    select(OrganizationFile)
                    .where(*conditions)
                    .order_by(OrganizationFile.updated_at.desc())
                    .limit(limit)
                    .offset(offset)
                )
            )
            .scalars()
            .all()
        )
        return list(rows), int(total or 0)

    async def attach_credential(
        self,
        *,
        organization_id: uuid.UUID,
        project_id: uuid.UUID,
        endpoint_id: uuid.UUID,
        credential_id: uuid.UUID,
        actor_user_id: uuid.UUID,
    ) -> ProjectEndpointCredential:
        endpoint = await self.get_endpoint(
            organization_id=organization_id, project_id=project_id, endpoint_id=endpoint_id
        )
        if endpoint.kind != "assistant":
            raise ProjectServiceError(
                "Credentials can only be granted to assistant endpoints",
                code="invalid_endpoint_kind",
            )

        # project_endpoint_credentials.credential_id is a SINGLE-column FK (the
        # target is globally unique but not org-composite), so the database
        # cannot tenant-check it. This is that missing guard.
        owned = (
            await self.db.execute(
                select(
                    OrganizationIntegrationCredential.credential_id,
                    OrganizationIntegrationCredential.integration_name,
                ).where(
                    OrganizationIntegrationCredential.credential_id == credential_id,
                    OrganizationIntegrationCredential.organization_id == organization_id,
                )
            )
        ).first()
        if owned is None:
            raise ProjectServiceError(
                "Credential not found in this organization",
                code="credential_not_found",
                status_code=404,
            )
        integration_name = owned[1]

        # One credential per integration, per endpoint. The runtime maps
        # integration -> credential and can only carry one, so a second grant for
        # the same integration meant one of the two was silently ignored — and
        # which one won depended on row order, so it was not even deterministic.
        # That is the dangerous shape exactly: an organization keeping a
        # customer-facing key and an internal key for the same integration could
        # not tell which one its end-users were spending.
        clash = (
            await self.db.execute(
                select(ProjectEndpointCredential.id)
                .join(
                    OrganizationIntegrationCredential,
                    OrganizationIntegrationCredential.credential_id
                    == ProjectEndpointCredential.credential_id,
                )
                .where(
                    ProjectEndpointCredential.endpoint_id == endpoint_id,
                    ProjectEndpointCredential.organization_id == organization_id,
                    OrganizationIntegrationCredential.organization_id == organization_id,
                    OrganizationIntegrationCredential.integration_name == integration_name,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if clash is not None:
            raise ProjectServiceError(
                f"This endpoint already grants a credential for '{integration_name}'. "
                "Detach that one first — an endpoint resolves exactly one credential "
                "per integration.",
                code="duplicate_integration_credential",
                status_code=409,
            )

        grant = ProjectEndpointCredential(
            organization_id=organization_id,
            project_id=project_id,
            endpoint_id=endpoint_id,
            credential_id=credential_id,
            created_by_user_id=actor_user_id,
        )
        self.db.add(grant)
        try:
            await self.db.commit()
        except IntegrityError as exc:
            await self.db.rollback()
            raise ProjectServiceError(
                "That credential is already granted to this endpoint",
                code="credential_already_granted",
                status_code=409,
            ) from exc
        await self.db.refresh(grant)
        return grant

    async def detach_credential(
        self,
        *,
        organization_id: uuid.UUID,
        project_id: uuid.UUID,
        endpoint_id: uuid.UUID,
        credential_id: uuid.UUID,
    ) -> None:
        grant = (
            await self.db.execute(
                select(ProjectEndpointCredential).where(
                    ProjectEndpointCredential.organization_id == organization_id,
                    ProjectEndpointCredential.project_id == project_id,
                    ProjectEndpointCredential.endpoint_id == endpoint_id,
                    ProjectEndpointCredential.credential_id == credential_id,
                )
            )
        ).scalar_one_or_none()
        if grant is None:
            raise ProjectServiceError(
                "Credential grant not found", code="not_found", status_code=404
            )
        await self.db.delete(grant)
        await self.db.commit()

    # ------------------------------------------------------------- helpers

    async def validate_workflow_binding(
        self,
        *,
        organization_id: uuid.UUID,
        workflow_id: Optional[uuid.UUID],
        binding_mode: Optional[str],
        pinned_deployment_id: Optional[uuid.UUID],
    ) -> tuple[str, Optional[uuid.UUID]]:
        """Validate a workflow binding once, for every surface that accepts one.

        Returns the normalized (binding_mode, pinned_deployment_id). Shared by
        endpoint creation and the schema preview so the two cannot drift — if
        this ever starts rejecting, say, archived workflows, the preview stops
        saying 200 at the same moment creation starts refusing.
        """
        if workflow_id is None:
            raise ProjectServiceError(
                "A workflow endpoint requires workflow_id", code="workflow_required"
            )
        mode = binding_mode or "live"
        if mode not in ("pinned", "live"):
            raise ProjectServiceError(
                "binding_mode must be 'pinned' or 'live'", code="invalid_binding_mode"
            )
        await self._assert_workflow_in_org(organization_id, workflow_id)

        if mode == "pinned":
            if pinned_deployment_id is None:
                raise ProjectServiceError(
                    "binding_mode 'pinned' requires pinned_deployment_id",
                    code="deployment_required",
                )
            await self._assert_deployment_matches(
                organization_id, workflow_id, pinned_deployment_id
            )
            return mode, pinned_deployment_id

        # 'live' follows the workflow's active deployment. Silently dropping a
        # supplied pin would answer for a binding the caller did not ask about —
        # they would see the live deployment's contract believing it was the
        # pinned one.
        if pinned_deployment_id is not None:
            raise ProjectServiceError(
                "binding_mode 'live' does not take a pinned_deployment_id",
                code="pinned_deployment_not_allowed",
            )
        return mode, None

    async def assert_workflow_in_org(
        self, *, organization_id: uuid.UUID, workflow_id: uuid.UUID
    ) -> None:
        """Public guard: the workflow belongs to this organization."""
        await self._assert_workflow_in_org(organization_id, workflow_id)

    async def assert_deployment_matches(
        self,
        *,
        organization_id: uuid.UUID,
        workflow_id: uuid.UUID,
        deployment_id: uuid.UUID,
    ) -> None:
        """Public guard: the deployment belongs to this workflow and org."""
        await self._assert_deployment_matches(
            organization_id, workflow_id, deployment_id
        )

    async def _assert_workflow_in_org(
        self, organization_id: uuid.UUID, workflow_id: uuid.UUID
    ) -> None:
        found = (
            await self.db.execute(
                select(Workflow.id).where(
                    Workflow.id == workflow_id,
                    Workflow.organization_id == organization_id,
                )
            )
        ).scalar_one_or_none()
        if found is None:
            raise ProjectServiceError(
                "Workflow not found in this organization",
                code="workflow_not_found",
                status_code=404,
            )

    async def _assert_deployment_matches(
        self,
        organization_id: uuid.UUID,
        workflow_id: Optional[uuid.UUID],
        deployment_id: uuid.UUID,
    ) -> None:
        found = (
            await self.db.execute(
                select(WorkflowDeployment.id).where(
                    WorkflowDeployment.id == deployment_id,
                    WorkflowDeployment.workflow_id == workflow_id,
                    WorkflowDeployment.organization_id == organization_id,
                )
            )
        ).scalar_one_or_none()
        if found is None:
            raise ProjectServiceError(
                "Deployment not found for this workflow",
                code="deployment_not_found",
                status_code=404,
            )
