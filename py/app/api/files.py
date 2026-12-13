"""Authenticated workspace uploads and file management. Scope every request to the active workspace."""
import logging
from typing import Any, Dict, List, Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Header, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import (
    AuthResult,
    organization_admin_required,
    organization_membership_required,
)
from app.core.limit_errors import quota_denied
from app.core.database import get_db
from app.services.storage.pending import registering, stage_upload
from app.services.knowledge.upload_token import (
    UploadTokenError,
    sign_upload_token,
    verify_upload_token,
)
from app.services.storage.file_service import (
    FileAccessDeniedError,
    FileQuotaExceededError,
    FileService,
    FileTooLargeError,
    FileValidationError,
    OrgFileNotFoundError,
)
from app.services.storage.accounting import advisory_used_bytes
from app.services.storage.folder_service import FolderConflictError, FolderService
from app.services.storage.keys import build_file_storage_key
from app.services.storage.quota import resolve_storage_cap_bytes

router = APIRouter(prefix="/files", tags=["files"])
logger = logging.getLogger(__name__)

UPLOAD_TOKEN_TTL_SECONDS = 3600
MAX_SINGLE_PUT_BYTES = 50 * 1024 * 1024


# ==================== Models ====================

class PresignFileUploadRequest(BaseModel):
    filename: str = Field(..., min_length=1, max_length=500)
    content_type: Optional[str] = None
    file_size: int = Field(..., ge=1, le=MAX_SINGLE_PUT_BYTES, description="Client-declared size (verified at register)")
    folder_id: Optional[UUID] = None


class PresignFileUploadResponse(BaseModel):
    file_id: str
    key: str
    upload_url: str
    upload_headers: Dict[str, str]
    upload_token: str
    expires_in: int


class RegisterFileRequest(BaseModel):
    upload_token: str = Field(..., min_length=1)
    folder_id: Optional[UUID] = None


class RenameRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=500)


class OverwriteContentRequest(BaseModel):
    """Two ways to supply new content for a file; exactly one must be given.

    ``upload_token`` — the client already PUT the bytes straight to storage (binary replace).
    ``content``      — raw text the SERVER writes itself (the editor / agent save path).
    """

    upload_token: Optional[str] = Field(None, min_length=1)
    content: Optional[str] = None

    @model_validator(mode="after")
    def _exactly_one_source(self):
        if (self.upload_token is None) == (self.content is None):
            raise ValueError("Provide exactly one of 'upload_token' or 'content'")
        return self


class CreateFolderRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    parent_id: Optional[UUID] = None


class UpdateFolderRequest(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    parent_id: Optional[UUID] = None
    sort_order: Optional[int] = None
    reparent: bool = Field(
        False,
        description="Set true to APPLY parent_id (including null = move to root). "
                    "When false, parent_id is ignored.",
    )


class MoveRequest(BaseModel):
    file_ids: List[UUID] = Field(default_factory=list)
    folder_ids: List[UUID] = Field(default_factory=list)
    target_folder_id: Optional[UUID] = None


class BulkArchiveRequest(BaseModel):
    file_ids: List[UUID] = Field(default_factory=list)
    folder_ids: List[UUID] = Field(default_factory=list)


class StorageUsageResponse(BaseModel):
    """The org's storage meter. ``cap_bytes`` is null for an UNLIMITED plan — NOT zero.

    Zero is a real, different value meaning "blocked": every upload is denied. A client that
    coalesces null to 0 would render an unlimited org as full, so the two must stay distinct on
    the wire.
    """

    used_bytes: int
    cap_bytes: Optional[int] = None


# ==================== Dependencies / helpers ====================

def get_file_service(db: AsyncSession = Depends(get_db)) -> FileService:
    return FileService(db)


def get_folder_service(db: AsyncSession = Depends(get_db)) -> FolderService:
    return FolderService(db)


def _require_org(current_user: AuthResult) -> str:
    """The ONLY source of the active org. Fails closed if an org dependency didn't populate it."""
    organization_id = current_user.current_organization_id
    if not organization_id:
        raise HTTPException(status_code=400, detail="Organization context is required")
    return str(organization_id)


def _assert_same_org(claimed_organization_id: Any, organization_id: str) -> None:
    """Re-validate a client-influenced org id against the active org (defense in depth)."""
    if claimed_organization_id is not None and str(claimed_organization_id) != organization_id:
        raise HTTPException(
            status_code=403, detail="Resource does not belong to the active organization"
        )


def _raise_quota_denied(error: FileQuotaExceededError):
    """Surface storage-quota breaches as the STRUCTURED denial envelope the frontend renders.

    ``quota_denied`` raises LimitExceeded, which the global handler renders as a 403 DenialEnvelope
    (layer=quota) carrying current/limit — not a plain {detail} the client cannot parse.
    """
    raise quota_denied(
        key="storage_bytes",
        current=error.current,
        limit=error.limit,
    )


def _map_service_error(error: Exception):
    """Translate service exceptions into HTTP responses (quota handled separately)."""
    if isinstance(error, OrgFileNotFoundError):
        raise HTTPException(status_code=404, detail=str(error))
    if isinstance(error, FileTooLargeError):
        # A fixed request-size ceiling, NOT a plan denial — so a plain {detail}, not an envelope.
        raise HTTPException(status_code=413, detail=str(error))
    if isinstance(error, FileAccessDeniedError):
        raise HTTPException(status_code=403, detail=str(error))
    if isinstance(error, FolderConflictError):
        raise HTTPException(status_code=409, detail=str(error))
    if isinstance(error, FileValidationError):
        raise HTTPException(status_code=400, detail=str(error))
    raise error


# ==================== Usage (literal path, declared BEFORE /{file_id}) ====================

@router.get("/usage", response_model=StorageUsageResponse)
async def get_storage_usage(
    current_user: AuthResult = Depends(organization_membership_required),
    db: AsyncSession = Depends(get_db),
):
    """Report the org's storage consumption against its plan cap.

    Reads the SAME counter and the SAME cap resolver the upload gate enforces, so the meter can
    never disagree with the denial a user is about to hit. Membership-only: seeing how full the
    org is does not require admin, and the numbers are org-scoped by the dependency.
    """
    organization_id = _require_org(current_user)
    return StorageUsageResponse(
        used_bytes=await advisory_used_bytes(db, organization_id),
        cap_bytes=await resolve_storage_cap_bytes(db, organization_id),
    )


# ==================== Folder routes (declared BEFORE /{file_id}) ====================

@router.get("/folders")
async def list_folders(
    scope: str = Query("active", pattern="^(active|archived|all)$"),
    current_user: AuthResult = Depends(organization_membership_required),
    service: FolderService = Depends(get_folder_service),
):
    """List folders with paths materialized from the parent chain (no stored path column)."""
    organization_id = _require_org(current_user)
    return {"folders": await service.list_folders(organization_id, scope=scope)}


@router.post("/folders", status_code=201)
async def create_folder(
    request: CreateFolderRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    service: FolderService = Depends(get_folder_service),
):
    organization_id = _require_org(current_user)
    try:
        return {"folder": await service.create_folder(
            organization_id, current_user.user_id, request.name, request.parent_id
        )}
    except Exception as e:
        _map_service_error(e)


@router.patch("/folders/{folder_id}")
async def update_folder(
    folder_id: UUID,
    request: UpdateFolderRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    service: FolderService = Depends(get_folder_service),
):
    """Rename / re-parent / re-sort. Re-parenting into self or a descendant is rejected (409)."""
    organization_id = _require_org(current_user)
    try:
        return {"folder": await service.update_folder(
            organization_id,
            folder_id,
            name=request.name,
            parent_id=request.parent_id,
            sort_order=request.sort_order,
            reparent=request.reparent,
        )}
    except Exception as e:
        _map_service_error(e)


@router.delete("/folders/{folder_id}")
async def archive_folder(
    folder_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    service: FolderService = Depends(get_folder_service),
):
    """Soft-delete a folder and cascade to its subtree. Never credits the storage counter."""
    organization_id = _require_org(current_user)
    try:
        return {"deleted": await service.archive_folder(organization_id, folder_id)}
    except Exception as e:
        _map_service_error(e)


@router.post("/folders/{folder_id}/restore")
async def restore_folder(
    folder_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    service: FolderService = Depends(get_folder_service),
):
    organization_id = _require_org(current_user)
    try:
        return {"folder": await service.restore_folder(organization_id, folder_id)}
    except Exception as e:
        _map_service_error(e)


# ==================== Upload routes (literal paths) ====================

@router.post("/presigned")
async def presign_file_upload(
    request: PresignFileUploadRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    db: AsyncSession = Depends(get_db),
):
    """Authorize one upload. Reserve the actual bytes when accepting the stream."""
    organization_id = _require_org(current_user)
    cap = await resolve_storage_cap_bytes(db, organization_id)
    if cap is not None:
        used = await advisory_used_bytes(db, organization_id)
        if used + request.file_size > cap:
            raise quota_denied(key="storage_bytes", current=used, limit=cap)

    file_id = uuid4()
    key = build_file_storage_key(organization_id, file_id, request.filename)
    upload_token = sign_upload_token(
        {
            "org_id": organization_id,
            "file_id": str(file_id),
            "user_id": current_user.user_id,
            "purpose": "workspace-file",
            "file_size": request.file_size,
            "key": key,
            "filename": request.filename,
            "content_type": request.content_type,
            "folder_id": str(request.folder_id) if request.folder_id else None,
        },
        ttl_seconds=UPLOAD_TOKEN_TTL_SECONDS,
    )
    return PresignFileUploadResponse(
        file_id=str(file_id),
        key=key,
        upload_url="/backend/files/upload",
        upload_headers={
            "X-Upload-Token": upload_token, "X-Organization-ID": organization_id,
        },
        upload_token=upload_token,
        expires_in=UPLOAD_TOKEN_TTL_SECONDS,
    )


def _assert_file_claim(payload: dict, user: AuthResult):
    _assert_same_org(payload.get("org_id"), _require_org(user))
    if payload.get("purpose") != "workspace-file" or payload.get("user_id") != user.user_id:
        raise HTTPException(403, "Invalid upload scope")


@router.put("/upload", status_code=204)
async def upload_local_file(
    request: Request,
    upload_token: str = Header(alias="X-Upload-Token"),
    current_user: AuthResult = Depends(organization_admin_required),
):
    try:
        claim = verify_upload_token(upload_token)
        _assert_file_claim(claim, current_user)
        await stage_upload("files", claim, request.stream())
    except FileExistsError:
        raise HTTPException(409, "File already uploaded") from None
    except (ValueError, UploadTokenError):
        raise HTTPException(400, "Invalid or incomplete upload") from None
    return Response(status_code=204)


@router.post("/register", status_code=201)
async def register_file(
    request: RegisterFileRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    service: FileService = Depends(get_file_service),
):
    """Finalize a direct upload: verify the object, claim the row, charge the bytes once."""
    organization_id = _require_org(current_user)
    try:
        payload = verify_upload_token(request.upload_token)
    except UploadTokenError as e:
        raise HTTPException(status_code=400, detail=f"Invalid upload token: {e}")

    # Re-validate the token's org against the ACTIVE org (a token is client-held).
    _assert_file_claim(payload, current_user)

    folder_id = request.folder_id
    if folder_id is None and payload.get("folder_id"):
        folder_id = UUID(payload["folder_id"])

    try:
        async with registering("files", payload):
            return {"file": await service.register_uploaded_file(
                organization_id=organization_id,
                user_id=current_user.user_id,
                file_id=UUID(payload["file_id"]),
                key=payload["key"],  # re-validated against the org prefix inside the service
                original_name=payload["filename"],
                content_type=payload.get("content_type"),
                folder_id=folder_id,
            )}
    except FileQuotaExceededError as e:
        _raise_quota_denied(e)
    except Exception as e:
        _map_service_error(e)


@router.post("/move")
async def move_items(
    request: MoveRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    service: FolderService = Depends(get_folder_service),
):
    """Move files/folders into a target folder. Organizational only — never charges."""
    organization_id = _require_org(current_user)
    try:
        return {"moved": await service.move_items(
            organization_id, request.file_ids, request.folder_ids, request.target_folder_id
        )}
    except Exception as e:
        _map_service_error(e)


@router.post("/bulk-archive")
async def bulk_archive(
    request: BulkArchiveRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    service: FolderService = Depends(get_folder_service),
):
    """Soft-delete files/folders (folders cascade). Never credits the storage counter."""
    organization_id = _require_org(current_user)
    try:
        return {"deleted": await service.bulk_archive(
            organization_id, request.file_ids, request.folder_ids
        )}
    except Exception as e:
        _map_service_error(e)


# ==================== File routes ====================

@router.get("")
@router.get("/")
async def list_files(
    scope: str = Query("active", pattern="^(active|archived|all)$"),
    folder_id: Optional[UUID] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    current_user: AuthResult = Depends(organization_membership_required),
    service: FileService = Depends(get_file_service),
):
    organization_id = _require_org(current_user)
    result = await service.list_files(
        organization_id,
        scope=scope,
        folder_id=folder_id,
        limit=page_size,
        offset=(page - 1) * page_size,
    )
    return {
        "items": result["items"],
        "total": result["total"],
        "page": page,
        "page_size": page_size,
    }


@router.patch("/{file_id}")
async def rename_file(
    file_id: UUID,
    request: RenameRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    service: FileService = Depends(get_file_service),
):
    organization_id = _require_org(current_user)
    try:
        return {"file": await service.rename_file(organization_id, file_id, request.name)}
    except Exception as e:
        _map_service_error(e)


@router.delete("/{file_id}")
async def delete_file(
    file_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    service: FileService = Depends(get_file_service),
):
    """Soft-delete: stamps deleted_at only. Bytes return via the retention sweep, not here."""
    organization_id = _require_org(current_user)
    try:
        await service.soft_delete_file(organization_id, file_id)
        return {"success": True}
    except Exception as e:
        _map_service_error(e)


@router.post("/{file_id}/restore")
async def restore_file(
    file_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    service: FileService = Depends(get_file_service),
):
    organization_id = _require_org(current_user)
    try:
        return {"file": await service.restore_file(organization_id, file_id)}
    except Exception as e:
        _map_service_error(e)


@router.put("/{file_id}/content")
async def overwrite_file_content(
    file_id: UUID,
    request: OverwriteContentRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    service: FileService = Depends(get_file_service),
):
    """Replace a file's content, either from an uploaded object or from raw text.

    ``{"content": "..."}`` is the TEXT save: the client sends a string and the server writes the
    bytes itself. This is the write primitive for the in-app editor and for agent-driven edits —
    changing some text should not require a presign / PUT / register round trip.

    ``{"upload_token": "..."}`` is the binary replace: the client already PUT the bytes to storage
    and this finalizes them.

    Both apply the SAME accounting transaction — exact signed size delta, quota enforced under a row
    lock, old object deleted only after commit.
    """
    organization_id = _require_org(current_user)

    if request.content is not None:
        try:
            return {"file": await service.save_text_content(
                organization_id=organization_id,
                file_id=file_id,
                content=request.content,
            )}
        except FileQuotaExceededError as e:
            _raise_quota_denied(e)
        except Exception as e:
            _map_service_error(e)

    try:
        payload = verify_upload_token(request.upload_token)
    except UploadTokenError as e:
        raise HTTPException(status_code=400, detail=f"Invalid upload token: {e}")
    _assert_file_claim(payload, current_user)

    try:
        async with registering("files", payload):
            return {"file": await service.overwrite_file(
                organization_id=organization_id,
                file_id=file_id,
                new_key=payload["key"],
                content_type=payload.get("content_type"),
            )}
    except FileQuotaExceededError as e:
        _raise_quota_denied(e)
    except Exception as e:
        _map_service_error(e)


@router.post("/{file_id}/download")
async def get_download_url(
    file_id: UUID,
    current_user: AuthResult = Depends(organization_membership_required),
    service: FileService = Depends(get_file_service),
):
    """Vend an authenticated download URL.

    Returns the in-app serve route (re-authorized per request, so the URL is not a bearer
    capability). The serve endpoint itself lands in the next sub-phase; until then this only
    resolves the address.
    """
    organization_id = _require_org(current_user)
    row = await service._get_by_id(organization_id, file_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"File not found: {file_id}")
    return {
        "download_url": f"/storage/serve/{row.key}",
        "file_name": row.original_name,
        "expires_in": None,
    }
