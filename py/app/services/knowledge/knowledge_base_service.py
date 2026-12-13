"""
Knowledge Base Service

Manages CRUD operations for Knowledge Bases.
Handles creation, listing, updating, and deletion of knowledge bases.

This service works with the knowledge_bases table and integrates with:
- Storage service for document files
- Credential service for linked credentials
- Audit service for operation logging

Example:
    service = KnowledgeBaseService(db)

    # Create knowledge base
    kb = await service.create_knowledge_base(
        organization_id=org_id,
        name="Product Documentation",
        created_by_user_id=user_id
    )

    # Search across knowledge base
    results = await service.search(kb.id, query="how to install")

Author: ModuleX Team
Date: 2025-01-XX
"""

import uuid
import json
from pathlib import Path
from typing import Dict, List, Optional, Any, Tuple
from datetime import datetime
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, update, delete, func
from sqlalchemy.orm import selectinload

from app.models.knowledge_base import (
    KnowledgeBase, KBDocument, KBChunk, EMBEDDING_COLUMN_DIMENSION,
)
from app.models.credential import OrganizationIntegrationCredential
from app.models.integration import IntegrationCatalog
from .local_embeddings import LOCAL_CONFIG


class KnowledgeBaseServiceError(Exception):
    """Base exception for knowledge base service errors."""


class KnowledgeBaseNotFoundError(KnowledgeBaseServiceError):
    """Raised when knowledge base is not found."""


class KnowledgeBaseAccessDeniedError(KnowledgeBaseServiceError):
    """Raised when access to knowledge base is denied."""


class KnowledgeBaseValidationError(KnowledgeBaseServiceError):
    """Raised when validation fails."""


class NoEmbeddingCredentialError(KnowledgeBaseServiceError):
    """Raised when no embedding-capable credential is found for the organization."""


class KnowledgeBaseQuotaExceededError(KnowledgeBaseServiceError):
    """Raised when organization exceeds knowledge base quotas.

    Carries the breached entitlement key plus limit/current so the API can emit the SAME structured
    denial envelope (layer=quota) the Files product emits — keeping knowledge and Files denials
    consistent for the frontend instead of one being a plain message.
    """

    def __init__(
        self,
        message: str,
        *,
        quota_key: str = "storage",
        limit=None,
        current=None,
    ):
        super().__init__(message)
        self.quota_key = quota_key
        self.limit = limit
        self.current = current


# Default configurations
DEFAULT_EMBEDDING_CONFIG = {
    "integration_name": "openai",
    "provider_id": "openai",  # The actual LLM provider (e.g., "openai", "cohere")
    "model_id": "text-embedding-3-small",
    "credential_id": None,  # Nullable - auto-discovered if not provided
    "dimension": 1536
}

DEFAULT_CHUNKING_CONFIG = {
    "strategy": "recursive",
    "chunk_size": 1000,
    "chunk_overlap": 200,
    "separators": ["\n\n", "\n", " ", ""]
}

# ==================== Production Limits (Universal - All Plans) ====================

# File size limits
MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024  # 50 MB - hard limit for all plans
MIN_FILE_SIZE_BYTES = 1  # Minimum 1 byte (non-empty file)

# Document limits per Knowledge Base
MAX_DOCUMENTS_PER_KB = 500  # Maximum documents per knowledge base

# Chunking configuration limits (best practices for RAG)
CHUNKING_LIMITS = {
    "chunk_size": {
        "min": 100,      # Too small = loss of context
        "max": 4000,     # Too large = exceeds context windows, poor retrieval
        "default": 1000  # Sweet spot for most use cases
    },
    "chunk_overlap": {
        "min": 0,        # No overlap allowed
        "max": 500,      # Max 500 tokens overlap
        "default": 200   # 20% of default chunk_size
    },
    "overlap_ratio_max": 0.5  # Overlap cannot exceed 50% of chunk_size
}

# Embedding dimension limits
EMBEDDING_LIMITS = {
    "dimension": {
        "min": 64,       # Minimum useful dimension
        "max": 4096,     # text-embedding-3-large max
        "default": 1536  # text-embedding-3-small
    }
}

# Allowed file types for document upload
ALLOWED_FILE_TYPES = {
    "pdf", "txt", "md", "docx", "doc", "html", "csv", "json", "xlsx", "pptx"
}

# Chunking strategies
ALLOWED_CHUNKING_STRATEGIES = {"recursive", "token", "simple"}


class KnowledgeBaseService:
    """
    Service for managing knowledge bases.

    Handles:
    - CRUD operations for knowledge bases
    - Organization-scoped access control
    - Stats aggregation
    - Credential linking for workflow integration
    """

    def __init__(self, db: AsyncSession):
        """
        Initialize knowledge base service.

        Args:
            db: Database session
        """
        self.db = db

    # ==================== Validation ====================

    async def _validate_organization_access(
        self,
        knowledge_base_id: uuid.UUID,
        organization_id: str
    ) -> KnowledgeBase:
        """
        Validate that organization has access to knowledge base.

        Args:
            knowledge_base_id: Knowledge base ID
            organization_id: Organization ID

        Returns:
            KnowledgeBase object if access granted

        Raises:
            KnowledgeBaseNotFoundError: If not found
            KnowledgeBaseAccessDeniedError: If access denied
        """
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
            raise KnowledgeBaseNotFoundError(
                f"Knowledge base not found or access denied: {knowledge_base_id}"
            )

        return kb

    def _validate_embedding_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        """Validate and merge embedding configuration with defaults."""
        if not config or config.get("provider_id") == "local":
            return LOCAL_CONFIG.copy()
        merged = DEFAULT_EMBEDDING_CONFIG.copy()

        if config:
            # Validate provider_id
            valid_providers = ["openai", "cohere", "azure", "huggingface"]
            if "provider_id" in config and config["provider_id"] not in valid_providers:
                raise KnowledgeBaseValidationError(
                    f"Invalid embedding provider_id: {config['provider_id']}. "
                    f"Valid options: {valid_providers}"
                )

            # Validate dimension against the ACTUAL stored column width.
            #
            # A range check alone ([64, 4096]) is not enough: kb_chunks.embedding is a fixed-width
            # vector column, so anything other than EMBEDDING_COLUMN_DIMENSION is accepted here and
            # then fails at ingest with "expected 1536 dimensions, not N" — surfacing as a document
            # stuck in "processing" rather than a usable error. Reject it at creation instead.
            if "dimension" in config:
                dim = config["dimension"]
                if not isinstance(dim, int):
                    raise KnowledgeBaseValidationError(
                        f"Invalid embedding dimension: {dim!r}. Must be an integer."
                    )
                if dim != EMBEDDING_COLUMN_DIMENSION:
                    raise KnowledgeBaseValidationError(
                        f"Unsupported embedding dimension: {dim}. This deployment stores "
                        f"{EMBEDDING_COLUMN_DIMENSION}-dimensional vectors, so the embedding "
                        f"config must use dimension {EMBEDDING_COLUMN_DIMENSION}. "
                        f"text-embedding-3-* models support this via the `dimensions` parameter."
                    )

            merged.update(config)

        return merged

    async def _assert_embedding_credential_owned(
        self, organization_id: str, credential_id: Any
    ) -> None:
        """Ensure a caller-supplied embedding credential_id belongs to the org.

        The ingest worker later loads this credential_id and decrypts it to obtain a
        provider API key. Without this check a caller could point their KB at another
        tenant's credential and embed using that tenant's key (cross-tenant
        credential use / cost theft). Auto-discovered credentials are already
        org-scoped, so this only guards the caller-supplied path.
        """
        try:
            cred_uuid = uuid.UUID(str(credential_id))
        except (ValueError, TypeError, AttributeError):
            raise KnowledgeBaseValidationError(
                f"Invalid embedding credential_id: {credential_id}"
            )

        result = await self.db.execute(
            select(OrganizationIntegrationCredential.credential_id).where(
                OrganizationIntegrationCredential.credential_id == cred_uuid,
                OrganizationIntegrationCredential.organization_id == uuid.UUID(organization_id),
            )
        )
        if result.scalar_one_or_none() is None:
            raise KnowledgeBaseValidationError(
                f"Embedding credential {credential_id} not found for this organization"
            )

    def _validate_chunking_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        """Validate and merge chunking configuration with defaults."""
        merged = DEFAULT_CHUNKING_CONFIG.copy()

        if config:
            # Validate strategy
            if "strategy" in config and config["strategy"] not in ALLOWED_CHUNKING_STRATEGIES:
                raise KnowledgeBaseValidationError(
                    f"Invalid chunking strategy: {config['strategy']}. "
                    f"Valid options: {list(ALLOWED_CHUNKING_STRATEGIES)}"
                )

            # Validate chunk_size using production limits
            size_limits = CHUNKING_LIMITS["chunk_size"]
            if "chunk_size" in config:
                size = config["chunk_size"]
                if not isinstance(size, int) or size < size_limits["min"] or size > size_limits["max"]:
                    raise KnowledgeBaseValidationError(
                        f"Invalid chunk_size: {size}. "
                        f"Must be between {size_limits['min']} and {size_limits['max']} tokens."
                    )

            # Validate chunk_overlap using production limits
            overlap_limits = CHUNKING_LIMITS["chunk_overlap"]
            if "chunk_overlap" in config:
                overlap = config["chunk_overlap"]
                chunk_size = config.get("chunk_size", merged["chunk_size"])

                # Check absolute limits
                if not isinstance(overlap, int) or overlap < overlap_limits["min"] or overlap > overlap_limits["max"]:
                    raise KnowledgeBaseValidationError(
                        f"Invalid chunk_overlap: {overlap}. "
                        f"Must be between {overlap_limits['min']} and {overlap_limits['max']} tokens."
                    )

                # Check ratio limit (overlap cannot exceed 50% of chunk_size)
                max_overlap_for_size = int(chunk_size * CHUNKING_LIMITS["overlap_ratio_max"])
                if overlap > max_overlap_for_size:
                    raise KnowledgeBaseValidationError(
                        f"Invalid chunk_overlap: {overlap}. "
                        f"Cannot exceed {int(CHUNKING_LIMITS['overlap_ratio_max'] * 100)}% of chunk_size "
                        f"(max {max_overlap_for_size} for chunk_size={chunk_size})."
                    )

            merged.update(config)

        return merged

    # ==================== Quota Validation ====================

    async def _get_organization_max_knowledge_bases(self, organization_id: str) -> int | None:
        """Return the optional knowledge base limit for each workspace."""
        from app.services.workspace_policy import workspace_policy
        return workspace_policy()["max_knowledge_bases"]

    async def _check_knowledge_base_quota(self, organization_id: str) -> None:
        """
        Check if organization can create a new knowledge base.

        Raises:
            KnowledgeBaseQuotaExceededError: If quota exceeded
        """
        max_kbs = await self._get_organization_max_knowledge_bases(organization_id)

        # The operator may leave the number of knowledge bases unrestricted.
        if max_kbs is None:
            return

        # Count existing NON-archived knowledge bases — archiving frees quota, consistent with
        # get_organization_stats (which counts status != "archived").
        count_result = await self.db.execute(
            select(func.count(KnowledgeBase.id)).where(
                KnowledgeBase.organization_id == uuid.UUID(organization_id),
                KnowledgeBase.status != "archived",
            )
        )
        current_count = count_result.scalar() or 0

        if current_count >= max_kbs:
            raise KnowledgeBaseQuotaExceededError(
                f"Knowledge base quota exceeded. "
                f"This workspace allows {max_kbs} knowledge base(s). "
                f"You currently have {current_count}. "
                f"Remove an unused knowledge base or contact the installation operator."
            )

    async def _check_document_quota(self, knowledge_base_id: str) -> None:
        """
        Check if knowledge base can accept more documents.

        Raises:
            KnowledgeBaseQuotaExceededError: If document limit exceeded
        """
        # Count existing documents in this KB
        count_result = await self.db.execute(
            select(func.count(KBDocument.id)).where(
                KBDocument.knowledge_base_id == uuid.UUID(knowledge_base_id)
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

    @staticmethod
    def validate_file_upload(file_size: int, file_type: str) -> None:
        """
        Validate file before upload.

        Args:
            file_size: File size in bytes
            file_type: File extension (without dot)

        Raises:
            KnowledgeBaseValidationError: If validation fails
        """
        # Check file size
        if file_size < MIN_FILE_SIZE_BYTES:
            raise KnowledgeBaseValidationError("File is empty.")

        if file_size > MAX_FILE_SIZE_BYTES:
            max_mb = MAX_FILE_SIZE_BYTES / (1024 * 1024)
            file_mb = file_size / (1024 * 1024)
            raise KnowledgeBaseValidationError(
                f"File too large: {file_mb:.1f} MB. Maximum allowed: {max_mb:.0f} MB."
            )

        # Check file type
        file_type_lower = file_type.lower().lstrip(".")
        if file_type_lower not in ALLOWED_FILE_TYPES:
            raise KnowledgeBaseValidationError(
                f"Unsupported file type: {file_type}. "
                f"Allowed types: {', '.join(sorted(ALLOWED_FILE_TYPES))}"
            )

    # ==================== Embedding Credential Discovery ====================

    async def _find_embedding_credential(
        self,
        organization_id: str,
        preferred_integration_name: Optional[str] = None
    ) -> Tuple[uuid.UUID, str, str, str, int]:
        """
        Find an organization credential that supports embedding models.

        Searches for LLM provider credentials where the integration has models
        with is_embedding=true. If preferred_integration_name is provided,
        it will search for credentials matching that integration first.

        Args:
            organization_id: Organization ID
            preferred_integration_name: Optional integration name to filter by (e.g., "openai")

        Returns:
            Tuple of (credential_id, integration_name, provider_id, model_id, dimension)

        Raises:
            NoEmbeddingCredentialError: If no suitable credential found
        """
        # Build query for LLM provider credentials
        query_conditions = [
            OrganizationIntegrationCredential.organization_id == uuid.UUID(organization_id),
            OrganizationIntegrationCredential.integration_type == "llm_provider"
        ]

        # If preferred integration is specified, filter by it
        if preferred_integration_name:
            query_conditions.append(
                OrganizationIntegrationCredential.integration_name == preferred_integration_name
            )

        result = await self.db.execute(
            select(OrganizationIntegrationCredential).where(
                and_(*query_conditions)
            )
        )
        credentials = result.scalars().all()

        if not credentials:
            if preferred_integration_name:
                raise NoEmbeddingCredentialError(
                    f"No credentials found for integration '{preferred_integration_name}'. "
                    f"Please add a {preferred_integration_name} credential first."
                )
            raise NoEmbeddingCredentialError(
                "No LLM provider credentials found for this organization. "
                "Please add an OpenAI or other LLM provider credential first."
            )

        # For each credential, check if its integration has embedding models
        for credential in credentials:
            integration_name = credential.integration_name

            # Try to load from integration catalog
            catalog_result = await self.db.execute(
                select(IntegrationCatalog).where(
                    IntegrationCatalog.name == integration_name
                )
            )
            catalog = catalog_result.scalar_one_or_none()

            models = []
            if catalog and catalog.models:
                models = catalog.models
            else:
                # Fallback: load from JSON file
                json_path = Path(__file__).parent.parent.parent / "integrations" / "llm_providers" / f"{integration_name}_integration.json"
                if json_path.exists():
                    try:
                        with open(json_path, "r") as f:
                            integration_data = json.load(f)
                            models = integration_data.get("models", [])
                    except Exception:
                        continue

            # Find embedding models.
            #
            # PREFER a model whose NATIVE width already equals the kb_chunks.embedding column
            # width. Previously this returned the FIRST is_embedding model together with its
            # native `embedding_dimension`, and the catalog happens to list
            # text-embedding-3-large (3072) BEFORE text-embedding-3-small (1536) — so every KB
            # created without an explicit embedding_config was auto-configured for 3072 and then
            # failed at ingest against the vector(1536) column. DEFAULT_EMBEDDING_CONFIG's 1536
            # was never consulted on this path.
            embedding_models = [m for m in models if m.get("is_embedding", False)]
            if embedding_models:
                native_match = next(
                    (
                        m for m in embedding_models
                        if m.get("embedding_dimension") == EMBEDDING_COLUMN_DIMENSION
                    ),
                    None,
                )
                model = native_match or embedding_models[0]
                provider_id = model.get("provider_id", integration_name)
                return (
                    credential.credential_id,  # Return credential_id, NOT table PK (id)
                    integration_name,  # The ModuleX integration name
                    provider_id,  # The actual LLM provider (e.g., "openai")
                    model.get("id"),
                    # ALWAYS the column width. If we fell back to a natively-wider model, the
                    # embedding request passes `dimensions`, which truncates the output — so the
                    # stored vector still matches the column.
                    EMBEDDING_COLUMN_DIMENSION,
                )

        if preferred_integration_name:
            raise NoEmbeddingCredentialError(
                f"No embedding-capable credentials found for integration '{preferred_integration_name}'. "
                f"Please ensure the {preferred_integration_name} integration supports embedding models."
            )
        raise NoEmbeddingCredentialError(
            "No embedding-capable credentials found for this organization. "
            "Please add a credential with embedding model support."
        )

    # ==================== CRUD Operations ====================

    async def create_knowledge_base(
        self,
        organization_id: str,
        created_by_user_id: str,
        name: str,
        description: Optional[str] = None,
        embedding_config: Optional[Dict[str, Any]] = None,
        chunking_config: Optional[Dict[str, Any]] = None,
        create_credential: bool = True
    ) -> Dict[str, Any]:
        """
        Create a new knowledge base.

        Args:
            organization_id: Organization ID
            created_by_user_id: User ID who creates the KB
            name: Knowledge base name
            description: Optional description
            embedding_config: Optional embedding configuration
            chunking_config: Optional chunking configuration
            create_credential: Whether to create a linked credential for workflow access

        Returns:
            Created knowledge base dictionary

        Example:
            kb = await service.create_knowledge_base(
                organization_id="org_123",
                created_by_user_id="user_456",
                name="Product Docs",
                description="Technical documentation",
                embedding_config={"model": "text-embedding-3-large", "dimension": 3072}
            )

        Raises:
            NoEmbeddingCredentialError: If no embedding config provided and no
                embedding-capable credential found for the organization.
            KnowledgeBaseQuotaExceededError: If organization has reached KB limit.
        """
        # Check quota before creating
        await self._check_knowledge_base_quota(organization_id)

        # Auto-discover embedding credential if not provided
        if not embedding_config or embedding_config.get("provider_id") == "local":
            embedding_config = LOCAL_CONFIG.copy()
        elif not embedding_config.get("credential_id"):
            # Get preferred integration name from user config (if provided)
            preferred_integration = embedding_config.get("integration_name") if embedding_config else None

            # Find an organization credential with embedding model support
            # If user selected an integration, find credential for that specific integration
            cred_id, integration_name, provider_id, model_id, dimension = await self._find_embedding_credential(
                organization_id,
                preferred_integration_name=preferred_integration
            )

            # Build auto-discovered embedding config
            auto_config = {
                "integration_name": integration_name,
                "provider_id": provider_id,  # e.g., "openai" (the actual LLM provider)
                "model_id": model_id,
                "credential_id": str(cred_id),
                "dimension": dimension
            }

            # Merge with any provided config (user config takes precedence for model/dimension)
            if embedding_config:
                # Only override auto_config values with user-provided values
                # But keep the auto-discovered credential_id since user didn't provide one
                user_config_without_empty_credential = {
                    k: v for k, v in embedding_config.items()
                    if k != "credential_id" or v  # Skip empty/null credential_id
                }
                auto_config.update(user_config_without_empty_credential)

            embedding_config = auto_config
        else:
            # Caller supplied an explicit embedding credential — verify it belongs to
            # this organization before persisting it (cross-tenant credential-use guard).
            await self._assert_embedding_credential_owned(
                organization_id, embedding_config["credential_id"]
            )

        # Validate configurations
        validated_embedding = self._validate_embedding_config(embedding_config)
        validated_chunking = self._validate_chunking_config(chunking_config)

        # Generate IDs
        kb_id = uuid.uuid4()
        cred_uuid = None

        # Create linked credential if requested
        if create_credential:
            from app.core.encryption import encrypt_credential_data

            cred_uuid = uuid.uuid4()

            # Create internal credential for workflow integration
            credential = OrganizationIntegrationCredential(
                credential_id=cred_uuid,
                organization_id=uuid.UUID(organization_id),
                integration_name="modulexdb",
                integration_type="knowledge_provider",
                display_name=f"{name}",
                auth_type="internal",
                encrypted_auth_data=encrypt_credential_data(
                    organization_id=organization_id,
                    credential_id=cred_uuid,
                    data={"knowledge_base_id": str(kb_id)}
                ),
                created_by=uuid.UUID(created_by_user_id),
                # NOT is_default: every native KB shares integration_name='modulexdb',
                # so stamping is_default=True here produced N duplicate defaults for the
                # same (org, modulexdb, knowledge_provider) triple → MultipleResultsFound
                # 500 at resolution. KB lookups use the KnowledgeBase.credential_id FK
                # directly (and knowledge nodes pin an explicit credential_id), so these
                # internal credentials never need a default. Enforced by the partial
                # unique index uq_org_integration_creds_one_default.
                is_default=False,
                # Column is 'credentials_metadata'; 'metadata' is SQLAlchemy's reserved
                # MetaData attr and was silently dropped (never persisted).
                credentials_metadata={"knowledge_base_id": str(kb_id)}
            )
            self.db.add(credential)
            await self.db.flush()

        # Create knowledge base
        kb = KnowledgeBase(
            id=kb_id,
            organization_id=uuid.UUID(organization_id),
            created_by_user_id=uuid.UUID(created_by_user_id),
            credential_id=cred_uuid,  # User-facing credential_id (FK to credential_id column)
            name=name,
            description=description,
            embedding_config=validated_embedding,
            chunking_config=validated_chunking,
            status="active"
        )

        self.db.add(kb)
        await self.db.commit()
        await self.db.refresh(kb)

        # Invalidate knowledge bases cache for this organization
        from app.core.redis_client import redis_client
        await redis_client.delete_knowledge_bases_cache(organization_id)

        return self._kb_to_dict(kb)

    async def get_knowledge_base(
        self,
        knowledge_base_id: uuid.UUID,
        organization_id: str,
        include_stats: bool = True
    ) -> Dict[str, Any]:
        """
        Get knowledge base by ID.

        Args:
            knowledge_base_id: Knowledge base ID
            organization_id: Organization ID
            include_stats: Include document and chunk statistics

        Returns:
            Knowledge base dictionary

        Raises:
            KnowledgeBaseNotFoundError: If not found or access denied
        """
        kb = await self._validate_organization_access(knowledge_base_id, organization_id)

        # Get stats for the KB (always needed for top-level fields)
        stats = await self._get_kb_stats(knowledge_base_id) if include_stats else None

        result = self._kb_to_dict(kb, stats=stats)

        if include_stats:
            # Add detailed stats object (includes documents_by_status)
            result["stats"] = stats.copy()

            # Get processing status breakdown
            status_stats = await self.db.execute(
                select(
                    KBDocument.status,
                    func.count(KBDocument.id)
                ).where(
                    KBDocument.knowledge_base_id == knowledge_base_id
                ).group_by(KBDocument.status)
            )
            result["stats"]["documents_by_status"] = {
                row[0]: row[1] for row in status_stats.all()
            }

        return result

    async def list_knowledge_bases(
        self,
        organization_id: str,
        status: Optional[str] = None,
        limit: int = 100,
        offset: int = 0
    ) -> List[Dict[str, Any]]:
        """
        List knowledge bases for an organization.

        Args:
            organization_id: Organization ID
            status: Optional filter by status
            limit: Max results
            offset: Pagination offset

        Returns:
            List of knowledge base dictionaries
        """
        query = select(KnowledgeBase).where(
            KnowledgeBase.organization_id == uuid.UUID(organization_id)
        )

        if status:
            query = query.where(KnowledgeBase.status == status)

        query = query.order_by(KnowledgeBase.created_at.desc())
        query = query.limit(limit).offset(offset)

        result = await self.db.execute(query)
        kbs = result.scalars().all()

        if not kbs:
            return []

        # Get stats for all KBs in a single query
        kb_ids = [kb.id for kb in kbs]
        stats_query = select(
            KBDocument.knowledge_base_id,
            func.count(KBDocument.id).label("doc_count"),
            func.coalesce(func.sum(KBDocument.chunk_count), 0).label("total_chunks"),
            func.coalesce(func.sum(KBDocument.token_count), 0).label("total_tokens")
        ).where(
            KBDocument.knowledge_base_id.in_(kb_ids)
        ).group_by(KBDocument.knowledge_base_id)

        stats_result = await self.db.execute(stats_query)
        stats_rows = stats_result.all()

        # Build stats lookup dict
        stats_by_kb = {
            row.knowledge_base_id: {
                "document_count": row.doc_count,
                "total_chunks": row.total_chunks,
                "total_tokens": row.total_tokens
            }
            for row in stats_rows
        }

        # Convert KBs to dict with their stats
        return [
            self._kb_to_dict(kb, stats=stats_by_kb.get(kb.id))
            for kb in kbs
        ]

    async def update_knowledge_base(
        self,
        knowledge_base_id: uuid.UUID,
        organization_id: str,
        name: Optional[str] = None,
        description: Optional[str] = None,
        embedding_config: Optional[Dict[str, Any]] = None,
        chunking_config: Optional[Dict[str, Any]] = None,
        status: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Update knowledge base settings.

        Args:
            knowledge_base_id: Knowledge base ID
            organization_id: Organization ID
            name: New name
            description: New description
            embedding_config: New embedding config (merges with existing)
            chunking_config: New chunking config (merges with existing)
            status: New status

        Returns:
            Updated knowledge base dictionary

        Raises:
            KnowledgeBaseNotFoundError: If not found
            KnowledgeBaseAccessDeniedError: If access denied
        """
        kb = await self._validate_organization_access(knowledge_base_id, organization_id)

        # Build update values
        update_values = {"updated_at": datetime.utcnow()}

        if name is not None:
            update_values["name"] = name
            # Note: display_name for native KB credentials uses "{name}" format
            # and stays unchanged when KB name is updated (set at creation time)

        if description is not None:
            update_values["description"] = description

        if embedding_config is not None:
            # If the caller is (re)pointing the KB at a specific credential, verify
            # ownership before persisting it (cross-tenant credential-use guard).
            if embedding_config.get("credential_id"):
                await self._assert_embedding_credential_owned(
                    organization_id, embedding_config["credential_id"]
                )
            # Merge with existing config
            current_config = kb.embedding_config or {}
            if embedding_config.get("provider_id", current_config.get("provider_id")) != current_config.get("provider_id"):
                if await self.db.scalar(
                    select(KBDocument.id).where(KBDocument.knowledge_base_id == kb.id).limit(1)
                ):
                    raise KnowledgeBaseValidationError("Create a new knowledge base to change embedding providers after upload.")
                current_config = {}
            merged_config = {**current_config, **embedding_config}
            update_values["embedding_config"] = self._validate_embedding_config(merged_config)

        if chunking_config is not None:
            # Merge with existing config
            current_config = kb.chunking_config or {}
            merged_config = {**current_config, **chunking_config}
            update_values["chunking_config"] = self._validate_chunking_config(merged_config)

        if status is not None:
            valid_statuses = ["active", "processing", "error", "archived"]
            if status not in valid_statuses:
                raise KnowledgeBaseValidationError(
                    f"Invalid status: {status}. Valid options: {valid_statuses}"
                )
            update_values["status"] = status

        await self.db.execute(
            update(KnowledgeBase)
            .where(KnowledgeBase.id == knowledge_base_id)
            .values(**update_values)
        )
        await self.db.commit()

        # Invalidate knowledge bases cache for this organization
        from app.core.redis_client import redis_client
        await redis_client.delete_knowledge_bases_cache(organization_id)

        return await self.get_knowledge_base(knowledge_base_id, organization_id)

    async def delete_knowledge_base(
        self,
        knowledge_base_id: uuid.UUID,
        organization_id: str,
        delete_files: bool = True
    ) -> bool:
        """
        Delete a knowledge base and all its documents, chunks, and linked credential.

        Deletion order (children first):
        1. kb_chunks - Delete all chunks for this knowledge base
        2. kb_documents - Delete all documents for this knowledge base
        3. organization_integration_credentials - Delete linked credential
        4. knowledge_bases - Delete the knowledge base itself

        Args:
            knowledge_base_id: Knowledge base ID
            organization_id: Organization ID
            delete_files: Whether to delete files from storage

        Returns:
            True if deleted

        Raises:
            KnowledgeBaseNotFoundError: If not found
        """
        kb = await self._validate_organization_access(knowledge_base_id, organization_id)

        # Capture this KB's billed bytes BEFORE its document rows are removed, so they can be
        # released from the SHARED organizations.storage_used_bytes counter below. Released whether
        # or not the blobs are deleted, because the counter tracks existing document ROWS (that is
        # what the storage reconciliation recomputes).
        released_bytes = int((await self.db.execute(
            select(func.coalesce(func.sum(KBDocument.file_size_bytes), 0)).where(
                KBDocument.knowledge_base_id == knowledge_base_id
            )
        )).scalar() or 0)

        # Delete files from storage if requested
        if delete_files:
            from app.services.knowledge.storage_service import get_storage_backend

            storage = get_storage_backend()

            # Get all document storage paths
            docs_result = await self.db.execute(
                select(KBDocument.storage_path).where(
                    KBDocument.knowledge_base_id == knowledge_base_id
                )
            )
            paths = [row[0] for row in docs_result.all() if row[0]]

            # Delete files from storage
            for path in paths:
                try:
                    await storage.delete(path)
                except Exception:
                    pass  # Ignore file deletion errors

        # Store credential_id before deleting (for cleanup)
        kb_credential_id = kb.credential_id

        # Step 1: Delete all chunks for this knowledge base
        await self.db.execute(
            delete(KBChunk).where(KBChunk.knowledge_base_id == knowledge_base_id)
        )

        # Step 2: Delete all documents for this knowledge base
        await self.db.execute(
            delete(KBDocument).where(KBDocument.knowledge_base_id == knowledge_base_id)
        )

        # Release the freed bytes from the SHARED org storage counter, in the SAME transaction as
        # the row deletes so a failed commit cannot leave the counter drifted.
        from app.services.storage.accounting import release_storage_bytes
        await release_storage_bytes(self.db, organization_id, released_bytes)

        # Step 3: Delete the knowledge base
        await self.db.execute(
            delete(KnowledgeBase).where(KnowledgeBase.id == knowledge_base_id)
        )

        # Step 4: Delete linked credential if exists (after KB is deleted due to FK)
        if kb_credential_id:
            await self.db.execute(
                delete(OrganizationIntegrationCredential)
                .where(OrganizationIntegrationCredential.credential_id == kb_credential_id)
            )

        await self.db.commit()

        # Invalidate knowledge bases cache for this organization
        from app.core.redis_client import redis_client
        await redis_client.delete_knowledge_bases_cache(organization_id)

        return True

    async def archive_knowledge_base(
        self,
        knowledge_base_id: uuid.UUID,
        organization_id: str
    ) -> Dict[str, Any]:
        """
        Archive a knowledge base (soft delete).

        Args:
            knowledge_base_id: Knowledge base ID
            organization_id: Organization ID

        Returns:
            Updated knowledge base dictionary
        """
        return await self.update_knowledge_base(
            knowledge_base_id=knowledge_base_id,
            organization_id=organization_id,
            status="archived"
        )

    # ==================== Stats ====================

    async def get_organization_stats(
        self,
        organization_id: str
    ) -> Dict[str, Any]:
        """
        Get aggregated stats for all knowledge bases in an organization.

        Args:
            organization_id: Organization ID

        Returns:
            Statistics dictionary
        """
        # Count knowledge bases
        kb_count = await self.db.execute(
            select(func.count(KnowledgeBase.id)).where(
                and_(
                    KnowledgeBase.organization_id == uuid.UUID(organization_id),
                    KnowledgeBase.status != "archived"
                )
            )
        )

        # Aggregate document and chunk stats
        stats = await self.db.execute(
            select(
                func.count(KBDocument.id).label("total_documents"),
                func.coalesce(func.sum(KBDocument.chunk_count), 0).label("total_chunks"),
                func.coalesce(func.sum(KBDocument.token_count), 0).label("total_tokens"),
                func.coalesce(func.sum(KBDocument.file_size_bytes), 0).label("total_file_size")
            ).join(
                KnowledgeBase, KBDocument.knowledge_base_id == KnowledgeBase.id
            ).where(
                KnowledgeBase.organization_id == uuid.UUID(organization_id)
            )
        )
        row = stats.one()

        return {
            "knowledge_base_count": kb_count.scalar(),
            "total_documents": row.total_documents,
            "total_chunks": row.total_chunks,
            "total_tokens": row.total_tokens,
            "total_file_size_bytes": row.total_file_size
        }

    # ==================== Helpers ====================

    async def _get_kb_stats(self, knowledge_base_id: uuid.UUID) -> Dict[str, int]:
        """
        Get aggregated stats for a knowledge base from kb_documents.

        Returns:
            Dict with document_count, total_chunks, total_tokens
        """
        doc_stats = await self.db.execute(
            select(
                func.count(KBDocument.id).label("doc_count"),
                func.coalesce(func.sum(KBDocument.chunk_count), 0).label("total_chunks"),
                func.coalesce(func.sum(KBDocument.token_count), 0).label("total_tokens")
            ).where(KBDocument.knowledge_base_id == knowledge_base_id)
        )
        stats = doc_stats.one()
        return {
            "document_count": stats.doc_count,
            "total_chunks": stats.total_chunks,
            "total_tokens": stats.total_tokens
        }

    def _kb_to_dict(
        self,
        kb: KnowledgeBase,
        stats: Optional[Dict[str, int]] = None
    ) -> Dict[str, Any]:
        """
        Convert KnowledgeBase model to dictionary.

        Args:
            kb: KnowledgeBase model instance
            stats: Optional pre-computed stats dict with document_count, total_chunks, total_tokens
        """
        return {
            "id": str(kb.id),
            "organization_id": str(kb.organization_id),
            "created_by_user_id": str(kb.created_by_user_id),
            "credential_id": str(kb.credential_id) if kb.credential_id else None,
            "name": kb.name,
            "description": kb.description,
            "embedding_config": kb.embedding_config,
            "chunking_config": kb.chunking_config,
            "document_count": stats.get("document_count", 0) if stats else 0,
            "total_chunks": stats.get("total_chunks", 0) if stats else 0,
            "total_tokens": stats.get("total_tokens", 0) if stats else 0,
            "status": kb.status,
            "created_at": kb.created_at.isoformat() if kb.created_at else None,
            "updated_at": kb.updated_at.isoformat() if kb.updated_at else None
        }
