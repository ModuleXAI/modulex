"""Organization-admin control plane for Projects.

Phase 1: CRUD only. These routes are authenticated as ModuleX org admins —
external end-user traffic is served by a separate runtime router (Phase 2) that
resolves its tenant from the request Host and a third-party JWT, never from
``X-Organization-ID``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthResult, organization_admin_required
from app.core.config import settings
from app.core.database import get_db
from app.models.project import (
    Project,
    ProjectAuthVerifier,
    ProjectEndpoint,
    ProjectEndpointCredential,
    ProjectExternalUser,
)
from app.services.projects import ProjectService, ProjectServiceError
from app.services.projects.runtime import approval_node_names

router = APIRouter(prefix="/projects", tags=["Projects"])


class StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ----------------------------------------------------------------- requests


class VerifierConfig(StrictRequest):
    provider: Literal["local", "clerk", "firebase", "auth0", "supabase"]
    issuer: str = Field(min_length=8, max_length=512)
    jwks_uri: str = Field(min_length=8, max_length=512)
    audience: str | None = Field(default=None, max_length=512)
    # Clerk omits `aud` on OAuth access tokens, so it is the one provider that
    # legitimately needs enforce_if_present; Firebase/Auth0/Supabase always
    # populate it and should require it.
    aud_policy: Literal["required", "enforce_if_present"] = "required"
    algorithms: list[Literal["RS256", "ES256", "HS256"]] = Field(
        default_factory=lambda: ["RS256"], min_length=1, max_length=4
    )
    leeway_seconds: int = Field(default=60, ge=0, le=300)


class CreateProjectRequest(StrictRequest):
    slug: str = Field(min_length=2, max_length=64)
    name: str = Field(min_length=1, max_length=256)
    description: str | None = Field(default=None, max_length=4096)
    logo_file_id: UUID | None = None
    verifier: VerifierConfig
    settings: dict[str, Any] | None = None


class UpdateProjectRequest(StrictRequest):
    name: str | None = Field(default=None, min_length=1, max_length=256)
    description: str | None = Field(default=None, max_length=4096)
    logo_file_id: UUID | None = None
    custom_domain: str | None = Field(default=None, max_length=253)
    clear_custom_domain: bool = False
    settings: dict[str, Any] | None = None


class UpdateVerifierRequest(StrictRequest):
    issuer: str | None = Field(default=None, min_length=8, max_length=512)
    jwks_uri: str | None = Field(default=None, min_length=8, max_length=512)
    audience: str | None = Field(default=None, max_length=512)
    aud_policy: Literal["required", "enforce_if_present"] | None = None
    algorithms: list[Literal["RS256", "ES256", "HS256"]] | None = Field(
        default=None, min_length=1, max_length=4
    )
    leeway_seconds: int | None = Field(default=None, ge=0, le=300)


class CreateEndpointRequest(StrictRequest):
    name: str = Field(min_length=2, max_length=64)
    kind: Literal["workflow", "assistant"]
    workflow_id: UUID | None = None
    # 'live' follows the workflow's currently-active deployment, so an admin can
    # create an endpoint without pinning anything.
    binding_mode: Literal["pinned", "live"] | None = None
    pinned_deployment_id: UUID | None = None
    assistant_config: dict[str, Any] | None = None
    timeout_seconds: int = Field(default=180, ge=1, le=230)


class UpdateEndpointRequest(StrictRequest):
    binding_mode: Literal["pinned", "live"] | None = None
    pinned_deployment_id: UUID | None = None
    # MERGED into the stored object, key by key — omitting a key leaves it
    # untouched. Send a key as null to remove it. Replacing wholesale required
    # every writer to know every key that would ever exist, and getting it wrong
    # destroyed data silently.
    assistant_config: dict[str, Any] | None = None
    timeout_seconds: int | None = Field(default=None, ge=1, le=230)
    is_enabled: bool | None = None


class AttachCredentialRequest(StrictRequest):
    credential_id: UUID


# ---------------------------------------------------------------- responses


class VerifierResponse(BaseModel):
    provider: str
    issuer: str
    jwks_uri: str
    audience: str | None
    aud_policy: str
    algorithms: list[str]
    leeway_seconds: int
    # The optional HS256 shared secret is deliberately never serialized.


class CustomDomainVerificationResponse(BaseModel):
    """The DNS records a customer must publish to bind their own hostname.

    Server-minted: the CNAME target is this environment's ingress and the TXT
    value is its Container App verification id. Null when custom domains are not
    offered in this environment, so the UI can hide the flow instead of showing
    records it invented.
    """
    cname_target: str
    txt_name: str
    txt_value: str


class ProjectResponse(BaseModel):
    id: str
    organization_id: str
    slug: str
    name: str
    description: str | None
    logo_file_id: str | None
    subdomain_label: str
    base_url: str | None
    custom_domain: str | None
    custom_domain_status: str
    verifier_provider: str
    auth_epoch: int
    version: int
    settings: dict[str, Any]
    endpoint_count: int
    # Whether this environment offers custom domains at all. Without it the null
    # below collapses "no domain yet" (keep showing the input) into "not offered
    # here" (hide the section).
    custom_domains_supported: bool
    custom_domain_verification: CustomDomainVerificationResponse | None
    created_at: datetime
    updated_at: datetime


class ProjectDetailResponse(ProjectResponse):
    verifier: VerifierResponse | None


class EndpointResponse(BaseModel):
    id: str
    project_id: str
    name: str
    kind: str
    path: str
    workflow_id: str | None
    binding_mode: str | None
    pinned_deployment_id: str | None
    sync_status: str | None
    assistant_config: dict[str, Any] | None
    hitl_policy: str
    timeout_seconds: int
    is_enabled: bool
    created_at: datetime
    updated_at: datetime


class EndpointCredentialResponse(BaseModel):
    id: str
    endpoint_id: str
    credential_id: str
    created_at: datetime


class EndpointSchemaResponse(BaseModel):
    """The request contract external callers must satisfy for one endpoint.

    Derived live from whichever deployment the endpoint currently resolves to,
    so it is a time-varying fact rather than a property of the endpoint row —
    a workflow redeploy changes it with no edit to the endpoint. Produced by the
    SAME code path the runtime validates against, so the preview cannot drift
    from what is actually enforced, and already narrowed: node-output channels
    are removed, so render `properties` verbatim.
    """
    # Null on a dry run (the create dialog has no endpoint yet).
    endpoint_id: str | None
    workflow_id: str
    deployment_id: str
    deployment_name: str | None
    deployment_version: str | None
    binding_mode: str
    # JSON Schema (draft 2020-12), additionalProperties:false.
    schema_: dict[str, Any] = Field(alias="schema")
    # Nodes in the bound workflow that pause for human approval. An externally
    # called endpoint is unattended, so a run reaching one of these can never
    # finish: it terminates as `interrupted`, the caller gets 409
    # `approval_required`, and the organization has already been charged.
    # Reported rather than blocked because `live` binding lets the workflow gain
    # one after the endpoint was created — computed from the CURRENT binding, so
    # the warning stays true as the workflow changes.
    approval_nodes: list[str] = Field(default_factory=list)

    model_config = ConfigDict(populate_by_name=True)


class RequestLogResponse(BaseModel):
    """One inbound call. Columns chosen with the frontend (2026-07-30 brief).

    There is no request/response body: the backend stores a hash and a byte
    count only, deliberately, since this table is end-user PII on an
    externally-facing surface.
    """
    request_id: str
    created_at: datetime
    endpoint_id: str
    endpoint_name: str | None
    external_user_id: str | None
    external_user_subject: str | None
    status: str
    status_class: str
    error_code: str | None
    retryable: bool | None
    duration_ms: int | None
    request_bytes: int
    output_bytes: int | None
    request_sha256: str
    correlation_id: str


class RequestLogPage(BaseModel):
    items: list[RequestLogResponse]
    total: int
    limit: int
    offset: int


class ExternalUserResponse(BaseModel):
    id: str
    project_id: str
    subject: str
    provider: str
    email: str | None
    display_name: str | None
    first_seen_at: datetime
    last_seen_at: datetime


class DomainRecordCheckResponse(BaseModel):
    """One DNS record the customer was asked to publish, and what we saw."""
    record_type: str
    name: str
    expected: str
    found: list[str]
    ok: bool
    detail: str | None


class CustomDomainCheckResponse(BaseModel):
    """The result of pressing Verify.

    `ok` false is NOT a failure state. An admin presses this repeatedly while
    DNS propagates, so a check that does not pass reports which record is
    missing and leaves the project exactly where it was. `custom_domain_status`
    moves to `verifying` only once the records are right — `failed` is reserved
    for a binding we attempted and could not complete.
    """
    domain: str
    is_apex: bool
    ok: bool
    custom_domain_status: str
    # Which mechanism satisfied it, once one did. An admin who published an A
    # record while reading CNAME instructions needs to see what was accepted.
    matched_via: str | None
    records: list[DomainRecordCheckResponse]


class ProjectFileResponse(BaseModel):
    """One file stored by an external end-user of this project.

    Read-only. The organization owns the bytes, but these are its customers'
    documents — an admin who can browse them is reasonable, one who can silently
    edit them is a surprise nobody agreed to.
    """
    id: str
    name: str
    size_bytes: int
    content_type: str | None
    external_user_id: str
    updated_at: datetime


class ProjectFilePage(BaseModel):
    items: list[ProjectFileResponse]
    total: int
    limit: int
    offset: int


class ExternalUserPage(BaseModel):
    items: list[ExternalUserResponse]
    total: int
    limit: int
    offset: int


# ----------------------------------------------------------------- helpers


def _organization_id(current_user: AuthResult) -> UUID:
    if not current_user.current_organization_id:
        raise HTTPException(status_code=403, detail="Organization context is required")
    return UUID(current_user.current_organization_id)


def _actor_id(current_user: AuthResult) -> UUID:
    return UUID(current_user.user_id)


def _raise_service_error(exc: ProjectServiceError) -> None:
    raise HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message},
    ) from exc


def _project_base_url(project: Project) -> str | None:
    """The project's canonical public origin.

    A custom domain wins once verified; otherwise the ModuleX-minted subdomain,
    which requires PROJECTS_BASE_DOMAIN to be configured for the environment.
    """
    if project.custom_domain and project.custom_domain_status == "active":
        return f"https://{project.custom_domain}"
    apex = (settings.PROJECTS_BASE_DOMAIN or "").strip().strip(".")
    if not apex:
        return None
    if apex == "localhost":
        port = urlsplit(settings.FRONTEND_URL).port
        suffix = f":{port}" if port is not None else ""
        return f"http://{project.subdomain_label}.localhost{suffix}"
    return f"https://{project.subdomain_label}.{apex}"


def _custom_domains_supported() -> bool:
    """True when this environment can actually bind a customer hostname."""
    return bool(
        (settings.PROJECTS_CUSTOM_DOMAIN_CNAME_TARGET or "").strip()
        and (settings.PROJECTS_CUSTOM_DOMAIN_VERIFICATION_ID or "").strip()
    )


def _custom_domain_verification(
    project: Project,
) -> CustomDomainVerificationResponse | None:
    """DNS records for the project's pending/active custom domain."""
    cname = (settings.PROJECTS_CUSTOM_DOMAIN_CNAME_TARGET or "").strip().strip(".")
    token = (settings.PROJECTS_CUSTOM_DOMAIN_VERIFICATION_ID or "").strip()
    if not project.custom_domain or not cname or not token:
        return None
    # Azure Container Apps proves ownership with an `asuid`-prefixed TXT record:
    # `asuid.<label>` for a subdomain, bare `asuid` at an apex.
    labels = project.custom_domain.split(".")
    txt_name = f"asuid.{labels[0]}" if len(labels) > 2 else "asuid"
    return CustomDomainVerificationResponse(
        cname_target=cname, txt_name=txt_name, txt_value=token
    )


def _verifier_response(verifier: ProjectAuthVerifier | None) -> VerifierResponse | None:
    if verifier is None:
        return None
    return VerifierResponse(
        provider=verifier.provider,
        issuer=verifier.issuer,
        jwks_uri=verifier.jwks_uri,
        audience=verifier.audience,
        aud_policy=verifier.aud_policy,
        algorithms=list(verifier.algorithms or []),
        leeway_seconds=verifier.leeway_seconds,
    )


def _project_fields(project: Project, endpoint_count: int = 0) -> dict[str, Any]:
    return {
        "id": str(project.id),
        "organization_id": str(project.organization_id),
        "slug": project.slug,
        "name": project.name,
        "description": project.description,
        "logo_file_id": str(project.logo_file_id) if project.logo_file_id else None,
        "subdomain_label": project.subdomain_label,
        "base_url": _project_base_url(project),
        "custom_domain": project.custom_domain,
        "custom_domain_status": project.custom_domain_status,
        "verifier_provider": project.verifier_provider,
        "auth_epoch": project.auth_epoch,
        "version": project.version,
        "settings": project.settings or {},
        "endpoint_count": endpoint_count,
        "custom_domains_supported": _custom_domains_supported(),
        "custom_domain_verification": _custom_domain_verification(project),
        "created_at": project.created_at,
        "updated_at": project.updated_at,
    }


def _project_response(project: Project, endpoint_count: int = 0) -> ProjectResponse:
    return ProjectResponse(**_project_fields(project, endpoint_count))


def _project_detail_response(
    project: Project,
    verifier: ProjectAuthVerifier | None,
    endpoint_count: int = 0,
) -> ProjectDetailResponse:
    return ProjectDetailResponse(
        **_project_fields(project, endpoint_count),
        verifier=_verifier_response(verifier),
    )


def _endpoint_response(endpoint: ProjectEndpoint) -> EndpointResponse:
    return EndpointResponse(
        id=str(endpoint.id),
        project_id=str(endpoint.project_id),
        name=endpoint.name,
        kind=endpoint.kind,
        path=f"/api/v1/{endpoint.name}",
        workflow_id=str(endpoint.workflow_id) if endpoint.workflow_id else None,
        binding_mode=endpoint.binding_mode,
        pinned_deployment_id=(
            str(endpoint.pinned_deployment_id) if endpoint.pinned_deployment_id else None
        ),
        sync_status=endpoint.sync_status,
        assistant_config=endpoint.assistant_config,
        hitl_policy=endpoint.hitl_policy,
        timeout_seconds=endpoint.timeout_seconds,
        is_enabled=endpoint.is_enabled,
        created_at=endpoint.created_at,
        updated_at=endpoint.updated_at,
    )


def _credential_response(grant: ProjectEndpointCredential) -> EndpointCredentialResponse:
    return EndpointCredentialResponse(
        id=str(grant.id),
        endpoint_id=str(grant.endpoint_id),
        credential_id=str(grant.credential_id),
        created_at=grant.created_at,
    )


_STATUS_TO_CLASS = {
    "succeeded": "2xx",
    "rejected": "4xx",
    "failed": "5xx",
    "timed_out": "5xx",
    "cancelled": "5xx",
    "indeterminate": "5xx",
    "running": "pending",
}


def _request_log_response(row) -> RequestLogResponse:
    log, endpoint_name, subject = row
    duration_ms = None
    if log.started_at and log.completed_at:
        duration_ms = int((log.completed_at - log.started_at).total_seconds() * 1000)
    return RequestLogResponse(
        # The correlation key a customer quotes in a support ticket.
        request_id=str(log.id),
        created_at=log.created_at,
        endpoint_id=str(log.endpoint_id),
        endpoint_name=endpoint_name,
        external_user_id=str(log.external_user_id) if log.external_user_id else None,
        external_user_subject=subject,
        status=log.status,
        status_class=_STATUS_TO_CLASS.get(log.status, "pending"),
        error_code=log.error_code,
        retryable=log.retryable,
        duration_ms=duration_ms,
        request_bytes=log.request_bytes,
        output_bytes=log.output_bytes,
        request_sha256=log.request_sha256,
        correlation_id=str(log.correlation_id),
    )


def _external_user_response(user: ProjectExternalUser) -> ExternalUserResponse:
    return ExternalUserResponse(
        id=str(user.id),
        project_id=str(user.project_id),
        subject=user.subject,
        provider=user.provider,
        email=user.email,
        display_name=user.display_name,
        first_seen_at=user.first_seen_at,
        last_seen_at=user.last_seen_at,
    )


# ------------------------------------------------------------------ routes


@router.post("", response_model=ProjectDetailResponse, status_code=status.HTTP_201_CREATED)
async def create_project(
    payload: CreateProjectRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        project, verifier = await ProjectService(db).create_project(
            organization_id=_organization_id(current_user),
            actor_user_id=_actor_id(current_user),
            slug=payload.slug,
            name=payload.name,
            description=payload.description,
            logo_file_id=payload.logo_file_id,
            verifier_provider=payload.verifier.provider,
            issuer=payload.verifier.issuer,
            jwks_uri=payload.verifier.jwks_uri,
            audience=payload.verifier.audience,
            aud_policy=payload.verifier.aud_policy,
            algorithms=payload.verifier.algorithms,
            leeway_seconds=payload.verifier.leeway_seconds,
            settings_payload=payload.settings,
        )
    except ProjectServiceError as exc:
        _raise_service_error(exc)
    return _project_detail_response(project, verifier)


@router.get("", response_model=list[ProjectResponse])
async def list_projects(
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    rows = await ProjectService(db).list_projects(
        organization_id=_organization_id(current_user)
    )
    return [_project_response(project, count) for project, count in rows]


class PinnedArgumentPlaceholderResponse(BaseModel):
    """One value an admin can pin an integration argument to.

    Served rather than hardcoded in the frontend: a third placeholder would
    otherwise ship invisible, and the sentence an admin reads to decide between
    them would be written by whoever built the form rather than by whoever knows
    what the value is.
    """
    token: str
    label: str
    description: str


# Declared BEFORE /{project_id} — FastAPI matches in definition order, and a
# later literal path would be swallowed by the UUID parameter above it.
@router.get(
    "/pinned-argument-placeholders",
    response_model=list[PinnedArgumentPlaceholderResponse],
)
async def list_pinned_argument_placeholders(
    current_user: AuthResult = Depends(organization_admin_required),
):
    """The tokens usable in an endpoint's `assistant_config.pinned_arguments`."""
    from app.services.projects.assistant import PINNED_ARGUMENT_PLACEHOLDERS

    return list(PINNED_ARGUMENT_PLACEHOLDERS)


@router.get("/{project_id}", response_model=ProjectDetailResponse)
async def get_project(
    project_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    service = ProjectService(db)
    organization_id = _organization_id(current_user)
    try:
        project = await service.get_project(
            organization_id=organization_id, project_id=project_id
        )
        verifier = await service.get_verifier(
            organization_id=organization_id, project_id=project_id
        )
        endpoint_count = await service.count_endpoints(
            organization_id=organization_id, project_id=project_id
        )
    except ProjectServiceError as exc:
        _raise_service_error(exc)
    return _project_detail_response(project, verifier, endpoint_count)


@router.patch("/{project_id}", response_model=ProjectResponse)
async def update_project(
    project_id: UUID,
    payload: UpdateProjectRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        project = await ProjectService(db).update_project(
            organization_id=_organization_id(current_user),
            project_id=project_id,
            name=payload.name,
            description=payload.description,
            logo_file_id=payload.logo_file_id,
            custom_domain=payload.custom_domain,
            clear_custom_domain=payload.clear_custom_domain,
            settings_payload=payload.settings,
        )
    except ProjectServiceError as exc:
        _raise_service_error(exc)
    return _project_response(project)


@router.patch("/{project_id}/verifier", response_model=VerifierResponse)
async def update_verifier(
    project_id: UUID,
    payload: UpdateVerifierRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        verifier = await ProjectService(db).update_verifier(
            organization_id=_organization_id(current_user),
            project_id=project_id,
            issuer=payload.issuer,
            jwks_uri=payload.jwks_uri,
            audience=payload.audience,
            aud_policy=payload.aud_policy,
            algorithms=payload.algorithms,
            leeway_seconds=payload.leeway_seconds,
        )
    except ProjectServiceError as exc:
        _raise_service_error(exc)
    return _verifier_response(verifier)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(
    project_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        await ProjectService(db).delete_project(
            organization_id=_organization_id(current_user),
            project_id=project_id,
            actor_user_id=_actor_id(current_user),
        )
    except ProjectServiceError as exc:
        _raise_service_error(exc)


@router.post(
    "/{project_id}/endpoints",
    response_model=EndpointResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_endpoint(
    project_id: UUID,
    payload: CreateEndpointRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        endpoint = await ProjectService(db).create_endpoint(
            organization_id=_organization_id(current_user),
            project_id=project_id,
            name=payload.name,
            kind=payload.kind,
            workflow_id=payload.workflow_id,
            binding_mode=payload.binding_mode,
            pinned_deployment_id=payload.pinned_deployment_id,
            assistant_config=payload.assistant_config,
            timeout_seconds=payload.timeout_seconds,
        )
    except ProjectServiceError as exc:
        _raise_service_error(exc)
    return _endpoint_response(endpoint)


@router.get("/{project_id}/endpoints", response_model=list[EndpointResponse])
async def list_endpoints(
    project_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        endpoints = await ProjectService(db).list_endpoints(
            organization_id=_organization_id(current_user), project_id=project_id
        )
    except ProjectServiceError as exc:
        _raise_service_error(exc)
    return [_endpoint_response(endpoint) for endpoint in endpoints]


@router.patch("/{project_id}/endpoints/{endpoint_id}", response_model=EndpointResponse)
async def update_endpoint(
    project_id: UUID,
    endpoint_id: UUID,
    payload: UpdateEndpointRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        endpoint = await ProjectService(db).update_endpoint(
            organization_id=_organization_id(current_user),
            project_id=project_id,
            endpoint_id=endpoint_id,
            binding_mode=payload.binding_mode,
            pinned_deployment_id=payload.pinned_deployment_id,
            assistant_config=payload.assistant_config,
            timeout_seconds=payload.timeout_seconds,
            is_enabled=payload.is_enabled,
        )
    except ProjectServiceError as exc:
        _raise_service_error(exc)
    return _endpoint_response(endpoint)


@router.delete(
    "/{project_id}/endpoints/{endpoint_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_endpoint(
    project_id: UUID,
    endpoint_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        await ProjectService(db).delete_endpoint(
            organization_id=_organization_id(current_user),
            project_id=project_id,
            endpoint_id=endpoint_id,
        )
    except ProjectServiceError as exc:
        _raise_service_error(exc)


@router.get(
    "/{project_id}/endpoints/{endpoint_id}/credentials",
    response_model=list[EndpointCredentialResponse],
)
async def list_endpoint_credentials(
    project_id: UUID,
    endpoint_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        grants = await ProjectService(db).list_endpoint_credentials(
            organization_id=_organization_id(current_user),
            project_id=project_id,
            endpoint_id=endpoint_id,
        )
    except ProjectServiceError as exc:
        _raise_service_error(exc)
    return [_credential_response(grant) for grant in grants]


@router.post(
    "/{project_id}/endpoints/{endpoint_id}/credentials",
    response_model=EndpointCredentialResponse,
    status_code=status.HTTP_201_CREATED,
)
async def attach_endpoint_credential(
    project_id: UUID,
    endpoint_id: UUID,
    payload: AttachCredentialRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        grant = await ProjectService(db).attach_credential(
            organization_id=_organization_id(current_user),
            project_id=project_id,
            endpoint_id=endpoint_id,
            credential_id=payload.credential_id,
            actor_user_id=_actor_id(current_user),
        )
    except ProjectServiceError as exc:
        _raise_service_error(exc)
    return _credential_response(grant)


@router.delete(
    "/{project_id}/endpoints/{endpoint_id}/credentials/{credential_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def detach_endpoint_credential(
    project_id: UUID,
    endpoint_id: UUID,
    credential_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    try:
        await ProjectService(db).detach_credential(
            organization_id=_organization_id(current_user),
            project_id=project_id,
            endpoint_id=endpoint_id,
            credential_id=credential_id,
        )
    except ProjectServiceError as exc:
        _raise_service_error(exc)


async def _schema_response(
    db: AsyncSession,
    *,
    organization_id: UUID,
    endpoint_id: UUID | None,
    workflow_id: UUID | None,
    binding_mode: str,
    pinned_deployment_id: UUID | None,
    published_input_schema: dict[str, Any] | None = None,
) -> EndpointSchemaResponse:
    from app.services.projects.runtime import (
        ProjectRuntimeError,
        resolve_binding_snapshot,
    )

    try:
        snapshot = await resolve_binding_snapshot(
            db,
            organization_id=organization_id,
            workflow_id=workflow_id,
            binding_mode=binding_mode,
            pinned_deployment_id=pinned_deployment_id,
            published_input_schema=published_input_schema,
        )
    except ProjectRuntimeError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        ) from exc

    deployment = await ProjectService(db).get_deployment_summary(
        organization_id=organization_id, deployment_id=snapshot.deployment_id
    )
    return EndpointSchemaResponse(
        endpoint_id=str(endpoint_id) if endpoint_id else None,
        workflow_id=str(snapshot.workflow_id),
        deployment_id=str(snapshot.deployment_id),
        deployment_name=deployment[0] if deployment else None,
        deployment_version=deployment[1] if deployment else None,
        binding_mode=binding_mode,
        approval_nodes=approval_node_names(snapshot.workflow_schema),
        schema=snapshot.input_schema
        or {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    )


@router.get("/{project_id}/endpoints/schema", response_model=EndpointSchemaResponse)
async def preview_endpoint_schema(
    project_id: UUID,
    workflow_id: UUID = Query(...),
    binding_mode: Literal["pinned", "live"] = Query(default="live"),
    pinned_deployment_id: UUID | None = Query(default=None),
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    """Dry-run the request contract for a binding that has not been saved yet.

    The create dialog has no endpoint_id, so without this an admin cannot see
    what callers must send until after committing the endpoint. Resolves through
    the same snapshot as the saved route, so the preview is the real contract.
    """
    organization_id = _organization_id(current_user)
    service = ProjectService(db)
    try:
        # project_id asserts org context and that the project is live; workflows
        # are org-level assets, so it does not further narrow which workflow may
        # be previewed.
        await service.get_project(
            organization_id=organization_id, project_id=project_id
        )
        # The SAME validator endpoint creation uses, so a binding that previews
        # cleanly is a binding that will save.
        binding_mode, pinned_deployment_id = await service.validate_workflow_binding(
            organization_id=organization_id,
            workflow_id=workflow_id,
            binding_mode=binding_mode,
            pinned_deployment_id=pinned_deployment_id,
        )
    except ProjectServiceError as exc:
        _raise_service_error(exc)

    return await _schema_response(
        db,
        organization_id=organization_id,
        endpoint_id=None,
        workflow_id=workflow_id,
        binding_mode=binding_mode,
        pinned_deployment_id=pinned_deployment_id,
    )


@router.get(
    "/{project_id}/endpoints/{endpoint_id}/schema",
    response_model=EndpointSchemaResponse,
)
async def get_endpoint_schema(
    project_id: UUID,
    endpoint_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    """The request contract for one workflow endpoint.

    Runs the runtime's own resolver so the admin preview and the enforced
    contract cannot diverge.
    """
    organization_id = _organization_id(current_user)
    service = ProjectService(db)
    try:
        endpoint = await service.get_endpoint(
            organization_id=organization_id,
            project_id=project_id,
            endpoint_id=endpoint_id,
        )
    except ProjectServiceError as exc:
        _raise_service_error(exc)

    if endpoint.kind != "workflow":
        raise HTTPException(
            status_code=400,
            detail={
                "code": "not_a_workflow_endpoint",
                "message": "Only workflow endpoints have a request schema",
            },
        )

    return await _schema_response(
        db,
        organization_id=organization_id,
        endpoint_id=endpoint.id,
        workflow_id=endpoint.workflow_id,
        binding_mode=endpoint.binding_mode or "live",
        pinned_deployment_id=endpoint.pinned_deployment_id,
        published_input_schema=endpoint.published_input_schema,
    )


@router.get("/{project_id}/logs", response_model=RequestLogPage)
async def list_request_logs(
    project_id: UUID,
    endpoint_id: UUID | None = Query(default=None),
    external_user_id: UUID | None = Query(default=None),
    status_class: Literal["2xx", "4xx", "5xx", "pending"] | None = Query(default=None),
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    """The Logs tab. Newest first."""
    try:
        rows, total = await ProjectService(db).list_request_logs(
            organization_id=_organization_id(current_user),
            project_id=project_id,
            endpoint_id=endpoint_id,
            external_user_id=external_user_id,
            status_class=status_class,
            since=since,
            until=until,
            limit=limit,
            offset=offset,
        )
    except ProjectServiceError as exc:
        _raise_service_error(exc)
    return RequestLogPage(
        items=[_request_log_response(row) for row in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/{project_id}/custom-domain/verify", response_model=CustomDomainCheckResponse
)
async def verify_custom_domain(
    project_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    """Check the customer's DNS and, if it is right, queue the domain for binding.

    Two halves that fail for different reasons: their records, and our binding.
    This is only the first. Passing it does not make the domain live — the
    hostname still has to be attached to the ingress and a certificate issued,
    which takes minutes and happens out of band. Hence `verifying`.
    """
    from app.services.projects.custom_domain import check_domain

    organization_id = _organization_id(current_user)
    try:
        project = await ProjectService(db).get_project(
            organization_id=organization_id, project_id=project_id
        )
    except ProjectServiceError as exc:
        _raise_service_error(exc)

    if not project.custom_domain:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This project has no custom domain to verify",
        )
    if not _custom_domains_supported():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Custom domains are not available in this environment",
        )

    result = await check_domain(
        project.custom_domain,
        cname_target=settings.PROJECTS_CUSTOM_DOMAIN_CNAME_TARGET,
        verification_id=settings.PROJECTS_CUSTOM_DOMAIN_VERIFICATION_ID,
    )

    # Only ever moves FORWARD out of pending. A project already `active` is left
    # alone: re-checking a live domain must not take it out of service because a
    # resolver blinked.
    if result.ok and project.custom_domain_status in ("pending", "failed"):
        project.custom_domain_status = "verifying"
        # No validation method is recorded, because there is only one that can
        # ever work: `check_domain` passes a domain ONLY when it is a direct
        # CNAME to us, and a CNAME is validated as a CNAME. An earlier version
        # stored the method here and the binding workflow read it back — which
        # is how an apex came to be bound with TXT validation and sat Pending
        # for half an hour with no error to show for it.
        #
        # Stale `custom_domain_validation` keys survive on old rows; the
        # workflow no longer reads them, so they are inert rather than a trap.
        await db.commit()
        await db.refresh(project)

    return CustomDomainCheckResponse(
        domain=result.domain,
        is_apex=result.is_apex,
        ok=result.ok,
        custom_domain_status=project.custom_domain_status,
        matched_via=result.matched_via,
        records=[
            DomainRecordCheckResponse(
                record_type=record.record_type,
                name=record.name,
                expected=record.expected,
                found=list(record.found),
                ok=record.ok,
                detail=record.detail,
            )
            for record in result.records
        ],
    )


@router.get("/{project_id}/files", response_model=ProjectFilePage)
async def list_project_files(
    project_id: UUID,
    external_user_id: UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    """The project's Files tab — what this project's end-users have stored.

    Deliberately a separate route from the organization's own file listing, which
    now excludes these rows. Same data, two audiences: the admin's file browser
    is their workspace, and their customers' documents do not belong in it.
    """
    try:
        rows, total = await ProjectService(db).list_project_files(
            organization_id=_organization_id(current_user),
            project_id=project_id,
            external_user_id=external_user_id,
            limit=limit,
            offset=offset,
        )
    except ProjectServiceError as exc:
        _raise_service_error(exc)
    return ProjectFilePage(
        items=[
            ProjectFileResponse(
                id=str(row.id),
                name=row.original_name,
                size_bytes=int(row.size or 0),
                content_type=row.content_type,
                external_user_id=str(row.project_external_user_id),
                updated_at=row.updated_at,
            )
            for row in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{project_id}/external-users", response_model=ExternalUserPage)
async def list_external_users(
    project_id: UUID,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    """The Authentication tab.

    Paged like /logs rather than returning a bare array: it accepts limit/offset,
    and without a total a caller can page but never learn when to stop. The bare
    array also silently emptied the tab, because the client reads `items`.
    """
    try:
        users, total = await ProjectService(db).list_external_users(
            organization_id=_organization_id(current_user),
            project_id=project_id,
            limit=limit,
            offset=offset,
        )
    except ProjectServiceError as exc:
        _raise_service_error(exc)
    return ExternalUserPage(
        items=[_external_user_response(user) for user in users],
        total=total,
        limit=limit,
        offset=offset,
    )
