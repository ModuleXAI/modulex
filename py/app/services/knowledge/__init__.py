"""
Knowledge Base Services

Provides services for the Native Knowledge Base system:
- KnowledgeBaseService: CRUD operations for knowledge bases
- DocumentService: Document upload and lifecycle management
- SearchService: Vector similarity search and retrieval
- StorageBackend: File storage abstraction (local disk or PostgreSQL)

Example:
    from app.services.knowledge import (
        KnowledgeBaseService,
        DocumentService,
        SearchService,
        get_storage_backend
    )

    # Create knowledge base
    kb_service = KnowledgeBaseService(db)
    kb = await kb_service.create_knowledge_base(
        organization_id="org_123",
        name="Product Docs",
        created_by_user_id="user_456"
    )

    # Upload document
    doc_service = DocumentService(db)
    doc = await doc_service.upload_document(
        knowledge_base_id=kb["id"],
        organization_id="org_123",
        file_content=file_bytes,
        filename="manual.pdf",
        uploaded_by_user_id="user_456"
    )

    # Search
    search_service = SearchService(db)
    results = await search_service.search(
        knowledge_base_id=kb["id"],
        organization_id="org_123",
        query="how to install"
    )

Author: ModuleX Team
Date: 2025-01-XX
"""

from app.services.knowledge.storage_service import (
    StorageBackend,
    LocalStorageBackend,
    get_storage_backend,
    reset_storage_backend
)

from app.services.knowledge.knowledge_base_service import (
    KnowledgeBaseService,
    KnowledgeBaseServiceError,
    KnowledgeBaseNotFoundError,
    KnowledgeBaseAccessDeniedError,
    KnowledgeBaseValidationError,
    KnowledgeBaseQuotaExceededError,
    NoEmbeddingCredentialError,
    DEFAULT_EMBEDDING_CONFIG,
    DEFAULT_CHUNKING_CONFIG
)

from app.services.knowledge.document_service import (
    DocumentService,
    DocumentServiceError,
    DocumentNotFoundError,
    DocumentAccessDeniedError,
    DocumentValidationError,
    DocumentProcessingError,
    SUPPORTED_FILE_TYPES,
    MAX_FILE_SIZE_BYTES
)

from app.services.knowledge.search_service import (
    SearchService,
    SearchServiceError,
    SearchAccessDeniedError,
    EmbeddingError
)

__all__ = [
    # Storage
    "StorageBackend",
    "LocalStorageBackend",
    "get_storage_backend",
    "reset_storage_backend",

    # Knowledge Base Service
    "KnowledgeBaseService",
    "KnowledgeBaseServiceError",
    "KnowledgeBaseNotFoundError",
    "KnowledgeBaseAccessDeniedError",
    "KnowledgeBaseValidationError",
    "KnowledgeBaseQuotaExceededError",
    "NoEmbeddingCredentialError",
    "DEFAULT_EMBEDDING_CONFIG",
    "DEFAULT_CHUNKING_CONFIG",

    # Document Service
    "DocumentService",
    "DocumentServiceError",
    "DocumentNotFoundError",
    "DocumentAccessDeniedError",
    "DocumentValidationError",
    "DocumentProcessingError",
    "SUPPORTED_FILE_TYPES",
    "MAX_FILE_SIZE_BYTES",

    # Search Service
    "SearchService",
    "SearchServiceError",
    "SearchAccessDeniedError",
    "EmbeddingError"
]
