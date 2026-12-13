"""
Knowledge Base Models

SQLAlchemy models for the Native Knowledge Base system:
- KnowledgeBase: Knowledge base definitions with embedding/chunking config
- KBDocument: Uploaded documents with processing status
- KBChunk: Document chunks with vector embeddings

Author: ModuleX Team
Date: 2025-01-XX
"""
from sqlalchemy import (
    Column, String, Text, DateTime, Boolean, ForeignKey, Integer,
    Index, CheckConstraint, BigInteger
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
from datetime import datetime
import uuid

from ..core.database import Base

# Try to import pgvector types, fallback to Text if not available
try:
    from pgvector.sqlalchemy import Vector
    VECTOR_AVAILABLE = True
except ImportError:
    Vector = None
    VECTOR_AVAILABLE = False


# SINGLE SOURCE OF TRUTH for the stored embedding width.
#
# kb_chunks.embedding is a fixed-width pgvector column, so EVERY embedding config must resolve to
# exactly this many dimensions. A KB configured for a different width (e.g. text-embedding-3-large's
# native 3072) fails at ingest with
#   asyncpg.exceptions.DataError: expected 1536 dimensions, not 3072
# and — because that is a DB error — it poisons the worker's session, so the failure handler cannot
# even record it and the document appears stuck in "processing" forever.
#
# Any text-embedding-3-* model can satisfy this: the embedding request passes `dimensions`, which
# truncates the output (see generate_embeddings in workers/tasks/ingest_tasks.py).
EMBEDDING_COLUMN_DIMENSION = 1536


class KnowledgeBase(Base):
    """
    Knowledge Base definition with embedding and chunking configuration.

    Each KB is linked to an organization and optionally to a credential
    for use in workflows. The credential pattern allows unified access
    in workflow knowledge nodes.
    """
    __tablename__ = "knowledge_bases"

    # Primary Key
    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )

    # Ownership
    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    created_by_user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True
    )

    # Linked credential (Native KB = Credential pattern)
    # Auto-created when KB is created, allows unified workflow access
    credential_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organization_integration_credentials.credential_id", ondelete="SET NULL"),
        unique=True,
        nullable=True,
        index=True
    )

    # Basic info
    name = Column(
        String(255),
        nullable=False
    )

    description = Column(
        Text,
        nullable=True
    )

    # Embedding configuration (canonical key is `model_id`; legacy `model` still read via dual-key)
    # {
    #   "provider_credential_id": "uuid" or null (use org default),
    #   "provider": "openai",
    #   "model_id": "text-embedding-3-small",
    #   "dimension": 1536
    # }
    embedding_config = Column(
        JSONB,
        nullable=False,
        default={
            "provider_credential_id": None,
            "provider": "openai",
            "model_id": "text-embedding-3-small",
            "dimension": 1536
        }
    )

    # Chunking configuration
    # {
    #   "strategy": "recursive",
    #   "chunk_size": 1000,
    #   "chunk_overlap": 200,
    #   "separators": ["\\n\\n", "\\n", " ", ""]
    # }
    chunking_config = Column(
        JSONB,
        nullable=False,
        default={
            "strategy": "recursive",
            "chunk_size": 1000,
            "chunk_overlap": 200,
            "separators": ["\n\n", "\n", " ", ""]
        }
    )

    # Status
    status = Column(
        String(50),
        nullable=False,
        default="active"
    )  # active, processing, error, archived

    # Timestamps
    created_at = Column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False
    )

    updated_at = Column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False
    )

    # Relationships
    organization = relationship("Organization", backref="knowledge_bases")
    creator = relationship("User", foreign_keys=[created_by_user_id])
    credential = relationship("OrganizationIntegrationCredential", foreign_keys=[credential_id])
    documents = relationship("KBDocument", back_populates="knowledge_base", cascade="all, delete-orphan")

    # Table constraints
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'processing', 'error', 'archived')",
            name='chk_kb_status'
        ),
        Index('idx_kb_org_name', 'organization_id', 'name'),
    )

    def __repr__(self):
        return (
            f"<KnowledgeBase("
            f"id='{self.id}', "
            f"name='{self.name}', "
            f"org='{self.organization_id}', "
            f"status='{self.status}')>"
        )

    @property
    def embedding_model(self) -> str:
        """Get the embedding model name (catalog id). Mirrors the embed call's resolution order
        (`model` then `model_id`) so both stored shapes resolve to the real model, not the default."""
        return self.embedding_config.get("model") or self.embedding_config.get("model_id", "text-embedding-3-small")

    @property
    def embedding_dimension(self) -> int:
        """Get the embedding dimension."""
        return self.embedding_config.get("dimension", 1536)

    @property
    def chunk_size(self) -> int:
        """Get the chunk size."""
        return self.chunking_config.get("chunk_size", 1000)


class KBDocument(Base):
    """
    Document uploaded to a Knowledge Base.

    Tracks file info, processing status, and links to chunks.
    """
    __tablename__ = "kb_documents"

    # Primary Key
    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )

    # Parent reference
    knowledge_base_id = Column(
        UUID(as_uuid=True),
        ForeignKey("knowledge_bases.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    # File info
    filename = Column(
        String(500),
        nullable=False
    )

    file_type = Column(
        String(50),
        nullable=False
    )  # pdf, docx, txt, md, html, csv, json, xlsx, pptx

    file_size_bytes = Column(
        BigInteger,
        nullable=True
    )

    file_hash = Column(
        String(64),
        nullable=True,
        index=True
    )  # SHA256 for deduplication

    # Storage path (local: /data/kb_files/..., azure: blob://...)
    storage_path = Column(
        String(1000),
        nullable=True
    )

    # Processing status
    status = Column(
        String(50),
        nullable=False,
        default="pending"
    )  # pending, processing, completed, failed

    processing_started_at = Column(
        DateTime(timezone=True),
        nullable=True
    )

    processing_completed_at = Column(
        DateTime(timezone=True),
        nullable=True
    )

    error_message = Column(
        Text,
        nullable=True
    )

    # Processing stats (auto-updated by triggers)
    chunk_count = Column(
        Integer,
        nullable=False,
        default=0
    )

    token_count = Column(
        Integer,
        nullable=False,
        default=0
    )

    # Document metadata (custom fields, tags, page count, etc.)
    # Note: Python attribute is 'doc_metadata' to avoid conflict with SQLAlchemy's reserved 'metadata'
    # Database column is still 'metadata' for backward compatibility
    doc_metadata = Column(
        'metadata',  # Database column name
        JSONB,
        nullable=False,
        default={}
    )

    # Audit
    uploaded_by_user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True
    )

    created_at = Column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False
    )

    # Relationships
    knowledge_base = relationship("KnowledgeBase", back_populates="documents")
    uploader = relationship("User", foreign_keys=[uploaded_by_user_id])
    chunks = relationship("KBChunk", back_populates="document", cascade="all, delete-orphan")

    # Table constraints
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'processing', 'completed', 'failed')",
            name='chk_doc_status'
        ),
        CheckConstraint(
            "file_type IN ('pdf', 'docx', 'doc', 'txt', 'md', 'html', 'csv', 'json', 'xlsx', 'pptx')",
            name='chk_doc_file_type'
        ),
        Index('idx_doc_kb_status', 'knowledge_base_id', 'status'),
    )

    def __repr__(self):
        return (
            f"<KBDocument("
            f"id='{self.id}', "
            f"filename='{self.filename}', "
            f"status='{self.status}', "
            f"chunks={self.chunk_count})>"
        )

    @property
    def is_processing(self) -> bool:
        """Check if document is being processed."""
        return self.status == "processing"

    @property
    def is_completed(self) -> bool:
        """Check if document processing is complete."""
        return self.status == "completed"

    @property
    def is_failed(self) -> bool:
        """Check if document processing failed."""
        return self.status == "failed"


class KBChunk(Base):
    """
    Document chunk with vector embedding for similarity search.

    Each chunk contains a portion of a document's content along with
    its vector embedding for semantic search.
    """
    __tablename__ = "kb_chunks"

    # Primary Key
    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )

    # Parent references (denormalized for query performance)
    knowledge_base_id = Column(
        UUID(as_uuid=True),
        ForeignKey("knowledge_bases.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    document_id = Column(
        UUID(as_uuid=True),
        ForeignKey("kb_documents.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    # Content
    content = Column(
        Text,
        nullable=False
    )

    token_count = Column(
        Integer,
        nullable=True
    )

    # Vector embedding
    # Note: Using 1536 dimensions for OpenAI text-embedding-3-small
    # The column is created via migration with VECTOR(1536) type
    # SQLAlchemy model uses Text as fallback if pgvector not installed
    # EMBEDDING_COLUMN_DIMENSION (module-level, defined above) is the single source of truth —
    # every embedding config MUST resolve to it or the INSERT fails with
    # "expected 1536 dimensions, not N".
    if VECTOR_AVAILABLE:
        embedding = Column(Vector(EMBEDDING_COLUMN_DIMENSION), nullable=True)
    else:
        # Fallback for environments without pgvector installed
        # The actual column in DB is still VECTOR type
        embedding = Column(Text, nullable=True)

    # Position within document
    chunk_index = Column(
        Integer,
        nullable=False
    )

    start_char = Column(
        Integer,
        nullable=True
    )

    end_char = Column(
        Integer,
        nullable=True
    )

    # Chunk metadata for filtering (page number, section, headers, etc.)
    # Note: Python attribute is 'chunk_metadata' to avoid conflict with SQLAlchemy's reserved 'metadata'
    # Database column is still 'metadata' for backward compatibility
    chunk_metadata = Column(
        'metadata',  # Database column name
        JSONB,
        nullable=False,
        default={}
    )

    # Timestamps
    created_at = Column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False
    )

    # Relationships
    knowledge_base = relationship("KnowledgeBase")
    document = relationship("KBDocument", back_populates="chunks")

    # Table args - indexes are created in migration
    __table_args__ = (
        Index('idx_chunk_kb_doc', 'knowledge_base_id', 'document_id'),
    )

    def __repr__(self):
        return (
            f"<KBChunk("
            f"id='{self.id}', "
            f"doc='{self.document_id}', "
            f"index={self.chunk_index}, "
            f"tokens={self.token_count})>"
        )

    @property
    def has_embedding(self) -> bool:
        """Check if chunk has an embedding."""
        return self.embedding is not None

    @property
    def content_preview(self) -> str:
        """Get a preview of the content (first 100 chars)."""
        if len(self.content) <= 100:
            return self.content
        return self.content[:100] + "..."
