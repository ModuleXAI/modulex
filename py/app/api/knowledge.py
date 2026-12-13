"""
Knowledge Base API Router

Provides endpoints for managing knowledge bases, documents, and search.

Endpoints:
- GET    /knowledge-bases           - List knowledge bases
- POST   /knowledge-bases           - Create knowledge base
- GET    /knowledge-bases/{id}      - Get knowledge base details
- PUT    /knowledge-bases/{id}      - Update knowledge base
- DELETE /knowledge-bases/{id}      - Delete knowledge base

- GET    /knowledge-bases/{id}/documents           - List documents
- POST   /knowledge-bases/{id}/documents           - Upload document
- GET    /knowledge-bases/{id}/documents/{doc_id}  - Get document
- DELETE /knowledge-bases/{id}/documents/{doc_id}  - Delete document
- POST   /knowledge-bases/{id}/documents/{doc_id}/retry - Retry failed document

- POST   /knowledge-bases/{id}/search     - Search knowledge base
- POST   /knowledge-bases/search          - Search multiple knowledge bases

- GET    /knowledge-bases/stats           - Get organization stats

Author: ModuleX Team
Date: 2025-01-XX
"""

import logging
from typing import List, Optional, Dict, Any
from uuid import UUID, uuid4
from fastapi import APIRouter, Query, HTTPException, Depends, Request, UploadFile, File, Form, Header, Response
from app.services.storage.pending import registering, stage_upload
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.auth import (
    organization_admin_required,
    AuthResult
)

from app.services.knowledge import (
    KnowledgeBaseService,
    KnowledgeBaseServiceError,
    KnowledgeBaseNotFoundError,
    KnowledgeBaseAccessDeniedError,
    KnowledgeBaseValidationError,
    KnowledgeBaseQuotaExceededError,
    NoEmbeddingCredentialError,
    DocumentService,
    DocumentServiceError,
    DocumentNotFoundError,
    DocumentAccessDeniedError,
    DocumentValidationError,
    SearchService,
    SearchServiceError,
    SearchAccessDeniedError,
    EmbeddingError,
    SUPPORTED_FILE_TYPES,
    MAX_FILE_SIZE_BYTES
)


router = APIRouter(prefix="/knowledge-bases", tags=["knowledge-bases"])

logger = logging.getLogger(__name__)


def _raise_kb_quota_denied(error: KnowledgeBaseQuotaExceededError):
    """Surface a knowledge quota breach as the STRUCTURED denial envelope (layer=quota).

    Keeps knowledge and Files denials identical for the frontend: previously this path returned a
    plain {"detail": ...} 403 that carried no limit/current, so the client could show a message but
    not a real upgrade CTA. `quota_denied` raises LimitExceeded, rendered as a 403 DenialEnvelope by
    the global handler.
    """
    from app.core.limit_errors import quota_denied

    raise quota_denied(
        key=getattr(error, "quota_key", "storage"),
        current=getattr(error, "current", None),
        limit=getattr(error, "limit", None),
    )


# ==================== Request Models ====================

class CreateKnowledgeBaseRequest(BaseModel):
    """Request to create a knowledge base."""
    name: str = Field(..., min_length=1, max_length=255, description="Knowledge base name")
    description: Optional[str] = Field(None, description="Optional description")
    embedding_config: Optional[Dict[str, Any]] = Field(
        None,
        description="Embedding configuration (provider, model, dimension)"
    )
    chunking_config: Optional[Dict[str, Any]] = Field(
        None,
        description="Chunking configuration (strategy, chunk_size, overlap)"
    )


class UpdateKnowledgeBaseRequest(BaseModel):
    """Request to update a knowledge base."""
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    description: Optional[str] = None
    embedding_config: Optional[Dict[str, Any]] = None
    chunking_config: Optional[Dict[str, Any]] = None
    status: Optional[str] = None


class SearchRequest(BaseModel):
    """Request for knowledge base search."""
    query: str = Field(..., min_length=1, description="Search query")
    top_k: int = Field(5, ge=1, le=50, description="Number of results")
    min_score: float = Field(0.0, ge=0.0, le=1.0, description="Minimum similarity score")
    filters: Optional[Dict[str, Any]] = Field(None, description="Optional filters")
    include_content: bool = Field(True, description="Include chunk content")
    include_metadata: bool = Field(True, description="Include chunk metadata")


class MultiSearchRequest(BaseModel):
    """Request for searching multiple knowledge bases."""
    knowledge_base_ids: List[UUID] = Field(..., description="Knowledge base IDs to search")
    query: str = Field(..., min_length=1, description="Search query")
    top_k: int = Field(5, ge=1, le=50, description="Number of results")
    min_score: float = Field(0.0, ge=0.0, le=1.0, description="Minimum similarity score")


class HybridSearchRequest(BaseModel):
    """Request for hybrid search."""
    query: str = Field(..., min_length=1, description="Search query")
    top_k: int = Field(5, ge=1, le=50, description="Number of results")
    keyword_weight: float = Field(0.3, ge=0.0, le=1.0)
    semantic_weight: float = Field(0.7, ge=0.0, le=1.0)
    min_score: float = Field(0.0, ge=0.0, le=1.0)
    filters: Optional[Dict[str, Any]] = None


class RetrieveContextRequest(BaseModel):
    """Request for RAG context retrieval."""
    query: str = Field(..., min_length=1, description="Query for context")
    max_tokens: int = Field(2000, ge=100, le=10000)
    top_k: int = Field(10, ge=1, le=50)
    min_score: float = Field(0.3, ge=0.0, le=1.0)


# ==================== Response Models ====================

class KnowledgeBaseResponse(BaseModel):
    """Knowledge base response."""
    id: str
    organization_id: str
    created_by_user_id: str
    credential_id: Optional[str]
    name: str
    description: Optional[str]
    embedding_config: Dict[str, Any]
    chunking_config: Dict[str, Any]
    document_count: int
    total_chunks: int
    total_tokens: int
    status: str
    created_at: Optional[str]
    updated_at: Optional[str]
    stats: Optional[Dict[str, Any]] = None


class DocumentResponse(BaseModel):
    """Document response."""
    id: str
    knowledge_base_id: str
    filename: str
    file_type: str
    file_size_bytes: Optional[int]
    status: str
    chunk_count: int
    token_count: int
    error_message: Optional[str]
    created_at: Optional[str]


class PresignDocumentUploadRequest(BaseModel):
    """Request permission to upload a document to this installation."""
    filename: str = Field(..., min_length=1, max_length=500)
    content_type: Optional[str] = Field(
        None, description="Browser-reported MIME type; MUST be replayed on the direct PUT"
    )
    file_size: int = Field(..., ge=1, le=50 * 1024 * 1024, description="Exact number of bytes to upload")
    content_md5: Optional[str] = Field(None, description="Advisory base64 MD5 dedup hint")


class PresignDocumentUploadResponse(BaseModel):
    """Same-origin upload route, required headers and registration token."""
    document_id: str
    key: str
    upload_url: str
    upload_headers: Dict[str, str]
    upload_token: str
    expires_in: int


class RegisterDocumentUploadRequest(BaseModel):
    """Finalize a direct upload. All upload coordinates live inside the signed upload_token."""
    upload_token: str = Field(..., min_length=1)


class StorageStatusResponse(BaseModel):
    """Whether the FE should use streaming upload or the buffered fallback."""
    direct_upload_supported: bool
    max_single_put_bytes: int
    multipart_chunk_bytes: int


class SearchResultResponse(BaseModel):
    """Search result response."""
    query: str
    knowledge_base_id: str
    top_k: int
    total_matches: int
    matches: List[Dict[str, Any]]


class OrganizationStatsResponse(BaseModel):
    """Organization knowledge base stats."""
    knowledge_base_count: int
    total_documents: int
    total_chunks: int
    total_tokens: int
    total_file_size_bytes: int


# ==================== Dependencies ====================

def get_kb_service(db: AsyncSession = Depends(get_db)) -> KnowledgeBaseService:
    """Get knowledge base service instance."""
    return KnowledgeBaseService(db)


def get_doc_service(db: AsyncSession = Depends(get_db)) -> DocumentService:
    """Get document service instance."""
    return DocumentService(db)


def get_search_service(db: AsyncSession = Depends(get_db)) -> SearchService:
    """Get search service instance."""
    return SearchService(db)


# ==================== Knowledge Base Endpoints ====================

@router.get("", response_model=List[KnowledgeBaseResponse])
@router.get("/", response_model=List[KnowledgeBaseResponse])
async def list_knowledge_bases(
    status: Optional[str] = Query(None, description="Filter by status"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: AuthResult = Depends(organization_admin_required),
    service: KnowledgeBaseService = Depends(get_kb_service)
):
    """List all knowledge bases for the organization.

    Caching:
        - Unfiltered requests (no status, default limit/offset) use Redis cache
        - Filtered/paginated requests bypass cache and query DB directly
    """
    organization_id = current_user.current_organization_id

    try:
        # Check if request is cacheable (no filters, default pagination)
        is_cacheable = status is None and limit == 100 and offset == 0

        if is_cacheable:
            from ..core.redis_client import redis_client
            cached = await redis_client.get_knowledge_bases_cache(organization_id)
            if cached is not None:
                return cached

        # Fetch from DB
        kbs = await service.list_knowledge_bases(
            organization_id=organization_id,
            status=status,
            limit=limit,
            offset=offset
        )

        # Cache if cacheable
        if is_cacheable:
            await redis_client.set_knowledge_bases_cache(organization_id, kbs)

        return kbs
    except KnowledgeBaseServiceError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("", response_model=KnowledgeBaseResponse, status_code=201)
@router.post("/", response_model=KnowledgeBaseResponse, status_code=201)
async def create_knowledge_base(
    request_data: CreateKnowledgeBaseRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    service: KnowledgeBaseService = Depends(get_kb_service)
):
    """Create a new knowledge base (requires admin/owner role)."""
    organization_id = current_user.current_organization_id

    try:
        kb = await service.create_knowledge_base(
            organization_id=organization_id,
            created_by_user_id=current_user.user_id,
            name=request_data.name,
            description=request_data.description,
            embedding_config=request_data.embedding_config,
            chunking_config=request_data.chunking_config
        )
        return kb
    except KnowledgeBaseQuotaExceededError as e:
        _raise_kb_quota_denied(e)
    except NoEmbeddingCredentialError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except KnowledgeBaseValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except KnowledgeBaseServiceError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/stats", response_model=OrganizationStatsResponse)
async def get_organization_stats(
    current_user: AuthResult = Depends(organization_admin_required),
    service: KnowledgeBaseService = Depends(get_kb_service)
):
    """Get aggregated statistics for all knowledge bases."""
    organization_id = current_user.current_organization_id

    try:
        stats = await service.get_organization_stats(organization_id)
        return stats
    except KnowledgeBaseServiceError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{knowledge_base_id}", response_model=KnowledgeBaseResponse)
async def get_knowledge_base(
    knowledge_base_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    service: KnowledgeBaseService = Depends(get_kb_service)
):
    """Get knowledge base details by ID."""
    organization_id = current_user.current_organization_id

    try:
        kb = await service.get_knowledge_base(
            knowledge_base_id=knowledge_base_id,
            organization_id=organization_id,
            include_stats=True
        )
        return kb
    except KnowledgeBaseNotFoundError:
        raise HTTPException(status_code=404, detail="Knowledge base not found")
    except KnowledgeBaseAccessDeniedError:
        raise HTTPException(status_code=403, detail="Access denied")


@router.put("/{knowledge_base_id}", response_model=KnowledgeBaseResponse)
async def update_knowledge_base(
    knowledge_base_id: UUID,
    request_data: UpdateKnowledgeBaseRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    service: KnowledgeBaseService = Depends(get_kb_service)
):
    """Update knowledge base settings (requires admin/owner role)."""
    organization_id = current_user.current_organization_id

    try:
        kb = await service.update_knowledge_base(
            knowledge_base_id=knowledge_base_id,
            organization_id=organization_id,
            name=request_data.name,
            description=request_data.description,
            embedding_config=request_data.embedding_config,
            chunking_config=request_data.chunking_config,
            status=request_data.status
        )
        return kb
    except KnowledgeBaseNotFoundError:
        raise HTTPException(status_code=404, detail="Knowledge base not found")
    except KnowledgeBaseValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/{knowledge_base_id}", status_code=204)
async def delete_knowledge_base(
    knowledge_base_id: UUID,
    delete_files: bool = Query(True, description="Delete files from storage"),
    current_user: AuthResult = Depends(organization_admin_required),
    service: KnowledgeBaseService = Depends(get_kb_service)
):
    """Delete a knowledge base and all its documents (requires admin/owner role)."""
    organization_id = current_user.current_organization_id

    try:
        await service.delete_knowledge_base(
            knowledge_base_id=knowledge_base_id,
            organization_id=organization_id,
            delete_files=delete_files
        )
        return None
    except KnowledgeBaseNotFoundError:
        raise HTTPException(status_code=404, detail="Knowledge base not found")


@router.post("/{knowledge_base_id}/archive", response_model=KnowledgeBaseResponse)
async def archive_knowledge_base(
    knowledge_base_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    service: KnowledgeBaseService = Depends(get_kb_service)
):
    """Archive a knowledge base (soft delete)."""
    organization_id = current_user.current_organization_id

    try:
        kb = await service.archive_knowledge_base(
            knowledge_base_id=knowledge_base_id,
            organization_id=organization_id
        )
        return kb
    except KnowledgeBaseNotFoundError:
        raise HTTPException(status_code=404, detail="Knowledge base not found")


# ==================== Document Endpoints ====================

@router.get("/{knowledge_base_id}/documents", response_model=List[DocumentResponse])
async def list_documents(
    knowledge_base_id: UUID,
    status: Optional[str] = Query(None, description="Filter by status"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: AuthResult = Depends(organization_admin_required),
    service: DocumentService = Depends(get_doc_service)
):
    """List documents in a knowledge base."""
    organization_id = current_user.current_organization_id

    try:
        docs = await service.list_documents(
            knowledge_base_id=knowledge_base_id,
            organization_id=organization_id,
            status=status,
            limit=limit,
            offset=offset
        )
        return docs
    except DocumentAccessDeniedError:
        raise HTTPException(status_code=403, detail="Access denied")


@router.post("/{knowledge_base_id}/documents", response_model=DocumentResponse, status_code=201)
async def upload_document(
    knowledge_base_id: UUID,
    file: UploadFile = File(...),
    metadata: Optional[str] = Form(None, description="JSON metadata string"),
    current_user: AuthResult = Depends(organization_admin_required),
    service: DocumentService = Depends(get_doc_service)
):
    """
    Upload a document to a knowledge base (requires admin/owner role).

    Supported file types: pdf, docx, doc, txt, md, html, csv, json, xlsx, pptx
    Maximum file size: 50MB
    """
    organization_id = current_user.current_organization_id

    try:
        # Read file content
        file_content = await file.read()

        # Parse metadata if provided
        doc_metadata = None
        if metadata:
            import json
            try:
                doc_metadata = json.loads(metadata)
            except json.JSONDecodeError:
                raise HTTPException(status_code=400, detail="Invalid metadata JSON")

        doc = await service.upload_document(
            knowledge_base_id=knowledge_base_id,
            organization_id=organization_id,
            file_content=file_content,
            filename=file.filename,
            uploaded_by_user_id=current_user.user_id,
            content_type=file.content_type,
            metadata=doc_metadata
        )
    except DocumentAccessDeniedError:
        raise HTTPException(status_code=403, detail="Access denied")
    except KnowledgeBaseQuotaExceededError as e:
        _raise_kb_quota_denied(e)
    except DocumentValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except DocumentServiceError as e:
        raise HTTPException(status_code=500, detail=str(e))
    return doc


# ==================== Direct-to-Blob upload (presign + register) ====================

_UPLOAD_TOKEN_TTL_SECONDS = 3600
_MAX_SINGLE_PUT_BYTES = 50 * 1024 * 1024
_MULTIPART_CHUNK_BYTES = 8 * 1024 * 1024


@router.get("/info/storage-status", response_model=StorageStatusResponse)
async def get_storage_status():
    """Both bundled and operator-managed storage support same-origin PUT requests."""
    return StorageStatusResponse(
        direct_upload_supported=True,
        max_single_put_bytes=_MAX_SINGLE_PUT_BYTES,
        multipart_chunk_bytes=_MULTIPART_CHUNK_BYTES,
    )


@router.post("/{knowledge_base_id}/documents/presign", response_model=PresignDocumentUploadResponse)
async def presign_document_upload(
    knowledge_base_id: UUID,
    request: PresignDocumentUploadRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    service: DocumentService = Depends(get_doc_service),
):
    """Check access and size before issuing a user-bound authorization."""
    from app.services.knowledge.document_service import build_document_storage_key
    from app.services.knowledge.upload_token import sign_upload_token

    organization_id = current_user.current_organization_id
    # Authorize and validate before signing.
    try:
        await service._validate_knowledge_base_access(knowledge_base_id, organization_id)
        service._get_file_type(request.filename, request.content_type)  # raises DocumentValidationError
    except DocumentAccessDeniedError:
        raise HTTPException(status_code=403, detail="Access denied")
    except DocumentValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Plan storage pre-check with the CLIENT-declared size (re-verified authoritatively at register).
    try:
        await service._enforce_plan_storage_limits(organization_id, knowledge_base_id, request.file_size)
    except KnowledgeBaseQuotaExceededError as e:
        _raise_kb_quota_denied(e)


    document_id = uuid4()
    key = build_document_storage_key(organization_id, knowledge_base_id, document_id, request.filename)
    upload_token = sign_upload_token(
        {
            "org_id": str(organization_id),
            "user_id": str(current_user.user_id),
            "purpose": "knowledge-document",
            "file_size": request.file_size,
            "knowledge_base_id": str(knowledge_base_id),
            "document_id": str(document_id),
            "key": key,
            "filename": request.filename,
            "content_type": request.content_type,
            "content_md5": request.content_md5,
        },
        ttl_seconds=_UPLOAD_TOKEN_TTL_SECONDS,
    )
    return PresignDocumentUploadResponse(
        document_id=str(document_id),
        key=key,
        upload_url=f"/backend/knowledge-bases/{knowledge_base_id}/documents/upload",
        upload_headers={"X-Upload-Token": upload_token, "X-Organization-ID": str(organization_id)},
        upload_token=upload_token,
        expires_in=_UPLOAD_TOKEN_TTL_SECONDS,
    )


def _document_claim(token: str, user: AuthResult, knowledge_base_id: UUID):
    from app.services.knowledge.upload_token import verify_upload_token, UploadTokenError

    try:
        claim = verify_upload_token(token)
    except UploadTokenError:
        raise HTTPException(400, "Invalid or expired upload authorization") from None
    if (claim.get("purpose") != "knowledge-document"
            or claim.get("user_id") != str(user.user_id)
            or claim.get("org_id") != str(user.current_organization_id)
            or claim.get("knowledge_base_id") != str(knowledge_base_id)):
        raise HTTPException(403, "Invalid upload scope")
    return claim


@router.put("/{knowledge_base_id}/documents/upload", status_code=204)
async def upload_document_bytes(
    knowledge_base_id: UUID,
    request: Request,
    upload_token: str = Header(alias="X-Upload-Token"),
    current_user: AuthResult = Depends(organization_admin_required),
):
    claim = _document_claim(upload_token, current_user, knowledge_base_id)
    try:
        await stage_upload("knowledge", claim, request.stream())
    except FileExistsError:
        raise HTTPException(409, "Document already uploaded") from None
    except ValueError:
        raise HTTPException(400, "Invalid or incomplete upload") from None
    return Response(status_code=204)


@router.post(
    "/{knowledge_base_id}/documents/register",
    response_model=DocumentResponse,
    status_code=201,
)
async def register_document_upload(
    knowledge_base_id: UUID,
    request: RegisterDocumentUploadRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    service: DocumentService = Depends(get_doc_service),
):
    """Finalize an authorized upload and enqueue document processing once."""
    from app.services.knowledge.storage_service import get_storage_backend

    organization_id = current_user.current_organization_id
    payload = _document_claim(request.upload_token, current_user, knowledge_base_id)
    key = payload["key"]
    document_id = UUID(payload["document_id"])
    filename = payload["filename"]
    token_content_type = payload.get("content_type")
    advisory_md5 = payload.get("content_md5")

    async with registering("knowledge", payload):
        # Idempotent fast-path: a register retry returns the existing row without re-reserving/charging.
        try:
            existing = await service._validate_document_access(document_id, organization_id)
            return service._doc_to_dict(existing)
        except DocumentNotFoundError:
            pass

        # Verify the object actually landed and read its AUTHORITATIVE size (never trust the client).
        backend = get_storage_backend()
        props = await backend.get_blob_properties(key)
        if props is None:
            raise HTTPException(status_code=404, detail="Uploaded object not found in storage")
        verified_size = int(props.get("size") or 0)
        if verified_size != payload["file_size"]:
            raise HTTPException(400, "Incomplete upload")

        try:
            doc = await service.register_uploaded_document(
                knowledge_base_id=knowledge_base_id,
                organization_id=organization_id,
                document_id=document_id,
                storage_key=key,
                filename=filename,
                verified_size=verified_size,
                uploaded_by_user_id=current_user.user_id,
                content_type=token_content_type or props.get("content_type"),
                file_hash=None,  # advisory dedup deferred (server never sees the bytes on the direct path)
                metadata={"content_md5": advisory_md5} if advisory_md5 else None,
            )
        except DocumentAccessDeniedError:
            raise HTTPException(status_code=403, detail="Access denied")
        except KnowledgeBaseQuotaExceededError as e:
            _raise_kb_quota_denied(e)
        except DocumentValidationError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except DocumentServiceError as e:
            raise HTTPException(status_code=500, detail=str(e))
        return doc


@router.get("/{knowledge_base_id}/documents/{document_id}", response_model=DocumentResponse)
async def get_document(
    knowledge_base_id: UUID,
    document_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    service: DocumentService = Depends(get_doc_service)
):
    """Get document details."""
    organization_id = current_user.current_organization_id

    try:
        doc = await service.get_document(
            document_id=document_id,
            organization_id=organization_id
        )
        return doc
    except DocumentNotFoundError:
        raise HTTPException(status_code=404, detail="Document not found")


@router.get("/{knowledge_base_id}/documents/{document_id}/status")
async def get_document_status(
    knowledge_base_id: UUID,
    document_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    service: DocumentService = Depends(get_doc_service)
):
    """Get document processing status."""
    organization_id = current_user.current_organization_id

    try:
        status = await service.get_document_status(
            document_id=document_id,
            organization_id=organization_id
        )
        return status
    except DocumentNotFoundError:
        raise HTTPException(status_code=404, detail="Document not found")


@router.delete("/{knowledge_base_id}/documents/{document_id}", status_code=204)
async def delete_document(
    knowledge_base_id: UUID,
    document_id: UUID,
    delete_file: bool = Query(True),
    current_user: AuthResult = Depends(organization_admin_required),
    service: DocumentService = Depends(get_doc_service)
):
    """Delete a document (requires admin/owner role)."""
    organization_id = current_user.current_organization_id

    try:
        await service.delete_document(
            document_id=document_id,
            organization_id=organization_id,
            delete_file=delete_file
        )
        return None
    except DocumentNotFoundError:
        raise HTTPException(status_code=404, detail="Document not found")


@router.post("/{knowledge_base_id}/documents/{document_id}/retry", response_model=DocumentResponse)
async def retry_document_processing(
    knowledge_base_id: UUID,
    document_id: UUID,
    current_user: AuthResult = Depends(organization_admin_required),
    service: DocumentService = Depends(get_doc_service)
):
    """Retry processing a failed document."""
    organization_id = current_user.current_organization_id

    try:
        doc = await service.retry_failed_document(
            document_id=document_id,
            organization_id=organization_id
        )
        return doc
    except DocumentNotFoundError:
        raise HTTPException(status_code=404, detail="Document not found")
    except DocumentValidationError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{knowledge_base_id}/documents/{document_id}/chunks")
async def get_document_chunks(
    knowledge_base_id: UUID,
    document_id: UUID,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: AuthResult = Depends(organization_admin_required),
    service: DocumentService = Depends(get_doc_service)
):
    """Get chunks for a document."""
    organization_id = current_user.current_organization_id

    try:
        chunks = await service.get_document_chunks(
            document_id=document_id,
            organization_id=organization_id,
            limit=limit,
            offset=offset
        )
        return {"chunks": chunks, "count": len(chunks)}
    except DocumentNotFoundError:
        raise HTTPException(status_code=404, detail="Document not found")


# ==================== Search Endpoints ====================

@router.post("/{knowledge_base_id}/search", response_model=SearchResultResponse)
async def search_knowledge_base(
    knowledge_base_id: UUID,
    request_data: SearchRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    service: SearchService = Depends(get_search_service)
):
    """
    Perform semantic search on a knowledge base.

    Uses vector similarity to find relevant chunks.
    """
    organization_id = current_user.current_organization_id

    try:
        results = await service.search(
            knowledge_base_id=knowledge_base_id,
            organization_id=organization_id,
            query=request_data.query,
            top_k=request_data.top_k,
            min_score=request_data.min_score,
            filters=request_data.filters,
            include_content=request_data.include_content,
            include_metadata=request_data.include_metadata
        )
    except SearchAccessDeniedError:
        raise HTTPException(status_code=403, detail="Access denied")
    except EmbeddingError as e:
        raise HTTPException(status_code=500, detail=f"Embedding error: {str(e)}")
    except SearchServiceError as e:
        raise HTTPException(status_code=500, detail=str(e))
    return results


@router.post("/search", response_model=Dict[str, Any])
async def search_multiple_knowledge_bases(
    request_data: MultiSearchRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    service: SearchService = Depends(get_search_service)
):
    """
    Search across multiple knowledge bases.

    Returns combined results sorted by relevance.
    """
    organization_id = current_user.current_organization_id

    try:
        results = await service.search_multiple(
            knowledge_base_ids=request_data.knowledge_base_ids,
            organization_id=organization_id,
            query=request_data.query,
            top_k=request_data.top_k,
            min_score=request_data.min_score
        )
    except EmbeddingError as e:
        raise HTTPException(status_code=500, detail=f"Embedding error: {str(e)}")
    except SearchServiceError as e:
        raise HTTPException(status_code=500, detail=str(e))
    return results


@router.post("/{knowledge_base_id}/hybrid-search", response_model=Dict[str, Any])
async def hybrid_search_knowledge_base(
    knowledge_base_id: UUID,
    request_data: HybridSearchRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    service: SearchService = Depends(get_search_service)
):
    """
    Perform hybrid search combining keyword and semantic search.
    """
    organization_id = current_user.current_organization_id

    try:
        results = await service.hybrid_search(
            knowledge_base_id=knowledge_base_id,
            organization_id=organization_id,
            query=request_data.query,
            top_k=request_data.top_k,
            keyword_weight=request_data.keyword_weight,
            semantic_weight=request_data.semantic_weight,
            min_score=request_data.min_score,
            filters=request_data.filters
        )
    except SearchAccessDeniedError:
        raise HTTPException(status_code=403, detail="Access denied")
    except EmbeddingError as e:
        raise HTTPException(status_code=500, detail=f"Embedding error: {str(e)}")
    except SearchServiceError as e:
        raise HTTPException(status_code=500, detail=str(e))
    return results


@router.post("/{knowledge_base_id}/retrieve-context")
async def retrieve_context_for_rag(
    knowledge_base_id: UUID,
    request_data: RetrieveContextRequest,
    current_user: AuthResult = Depends(organization_admin_required),
    service: SearchService = Depends(get_search_service)
):
    """
    Retrieve formatted context for RAG (Retrieval-Augmented Generation).

    Returns concatenated chunks formatted for LLM context.
    """
    organization_id = current_user.current_organization_id

    try:
        context = await service.retrieve_context(
            knowledge_base_id=knowledge_base_id,
            organization_id=organization_id,
            query=request_data.query,
            max_tokens=request_data.max_tokens,
            top_k=request_data.top_k,
            min_score=request_data.min_score
        )
    except SearchAccessDeniedError:
        raise HTTPException(status_code=403, detail="Access denied")
    except EmbeddingError as e:
        raise HTTPException(status_code=500, detail=f"Embedding error: {str(e)}")
    except SearchServiceError as e:
        raise HTTPException(status_code=500, detail=str(e))
    return {"context": context, "query": request_data.query}


# ==================== Info Endpoints ====================

@router.get("/info/supported-file-types")
async def get_supported_file_types():
    """Get list of supported file types for document upload."""
    return {
        "supported_types": list(SUPPORTED_FILE_TYPES.keys()),
        "max_file_size_bytes": MAX_FILE_SIZE_BYTES,
        "max_file_size_mb": MAX_FILE_SIZE_BYTES / (1024 * 1024)
    }
