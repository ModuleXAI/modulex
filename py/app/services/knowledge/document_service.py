"""
Document Service for Knowledge Base

Handles document upload, processing, and lifecycle management.
Integrates with storage backend and background job queue for ingestion.

Example:
    service = DocumentService(db)

    # Upload document
    doc = await service.upload_document(
        knowledge_base_id=kb_id,
        file_content=file_bytes,
        filename="manual.pdf",
        uploaded_by_user_id=user_id
    )

    # Check processing status
    status = await service.get_document_status(doc.id)

Author: ModuleX Team
Date: 2025-01-XX
"""

import uuid
import hashlib
import logging
import mimetypes
from typing import Dict, List, Optional, Any, BinaryIO
from datetime import datetime
from pathlib import Path
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, update, delete, func
from sqlalchemy.exc import IntegrityError

from app.models.knowledge_base import KnowledgeBase, KBDocument, KBChunk
from app.services.knowledge.storage_service import get_storage_backend
# Canonical filename sanitizer, shared with the Files product (re-exported below for callers that
# import it from this module).
from app.services.storage.keys import sanitize_filename  # noqa: F401

# Import central limits from knowledge_base_service
from app.services.knowledge.knowledge_base_service import (
    MAX_FILE_SIZE_BYTES,
    MIN_FILE_SIZE_BYTES,
    MAX_DOCUMENTS_PER_KB,
    ALLOWED_FILE_TYPES,
    KnowledgeBaseQuotaExceededError,
    KnowledgeBaseValidationError,
)


class DocumentServiceError(Exception):
    """Base exception for document service errors."""


class DocumentNotFoundError(DocumentServiceError):
    """Raised when document is not found."""


class DocumentAccessDeniedError(DocumentServiceError):
    """Raised when access to document is denied."""


class DocumentValidationError(DocumentServiceError):
    """Raised when document validation fails."""


class DocumentProcessingError(DocumentServiceError):
    """Raised when document processing fails."""


# Supported file types with their MIME types
SUPPORTED_FILE_TYPES = {
    "pdf": ["application/pdf"],
    "docx": ["application/vnd.openxmlformats-officedocument.wordprocessingml.document"],
    "doc": ["application/msword"],
    "txt": ["text/plain"],
    "md": ["text/markdown", "text/x-markdown"],
    "html": ["text/html"],
    "csv": ["text/csv"],
    "json": ["application/json"],
    "xlsx": ["application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"],
    "pptx": ["application/vnd.openxmlformats-officedocument.presentationml.presentation"]
}


logger = logging.getLogger(__name__)


def build_document_storage_key(
    organization_id: str,
    knowledge_base_id: Any,
    document_id: Any,
    filename: str,
) -> str:
    """Server-minted, org-prefixed blob key for a KB document: {org}/{kb}/{doc}/{safe_name}.

    The org+KB prefix is the tenancy anchor — register/finalize re-validates it against the
    caller's org before creating the row (mirrors the direct-upload key-ownership check).
    """
    return f"{organization_id}/{knowledge_base_id}/{document_id}/{sanitize_filename(filename)}"


class DocumentService:
    """
    Service for managing knowledge base documents.

    Handles:
    - Document upload and storage
    - Processing status tracking
    - Document lifecycle management
    - Background job scheduling for ingestion
    """

    def __init__(self, db: AsyncSession):
        """
        Initialize document service.

        Args:
            db: Database session
        """
        self.db = db
        self.storage = get_storage_backend()

    # ==================== Validation ====================

    async def _validate_knowledge_base_access(
        self,
        knowledge_base_id: uuid.UUID,
        organization_id: str
    ) -> KnowledgeBase:
        """Validate organization has access to knowledge base."""
        result = await self.db.execute(
            select(KnowledgeBase).where(
                and_(
                    KnowledgeBase.id == knowledge_base_id,
                    KnowledgeBase.organization_id == uuid.UUID(organization_id)
                )
            )
        )
        kb = result.scalar_one_or_none()

        if not kb:
            raise DocumentAccessDeniedError(
                f"Knowledge base not found or access denied: {knowledge_base_id}"
            )

        return kb

    async def _validate_document_access(
        self,
        document_id: uuid.UUID,
        organization_id: str
    ) -> KBDocument:
        """Validate organization has access to document via its knowledge base."""
        result = await self.db.execute(
            select(KBDocument)
            .join(KnowledgeBase, KBDocument.knowledge_base_id == KnowledgeBase.id)
            .where(
                and_(
                    KBDocument.id == document_id,
                    KnowledgeBase.organization_id == uuid.UUID(organization_id)
                )
            )
        )
        doc = result.scalar_one_or_none()

        if not doc:
            raise DocumentNotFoundError(
                f"Document not found or access denied: {document_id}"
            )

        return doc

    async def _check_document_quota(self, knowledge_base_id: uuid.UUID) -> None:
        """
        Check if knowledge base can accept more documents.

        Raises:
            KnowledgeBaseQuotaExceededError: If document limit exceeded
        """
        count_result = await self.db.execute(
            select(func.count(KBDocument.id)).where(
                KBDocument.knowledge_base_id == knowledge_base_id
            )
        )
        current_count = count_result.scalar() or 0

        if current_count >= MAX_DOCUMENTS_PER_KB:
            raise KnowledgeBaseQuotaExceededError(
                f"Document limit exceeded. "
                f"Maximum {MAX_DOCUMENTS_PER_KB} documents per knowledge base. "
                f"You currently have {current_count}. "
                f"Please delete some documents before adding new ones."
            )

    async def _enforce_plan_storage_limits(
        self, organization_id: str, knowledge_base_id: uuid.UUID, file_size: int
    ) -> None:
        """Check the configured file and workspace limits before storing a document."""
        from app.services.workspace_policy import workspace_policy
        from app.core.entitlements import interpret_limit, BLOCKED, METERED, UNLIMITED

        storage = workspace_policy().get("storage") or {}

        size_state = interpret_limit(storage, "max_file_size_bytes")
        if size_state == BLOCKED:
            effective_max = 0
        elif size_state == METERED:
            effective_max = int(storage["max_file_size_bytes"])
        elif size_state == UNLIMITED:
            effective_max = None  # no per-file cap
        else:  # NOT_METERED → legacy default ceiling
            effective_max = MAX_FILE_SIZE_BYTES
        if effective_max is not None and file_size > effective_max:
            raise KnowledgeBaseQuotaExceededError(
                f"File exceeds this installation's per-file limit of {effective_max / (1024 * 1024):.0f} MB "
                f"(file is {file_size / (1024 * 1024):.1f} MB).",
                quota_key="max_file_size_bytes",
                limit=effective_max,
                current=file_size,
            )

        # 2) Documents per knowledge base.
        docs_state = interpret_limit(storage, "docs_per_kb")
        if docs_state in (BLOCKED, METERED):
            docs_cap = 0 if docs_state == BLOCKED else int(storage["docs_per_kb"])
            count = (await self.db.execute(
                select(func.count(KBDocument.id)).where(
                    KBDocument.knowledge_base_id == knowledge_base_id
                )
            )).scalar() or 0
            if count >= docs_cap:
                raise KnowledgeBaseQuotaExceededError(
                    f"This workspace allows {docs_cap} document(s) per knowledge base "
                    f"(you have {count}). Delete some or contact the installation operator.",
                    quota_key="docs_per_kb",
                    limit=docs_cap,
                    current=count,
                )

        # 3) Total organization storage — the SHARED organizations.storage_used_bytes counter, which
        #    covers BOTH knowledge-base documents and the Files product (one org-wide total, not a
        #    per-subsystem figure). This is a reject-before-upload ADVISORY pre-check; the race-safe
        #    gate is the atomic reserve_storage_bytes() performed inside the document-creation
        #    transaction. The cap honours the per-org custom_storage_limit_gb override.
        from app.services.storage.accounting import advisory_used_bytes
        from app.services.storage.quota import resolve_storage_cap_bytes

        bytes_cap = await resolve_storage_cap_bytes(self.db, organization_id)
        if bytes_cap is not None:  # None => unlimited (skip); 0 => blocked (always exceeds)
            used = await advisory_used_bytes(self.db, organization_id)
            if used + file_size > bytes_cap:
                raise KnowledgeBaseQuotaExceededError(
                    f"The workspace storage limit of {bytes_cap / (1024 ** 3):.1f} GB would be exceeded "
                    f"(currently using {used / (1024 ** 3):.2f} GB). "
                    f"Delete documents or contact the installation operator.",
                    quota_key="storage_bytes",
                    limit=bytes_cap,
                    current=used,
                )

    async def _reserve_storage_for_new_document(
        self,
        organization_id: str,
        file_size: Optional[int],
        storage_path: Optional[str],
    ) -> None:
        """Authoritative, race-safe storage gate for a document being created.

        Checks the cap and increments the SHARED ``organizations.storage_used_bytes`` counter — which
        covers knowledge-base documents AND the Files product — in ONE statement inside the current
        transaction, so two concurrent uploads cannot both slip past the limit.
        ``_enforce_plan_storage_limits`` is only an advisory reject-before-upload pre-check; THIS is
        the real gate.

        On breach: rolls back the pending document row, best-effort deletes the already-uploaded
        object OUTSIDE the transaction (compensating delete), then raises — the storage error is
        never masked by a cleanup failure.
        """
        from app.services.storage.accounting import reserve_storage_bytes
        from app.services.storage.quota import resolve_storage_cap_bytes

        size = int(file_size or 0)
        cap = await resolve_storage_cap_bytes(self.db, organization_id)
        if await reserve_storage_bytes(self.db, organization_id, size, cap):
            return

        await self.db.rollback()
        if storage_path:
            try:
                await self.storage.delete(storage_path)
            except Exception as e:  # noqa: BLE001 — must never mask the quota denial
                logger.warning(
                    "Compensating delete failed for %s after a storage-quota denial: %s",
                    storage_path, e,
                )
        raise KnowledgeBaseQuotaExceededError(
            f"The workspace storage limit of {(cap or 0) / (1024 ** 3):.1f} GB would be exceeded by "
            f"this file. Delete documents or contact the installation operator.",
            quota_key="storage_bytes",
            limit=cap,
            current=await advisory_used_bytes(self.db, organization_id),
        )

    def _get_file_type(self, filename: str, content_type: Optional[str] = None) -> str:
        """
        Determine file type from filename and content type.

        Args:
            filename: Original filename
            content_type: Optional MIME type

        Returns:
            File type string (e.g., "pdf", "docx")

        Raises:
            DocumentValidationError: If file type not supported
        """
        # Get extension from filename
        ext = Path(filename).suffix.lower().lstrip(".")

        if ext in SUPPORTED_FILE_TYPES:
            return ext

        # Try to determine from content type
        if content_type:
            for file_type, mime_types in SUPPORTED_FILE_TYPES.items():
                if content_type in mime_types:
                    return file_type

        raise DocumentValidationError(
            f"Unsupported file type: {ext}. "
            f"Supported types: {', '.join(SUPPORTED_FILE_TYPES.keys())}"
        )

    def _compute_file_hash(self, content: bytes) -> str:
        """Compute SHA256 hash of file content."""
        return hashlib.sha256(content).hexdigest()

    # ==================== Upload ====================

    async def upload_document(
        self,
        knowledge_base_id: uuid.UUID,
        organization_id: str,
        file_content: bytes,
        filename: str,
        uploaded_by_user_id: str,
        content_type: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        queue_processing: bool = True
    ) -> Dict[str, Any]:
        """
        Upload a document to a knowledge base.

        Args:
            knowledge_base_id: Target knowledge base ID
            organization_id: Organization ID for access control
            file_content: File content as bytes
            filename: Original filename
            uploaded_by_user_id: User ID who uploads the document
            content_type: Optional MIME type
            metadata: Optional custom metadata
            queue_processing: Whether to queue for background processing

        Returns:
            Created document dictionary

        Raises:
            DocumentAccessDeniedError: If KB access denied
            DocumentValidationError: If file validation fails
            KnowledgeBaseQuotaExceededError: If document limit exceeded
        """
        # Validate access
        kb = await self._validate_knowledge_base_access(knowledge_base_id, organization_id)

        # Validate file size (empty file = malformed input → 400)
        file_size = len(file_content)
        if file_size < MIN_FILE_SIZE_BYTES:
            raise DocumentValidationError("File is empty.")

        await self._enforce_plan_storage_limits(organization_id, knowledge_base_id, file_size)

        file_type = self._get_file_type(filename, content_type)
        file_hash = self._compute_file_hash(file_content)

        # Check for duplicate (same hash in same KB)
        existing = await self.db.execute(
            select(KBDocument).where(
                and_(
                    KBDocument.knowledge_base_id == knowledge_base_id,
                    KBDocument.file_hash == file_hash
                )
            )
        )
        if existing.scalar_one_or_none():
            raise DocumentValidationError(
                f"Duplicate file: A document with the same content already exists in this knowledge base"
            )

        # Generate document ID
        doc_id = uuid.uuid4()

        # Build storage path: org_id/kb_id/doc_id/filename
        storage_path = f"{organization_id}/{knowledge_base_id}/{doc_id}/{filename}"

        # Upload to storage
        full_path = await self.storage.upload(
            file_content=file_content,
            path=storage_path,
            content_type=content_type
        )

        # Create document record
        doc = KBDocument(
            id=doc_id,
            knowledge_base_id=knowledge_base_id,
            filename=filename,
            file_type=file_type,
            file_size_bytes=file_size,
            file_hash=file_hash,
            storage_path=full_path,
            status="pending",
            uploaded_by_user_id=uuid.UUID(uploaded_by_user_id),
            doc_metadata=metadata or {}
        )

        self.db.add(doc)
        # Authoritative, race-safe storage gate: cap check + shared-counter increment in the SAME
        # transaction as the INSERT (the earlier plan-limit check is advisory only). Rolls back and
        # compensating-deletes the uploaded object on breach.
        await self._reserve_storage_for_new_document(organization_id, file_size, full_path)
        await self.db.commit()
        await self.db.refresh(doc)

        # Invalidate knowledge bases cache (document count changed)
        from app.core.redis_client import redis_client
        await redis_client.delete_knowledge_bases_cache(organization_id)

        # Queue for processing
        if queue_processing:
            await self._queue_document_processing(doc_id, knowledge_base_id)

        return self._doc_to_dict(doc)

    async def register_uploaded_document(
        self,
        knowledge_base_id: uuid.UUID,
        organization_id: str,
        document_id: uuid.UUID,
        storage_key: str,
        filename: str,
        verified_size: int,
        uploaded_by_user_id: str,
        content_type: Optional[str] = None,
        file_hash: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        queue_processing: bool = True,
    ) -> Dict[str, Any]:
        """
        Finalize a DIRECT-to-storage upload.

        Creates the KBDocument row from already-uploaded coordinates (the server never reads the
        bytes) and enqueues the SAME ``ingest_document`` task. The object is assumed already
        verified by the caller (``get_blob_properties`` → ``verified_size``). Mirrors
        ``upload_document`` for everything except the byte path.

        Idempotent on ``document_id``: a re-register returns the existing row without a second
        insert (so the API-layer base charge, idempotent on the doc id, is never double-applied).

        Raises:
            DocumentAccessDeniedError: KB not in this org.
            DocumentValidationError: key not under this org/KB prefix, empty file, or bad file type.
            KnowledgeBaseQuotaExceededError: verified size over plan storage limits.
        """
        # Org-scoped KB access (tenant boundary), same as the buffered path.
        await self._validate_knowledge_base_access(knowledge_base_id, organization_id)

        # Defense-in-depth: the server-minted key MUST live under this org+KB prefix
        # (blocks a smuggled cross-tenant key even though the token is already org-checked upstream).
        normalized_key = storage_key
        if normalized_key.startswith("local://"):
            normalized_key = normalized_key[len("local://"):]
        expected_prefix = f"{organization_id}/{knowledge_base_id}/"
        if not normalized_key.startswith(expected_prefix):
            raise DocumentValidationError(
                "Storage key does not belong to this organization/knowledge base"
            )

        # Idempotent: if the row already exists (register retry), return it — no re-insert.
        existing_result = await self.db.execute(
            select(KBDocument)
            .join(KnowledgeBase, KBDocument.knowledge_base_id == KnowledgeBase.id)
            .where(
                and_(
                    KBDocument.id == document_id,
                    KnowledgeBase.organization_id == uuid.UUID(organization_id),
                )
            )
        )
        existing = existing_result.scalar_one_or_none()
        if existing is not None:
            return self._doc_to_dict(existing)

        # Verified size must be non-empty and within plan limits (reject-before-write).
        if verified_size < MIN_FILE_SIZE_BYTES:
            raise DocumentValidationError("File is empty.")
        await self._enforce_plan_storage_limits(organization_id, knowledge_base_id, verified_size)

        file_type = self._get_file_type(filename, content_type)
        storage_path = self.storage.persisted_path(normalized_key)

        doc = KBDocument(
            id=document_id,
            knowledge_base_id=knowledge_base_id,
            filename=filename,
            file_type=file_type,
            file_size_bytes=verified_size,
            # Advisory only on the direct path (matches upload_document_stream's file_hash=None);
            # no strict pre-insert dedup because the server never sees the bytes.
            file_hash=file_hash,
            storage_path=storage_path,
            status="pending",
            uploaded_by_user_id=uuid.UUID(uploaded_by_user_id),
            doc_metadata=metadata or {},
        )
        self.db.add(doc)
        try:
            # Authoritative, race-safe storage gate (same as the buffered path): cap check +
            # shared-counter increment inside this transaction. The client already PUT the bytes, so
            # a breach compensating-deletes that object before raising.
            #
            # This call MUST stay inside the try: it issues DB work and this session has autoflush
            # ON, so the pending INSERT above is flushed HERE. A concurrent register for the same
            # (deterministic, token-derived) document_id therefore surfaces its duplicate-key
            # IntegrityError at this point rather than at commit() — outside the try it would turn
            # the idempotent "return the existing row" race into a 500.
            await self._reserve_storage_for_new_document(
                organization_id, verified_size, storage_path
            )
            await self.db.commit()
        except IntegrityError:
            # Race: a concurrent register for the same document_id won. Return the winner.
            await self.db.rollback()
            winner_result = await self.db.execute(
                select(KBDocument).where(KBDocument.id == document_id)
            )
            winner = winner_result.scalar_one_or_none()
            if winner is not None:
                return self._doc_to_dict(winner)
            raise
        await self.db.refresh(doc)

        # Invalidate knowledge bases cache (document count changed).
        from app.core.redis_client import redis_client
        await redis_client.delete_knowledge_bases_cache(organization_id)

        # Queue for processing — the SAME procrastinate task the buffered path uses.
        if queue_processing:
            await self._queue_document_processing(document_id, knowledge_base_id)

        return self._doc_to_dict(doc)

    async def upload_document_stream(
        self,
        knowledge_base_id: uuid.UUID,
        organization_id: str,
        file_stream: BinaryIO,
        filename: str,
        uploaded_by_user_id: str,
        file_size: Optional[int] = None,
        content_type: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        queue_processing: bool = True
    ) -> Dict[str, Any]:
        """
        Upload a document from a stream (for large files).

        Args:
            knowledge_base_id: Target knowledge base ID
            organization_id: Organization ID
            file_stream: File-like object to read from
            filename: Original filename
            uploaded_by_user_id: User ID
            file_size: Optional known file size for validation
            content_type: Optional MIME type
            metadata: Optional custom metadata
            queue_processing: Whether to queue for processing

        Returns:
            Created document dictionary

        Raises:
            KnowledgeBaseQuotaExceededError: If document limit exceeded
        """
        # Validate access
        kb = await self._validate_knowledge_base_access(knowledge_base_id, organization_id)

        # Check document quota before upload
        await self._check_document_quota(knowledge_base_id)

        # Validate file size if known
        if file_size:
            if file_size < MIN_FILE_SIZE_BYTES:
                raise DocumentValidationError("File is empty.")
            if file_size > MAX_FILE_SIZE_BYTES:
                max_mb = MAX_FILE_SIZE_BYTES / (1024 * 1024)
                file_mb = file_size / (1024 * 1024)
                raise DocumentValidationError(
                    f"File too large: {file_mb:.1f} MB. Maximum allowed: {max_mb:.0f} MB."
                )

        file_type = self._get_file_type(filename, content_type)

        # Generate document ID
        doc_id = uuid.uuid4()

        # Build storage path
        storage_path = f"{organization_id}/{knowledge_base_id}/{doc_id}/{filename}"

        # Upload stream to storage
        full_path = await self.storage.upload_stream(
            file_stream=file_stream,
            path=storage_path,
            content_type=content_type
        )

        # Create document record (hash will be computed during processing)
        doc = KBDocument(
            id=doc_id,
            knowledge_base_id=knowledge_base_id,
            filename=filename,
            file_type=file_type,
            file_size_bytes=file_size,
            file_hash=None,  # Computed during processing
            storage_path=full_path,
            status="pending",
            uploaded_by_user_id=uuid.UUID(uploaded_by_user_id),
            doc_metadata=metadata or {}
        )

        self.db.add(doc)
        # Authoritative, race-safe storage gate: cap check + shared-counter increment in the SAME
        # transaction as the INSERT (the earlier plan-limit check is advisory only). Rolls back and
        # compensating-deletes the uploaded object on breach.
        await self._reserve_storage_for_new_document(organization_id, file_size, full_path)
        await self.db.commit()
        await self.db.refresh(doc)

        # Invalidate knowledge bases cache (document count changed)
        from app.core.redis_client import redis_client
        await redis_client.delete_knowledge_bases_cache(organization_id)

        # Queue for processing
        if queue_processing:
            await self._queue_document_processing(doc_id, knowledge_base_id)

        return self._doc_to_dict(doc)

    async def _queue_document_processing(
        self,
        document_id: uuid.UUID,
        knowledge_base_id: uuid.UUID
    ) -> None:
        """
        Queue document for background processing.

        Args:
            document_id: Document ID
            knowledge_base_id: Knowledge base ID
        """
        try:
            from app.workers.procrastinate_app import defer_task

            await defer_task("ingest_document", document_id=str(document_id),
                             knowledge_base_id=str(knowledge_base_id))
        except Exception:
            logger.error("Unable to enqueue document")
            # Mark the already-committed 'pending' row as failed so the stuck document is
            # visible to the user and retryable via the admin retry endpoint
            # (retry_failed_document requires status == "failed"). The message is SANITIZED
            # on purpose: the raw exception may carry a DSN/credential, so it is only logged
            # above (redacted at the log layer), never persisted to this admin-visible field.
            try:
                await self.db.execute(
                    update(KBDocument)
                    .where(KBDocument.id == document_id)
                    .values(status="failed", error_message="Queueing failed; see server logs")
                )
                await self.db.commit()
            except Exception:
                # Never let failure-bookkeeping mask the original enqueue failure.
                logger.exception("Failed to mark document %s as failed after enqueue error", document_id)

    # ==================== CRUD ====================

    async def get_document(
        self,
        document_id: uuid.UUID,
        organization_id: str
    ) -> Dict[str, Any]:
        """
        Get document by ID.

        Args:
            document_id: Document ID
            organization_id: Organization ID

        Returns:
            Document dictionary

        Raises:
            DocumentNotFoundError: If not found
        """
        doc = await self._validate_document_access(document_id, organization_id)
        return self._doc_to_dict(doc)

    async def list_documents(
        self,
        knowledge_base_id: uuid.UUID,
        organization_id: str,
        status: Optional[str] = None,
        limit: int = 100,
        offset: int = 0
    ) -> List[Dict[str, Any]]:
        """
        List documents in a knowledge base.

        Args:
            knowledge_base_id: Knowledge base ID
            organization_id: Organization ID
            status: Optional filter by status
            limit: Max results
            offset: Pagination offset

        Returns:
            List of document dictionaries
        """
        # Validate KB access
        await self._validate_knowledge_base_access(knowledge_base_id, organization_id)

        query = select(KBDocument).where(
            KBDocument.knowledge_base_id == knowledge_base_id
        )

        if status:
            query = query.where(KBDocument.status == status)

        query = query.order_by(KBDocument.created_at.desc())
        query = query.limit(limit).offset(offset)

        result = await self.db.execute(query)
        docs = result.scalars().all()

        return [self._doc_to_dict(doc) for doc in docs]

    async def delete_document(
        self,
        document_id: uuid.UUID,
        organization_id: str,
        delete_file: bool = True
    ) -> bool:
        """
        Delete a document and its chunks.

        Deletion order (children first):
        1. kb_chunks - Delete all chunks for this document
        2. kb_documents - Delete the document itself

        Args:
            document_id: Document ID
            organization_id: Organization ID
            delete_file: Whether to delete the file from storage

        Returns:
            True if deleted

        Raises:
            DocumentNotFoundError: If not found
        """
        doc = await self._validate_document_access(document_id, organization_id)
        # Capture the billed size BEFORE the row goes away so we can release it from the shared
        # org storage counter below.
        released_bytes = int(doc.file_size_bytes or 0)

        # Delete file from storage
        if delete_file and doc.storage_path:
            try:
                await self.storage.delete(doc.storage_path)
            except Exception:
                pass  # Ignore storage errors

        # Step 1: Delete all chunks for this document
        await self.db.execute(
            delete(KBChunk).where(KBChunk.document_id == document_id)
        )

        # Step 2: Delete the document
        await self.db.execute(
            delete(KBDocument).where(KBDocument.id == document_id)
        )

        # Release the freed bytes from the SHARED org storage counter, in the SAME transaction as
        # the row delete so a failed commit cannot leave the counter drifted.
        from app.services.storage.accounting import release_storage_bytes
        await release_storage_bytes(self.db, organization_id, released_bytes)

        await self.db.commit()

        # Invalidate knowledge bases cache (document count changed)
        from app.core.redis_client import redis_client
        await redis_client.delete_knowledge_bases_cache(organization_id)

        return True

    async def bulk_delete_documents(
        self,
        document_ids: List[uuid.UUID],
        organization_id: str,
        delete_files: bool = True
    ) -> Dict[str, Any]:
        """
        Delete multiple documents.

        Args:
            document_ids: List of document IDs
            organization_id: Organization ID
            delete_files: Whether to delete files from storage

        Returns:
            Result with count of deleted documents
        """
        deleted_count = 0
        errors = []

        for doc_id in document_ids:
            try:
                await self.delete_document(doc_id, organization_id, delete_files)
                deleted_count += 1
            except DocumentNotFoundError:
                errors.append(str(doc_id))
            except Exception as e:
                errors.append(f"{doc_id}: {str(e)}")

        return {
            "deleted_count": deleted_count,
            "total_requested": len(document_ids),
            "errors": errors if errors else None
        }

    # ==================== Processing Status ====================

    async def get_document_status(
        self,
        document_id: uuid.UUID,
        organization_id: str
    ) -> Dict[str, Any]:
        """
        Get document processing status.

        Args:
            document_id: Document ID
            organization_id: Organization ID

        Returns:
            Status dictionary with progress details
        """
        doc = await self._validate_document_access(document_id, organization_id)

        result = {
            "document_id": str(doc.id),
            "status": doc.status,
            "filename": doc.filename,
            "file_type": doc.file_type
        }

        if doc.status == "pending":
            result["message"] = "Waiting to be processed"

        elif doc.status == "processing":
            result["message"] = "Document is being processed"
            result["processing_started_at"] = (
                doc.processing_started_at.isoformat()
                if doc.processing_started_at else None
            )

        elif doc.status == "completed":
            result["message"] = "Processing completed successfully"
            result["processing_completed_at"] = (
                doc.processing_completed_at.isoformat()
                if doc.processing_completed_at else None
            )
            result["chunk_count"] = doc.chunk_count
            result["token_count"] = doc.token_count

        elif doc.status == "failed":
            result["message"] = "Processing failed"
            result["error"] = doc.error_message

        return result

    async def update_document_status(
        self,
        document_id: uuid.UUID,
        status: str,
        error_message: Optional[str] = None,
        chunk_count: Optional[int] = None,
        token_count: Optional[int] = None
    ) -> None:
        """
        Update document processing status (internal use).

        Args:
            document_id: Document ID
            status: New status
            error_message: Optional error message
            chunk_count: Optional chunk count
            token_count: Optional token count
        """
        update_values = {"status": status}

        if status == "processing":
            update_values["processing_started_at"] = datetime.utcnow()

        elif status == "completed":
            update_values["processing_completed_at"] = datetime.utcnow()
            if chunk_count is not None:
                update_values["chunk_count"] = chunk_count
            if token_count is not None:
                update_values["token_count"] = token_count

        elif status == "failed":
            update_values["error_message"] = error_message

        await self.db.execute(
            update(KBDocument)
            .where(KBDocument.id == document_id)
            .values(**update_values)
        )
        await self.db.commit()

    async def retry_failed_document(
        self,
        document_id: uuid.UUID,
        organization_id: str
    ) -> Dict[str, Any]:
        """
        Retry processing a failed document.

        Args:
            document_id: Document ID
            organization_id: Organization ID

        Returns:
            Updated document dictionary
        """
        doc = await self._validate_document_access(document_id, organization_id)

        if doc.status != "failed":
            raise DocumentValidationError(
                f"Document is not in failed state. Current status: {doc.status}"
            )

        # Reset status
        await self.db.execute(
            update(KBDocument)
            .where(KBDocument.id == document_id)
            .values(
                status="pending",
                error_message=None,
                processing_started_at=None,
                processing_completed_at=None
            )
        )
        await self.db.commit()

        # Queue for processing
        await self._queue_document_processing(document_id, doc.knowledge_base_id)

        return await self.get_document(document_id, organization_id)

    # ==================== Chunks ====================

    async def get_document_chunks(
        self,
        document_id: uuid.UUID,
        organization_id: str,
        limit: int = 100,
        offset: int = 0
    ) -> List[Dict[str, Any]]:
        """
        Get chunks for a document.

        Args:
            document_id: Document ID
            organization_id: Organization ID
            limit: Max results
            offset: Pagination offset

        Returns:
            List of chunk dictionaries
        """
        doc = await self._validate_document_access(document_id, organization_id)

        result = await self.db.execute(
            select(KBChunk)
            .where(KBChunk.document_id == document_id)
            .order_by(KBChunk.chunk_index)
            .limit(limit)
            .offset(offset)
        )
        chunks = result.scalars().all()

        return [self._chunk_to_dict(chunk) for chunk in chunks]

    # ==================== Helpers ====================

    def _doc_to_dict(self, doc: KBDocument) -> Dict[str, Any]:
        """Convert KBDocument model to dictionary."""
        return {
            "id": str(doc.id),
            "knowledge_base_id": str(doc.knowledge_base_id),
            "filename": doc.filename,
            "file_type": doc.file_type,
            "file_size_bytes": doc.file_size_bytes,
            "file_hash": doc.file_hash,
            "storage_path": doc.storage_path,
            "status": doc.status,
            "processing_started_at": (
                doc.processing_started_at.isoformat()
                if doc.processing_started_at else None
            ),
            "processing_completed_at": (
                doc.processing_completed_at.isoformat()
                if doc.processing_completed_at else None
            ),
            "error_message": doc.error_message,
            "chunk_count": doc.chunk_count,
            "token_count": doc.token_count,
            "metadata": doc.doc_metadata,
            "uploaded_by_user_id": str(doc.uploaded_by_user_id),
            "created_at": doc.created_at.isoformat() if doc.created_at else None
        }

    def _chunk_to_dict(self, chunk: KBChunk) -> Dict[str, Any]:
        """Convert KBChunk model to dictionary."""
        return {
            "id": str(chunk.id),
            "document_id": str(chunk.document_id),
            "chunk_index": chunk.chunk_index,
            "content": chunk.content,
            "content_preview": chunk.content_preview,
            "token_count": chunk.token_count,
            "has_embedding": chunk.has_embedding,
            "start_char": chunk.start_char,
            "end_char": chunk.end_char,
            "metadata": chunk.chunk_metadata,
            "created_at": chunk.created_at.isoformat() if chunk.created_at else None
        }
