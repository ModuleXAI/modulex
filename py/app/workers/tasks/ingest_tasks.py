"""
Document Ingestion Tasks

Background tasks for processing documents uploaded to Knowledge Bases.
Handles: Parse -> Chunk -> Embed -> Store

Author: ModuleX Team
Date: 2025-01-XX
"""
import logging
from datetime import datetime
from uuid import UUID

from ..procrastinate_app import app

logger = logging.getLogger(__name__)


@app.task(
    name="ingest_document",
    retry=3,  # Retry up to 3 times on failure
    pass_context=True,
)
async def ingest_document_task(
    context,
    document_id: str,
    knowledge_base_id: str,
):
    """
    Main document ingestion task.

    Pipeline:
    1. Update document status to 'processing'
    2. Download file from storage
    3. Parse document (extract text)
    4. Chunk text into smaller pieces
    5. Generate embeddings for each chunk
    6. Store chunks with embeddings in database
    7. Update document status to 'completed'

    Args:
        context: Procrastinate context (job info, etc.)
        document_id: UUID of the document to process
        knowledge_base_id: UUID of the parent knowledge base
    """
    from ...core.database import async_session_maker
    from ...models import KnowledgeBase, KBDocument, KBChunk
    from ...services.knowledge.storage_service import get_storage_backend
    from sqlalchemy import select

    job_id = context.job.id if context.job else "unknown"
    logger.info(f"[Job {job_id}] Starting document ingestion: {document_id}")

    async with async_session_maker() as db:
        try:
            # 1. Get document and KB with ownership verification
            doc_result = await db.execute(
                select(KBDocument).where(KBDocument.id == UUID(document_id))
            )
            document = doc_result.scalar_one_or_none()

            if not document:
                logger.error(f"[Job {job_id}] Document not found: {document_id}")
                return {"status": "error", "message": "Document not found"}

            kb_result = await db.execute(
                select(KnowledgeBase).where(KnowledgeBase.id == UUID(knowledge_base_id))
            )
            knowledge_base = kb_result.scalar_one_or_none()

            if not knowledge_base:
                logger.error(f"[Job {job_id}] Knowledge base not found: {knowledge_base_id}")
                return {"status": "error", "message": "Knowledge base not found"}

            # SECURITY: Verify document belongs to the knowledge base
            if document.knowledge_base_id != knowledge_base.id:
                logger.error(
                    f"[Job {job_id}] Security violation: Document {document_id} "
                    f"does not belong to KB {knowledge_base_id}"
                )
                return {"status": "error", "message": "Document ownership mismatch"}

            # 2. Update status to processing
            document.status = "processing"
            document.processing_started_at = datetime.utcnow()
            document.error_message = None
            await db.commit()

            logger.info(f"[Job {job_id}] Processing document: {document.filename}")

            # 3. Download file from storage
            storage = get_storage_backend()
            file_content = await storage.download(document.storage_path)
            logger.info(f"[Job {job_id}] Downloaded file: {len(file_content)} bytes")

            # 4. Parse document
            text_content = await parse_document(
                file_content,
                document.file_type,
                document.filename
            )
            logger.info(f"[Job {job_id}] Parsed document: {len(text_content)} characters")

            # 5. Chunk text
            chunks = await chunk_text(
                text_content,
                knowledge_base.chunking_config
            )
            logger.info(f"[Job {job_id}] Created {len(chunks)} chunks")

            # 6. Generate embeddings
            embeddings = await generate_embeddings(
                [chunk["content"] for chunk in chunks],
                knowledge_base.embedding_config,
                db,
                organization_id=str(knowledge_base.organization_id)
            )
            logger.info(f"[Job {job_id}] Generated {len(embeddings)} embeddings")

            # 7. Store chunks in database
            for i, (chunk, embedding) in enumerate(zip(chunks, embeddings)):
                db_chunk = KBChunk(
                    knowledge_base_id=UUID(knowledge_base_id),
                    document_id=UUID(document_id),
                    content=chunk["content"],
                    token_count=chunk.get("token_count"),
                    embedding=embedding,
                    chunk_index=i,
                    start_char=chunk.get("start_char"),
                    end_char=chunk.get("end_char"),
                    chunk_metadata=chunk.get("metadata", {}),
                )
                db.add(db_chunk)

            # 8. Update document status
            document.status = "completed"
            document.processing_completed_at = datetime.utcnow()
            document.chunk_count = len(chunks)
            document.token_count = sum(c.get("token_count", 0) for c in chunks)

            await db.commit()

            # Phase 5 Task 9: record the summed managed-embedding cost (input-only), idempotent on
            # f"{document_id}:embedding:{token_count}" so a worker retry does NOT re-charge but a
            # reprocess with changed content DOES. The file-ingest BASE was reserved+charged at
            # upload. Best-effort (bounded retry) — never fails ingest; persistent failure logs ERROR.

            logger.info(f"[Job {job_id}] Document ingestion completed: {document.filename}")

            return {
                "status": "success",
                "document_id": document_id,
                "chunks_created": len(chunks),
                "total_tokens": document.token_count,
            }

        except Exception as e:
            logger.exception(f"[Job {job_id}] Document ingestion failed: {e}")

            # Record the failure so the document surfaces as 'failed' (and stays retryable via the
            # retry endpoint) instead of sitting in 'processing' forever.
            #
            # The original exception may itself be a DATABASE error — e.g. an embedding-dimension
            # mismatch on the kb_chunks INSERT — which leaves THIS session's transaction aborted, so
            # every further statement on it fails too. The previous version wrote the status on that
            # poisoned session and swallowed the resulting error, which is exactly why such failures
            # showed up as a document stuck in "processing" with no error_message. Roll back first
            # to get a clean transaction, then re-load the row (the rollback expires the in-session
            # instance) and write the status.
            try:
                await db.rollback()
                failed_doc = (
                    await db.execute(
                        select(KBDocument).where(KBDocument.id == UUID(document_id))
                    )
                ).scalar_one_or_none()
                if failed_doc is not None:
                    failed_doc.status = "failed"
                    failed_doc.error_message = str(e)[:1000]  # Limit error message length
                    await db.commit()
            except Exception as bookkeeping_error:  # noqa: BLE001
                # Never mask the original failure — but do NOT swallow this silently either: a lost
                # status write is what makes an ingest failure look like a hang.
                logger.error(
                    "[Job %s] Could not record ingest failure for document %s: %s",
                    job_id, document_id, bookkeeping_error,
                )

            # Re-raise to trigger retry
            raise


@app.task(
    name="reprocess_document",
    retry=2,
    pass_context=True,
)
async def reprocess_document_task(
    context,
    document_id: str,
    knowledge_base_id: str,
    delete_existing_chunks: bool = True,
):
    """
    Reprocess an existing document.

    Useful when:
    - Chunking config changed
    - Embedding model changed
    - Previous processing failed

    Args:
        document_id: UUID of the document
        knowledge_base_id: UUID of the knowledge base
        delete_existing_chunks: Whether to delete existing chunks first
    """
    from ...core.database import async_session_maker
    from ...models import KBChunk
    from sqlalchemy import delete

    job_id = context.job.id if context.job else "unknown"
    logger.info(f"[Job {job_id}] Reprocessing document: {document_id}")

    async with async_session_maker() as db:
        # Delete existing chunks if requested
        if delete_existing_chunks:
            await db.execute(
                delete(KBChunk).where(KBChunk.document_id == UUID(document_id))
            )
            await db.commit()
            logger.info(f"[Job {job_id}] Deleted existing chunks")

    # Run normal ingestion
    return await ingest_document_task(
        context,
        document_id=document_id,
        knowledge_base_id=knowledge_base_id,
    )


# ==================== Helper Functions ====================

async def parse_document(
    content: bytes,
    file_type: str,
    filename: str
) -> str:
    """
    Parse document and extract text.

    Supports: PDF, DOCX, TXT, MD, HTML, CSV, JSON
    """
    import io

    if file_type in ("txt", "md"):
        # Plain text
        return content.decode("utf-8", errors="replace")

    elif file_type == "pdf":
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(content))
        return "\n\n".join(page.extract_text() or "" for page in reader.pages)

    elif file_type in ("docx", "doc"):
        # Word document
        from docx import Document
        doc = Document(io.BytesIO(content))
        paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
        return "\n\n".join(paragraphs)

    elif file_type == "html":
        from html.parser import HTMLParser

        class TextExtractor(HTMLParser):
            def __init__(self):
                super().__init__()
                self.lines = []
                self.skip = False

            def handle_starttag(self, tag, attrs):
                if tag in ("style", "script"):
                    self.skip = True

            def handle_endtag(self, tag):
                if tag in ("style", "script"):
                    self.skip = False

            def handle_data(self, data):
                if not self.skip and data.strip():
                    self.lines.append(data.strip())

        parser = TextExtractor()
        parser.feed(content.decode("utf-8", errors="replace"))
        parser.close()
        return "\n".join(parser.lines)

    elif file_type == "csv":
        # CSV - convert to readable format
        import csv
        reader = csv.reader(io.StringIO(content.decode("utf-8")))
        rows = [", ".join(row) for row in reader]
        return "\n".join(rows)

    elif file_type == "json":
        # JSON - pretty print
        import json
        data = json.loads(content.decode("utf-8"))
        return json.dumps(data, indent=2, ensure_ascii=False)

    else:
        raise ValueError("Unsupported file type")


async def chunk_text(
    text: str,
    chunking_config: dict,
) -> list[dict]:
    """
    Split text into chunks based on configuration.

    Returns list of dicts with:
    - content: chunk text
    - token_count: number of tokens
    - start_char: start position in original text
    - end_char: end position in original text
    """
    import tiktoken

    strategy = chunking_config.get("strategy", "recursive")
    chunk_size = chunking_config.get("chunk_size", 1000)
    chunk_overlap = chunking_config.get("chunk_overlap", 200)
    separators = chunking_config.get("separators", ["\n\n", "\n", " ", ""])

    # Use tiktoken for token counting
    try:
        encoding = tiktoken.get_encoding("cl100k_base")  # GPT-4 / text-embedding-3
    except Exception:
        encoding = tiktoken.get_encoding("gpt2")

    if strategy == "recursive":
        # Recursive text splitting (lightweight implementation)
        chunks = _recursive_split(
            text=text,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            separators=separators,
            length_function=lambda t: len(encoding.encode(t)),
        )

    elif strategy == "token":
        # Token-based splitting
        tokens = encoding.encode(text)
        chunks = []

        start = 0
        while start < len(tokens):
            end = min(start + chunk_size, len(tokens))
            chunk_tokens = tokens[start:end]
            chunks.append(encoding.decode(chunk_tokens))
            start = end - chunk_overlap if end < len(tokens) else end

    else:
        # Simple splitting by chunk_size characters
        chunks = []
        start = 0
        while start < len(text):
            end = min(start + chunk_size, len(text))
            chunks.append(text[start:end])
            start = end - chunk_overlap if end < len(text) else end

    # Build result with metadata
    result = []
    char_pos = 0

    for chunk in chunks:
        token_count = len(encoding.encode(chunk))
        start_char = text.find(chunk, char_pos)
        end_char = start_char + len(chunk) if start_char >= 0 else -1

        result.append({
            "content": chunk,
            "token_count": token_count,
            "start_char": start_char,
            "end_char": end_char,
            "metadata": {},
        })

        if start_char >= 0:
            char_pos = start_char + 1

    return result


def _recursive_split(
    text: str,
    chunk_size: int,
    chunk_overlap: int,
    separators: list[str],
    length_function,
) -> list[str]:
    """
    Recursively split text using a hierarchy of separators.

    Lightweight implementation of LangChain's RecursiveCharacterTextSplitter.
    """
    final_chunks = []

    # Get the appropriate separator
    separator = separators[-1]  # Default to last (usually "")
    new_separators = []

    for i, sep in enumerate(separators):
        if sep == "" or sep in text:
            separator = sep
            new_separators = separators[i + 1:]
            break

    # Split by the current separator
    if separator:
        splits = text.split(separator)
    else:
        # Character-level split
        splits = list(text)

    # Merge splits into chunks
    current_chunk = []
    current_length = 0

    for split in splits:
        split_length = length_function(split)

        # If this single split is too large, recursively split it
        if split_length > chunk_size:
            # First, flush current chunk if any
            if current_chunk:
                merged = separator.join(current_chunk)
                if merged:
                    final_chunks.append(merged)
                current_chunk = []
                current_length = 0

            # Recursively split the large piece
            if new_separators:
                sub_chunks = _recursive_split(
                    split, chunk_size, chunk_overlap,
                    new_separators, length_function
                )
                final_chunks.extend(sub_chunks)
            else:
                # No more separators, just add as-is
                final_chunks.append(split)
            continue

        # Check if adding this split would exceed chunk_size
        test_length = current_length + split_length
        if current_chunk:
            test_length += length_function(separator)

        if test_length > chunk_size and current_chunk:
            # Flush current chunk
            merged = separator.join(current_chunk)
            if merged:
                final_chunks.append(merged)

            # Handle overlap: keep some splits for next chunk
            if chunk_overlap > 0:
                overlap_splits = []
                overlap_length = 0
                for s in reversed(current_chunk):
                    s_len = length_function(s)
                    if overlap_length + s_len <= chunk_overlap:
                        overlap_splits.insert(0, s)
                        overlap_length += s_len + length_function(separator)
                    else:
                        break
                current_chunk = overlap_splits
                current_length = overlap_length
            else:
                current_chunk = []
                current_length = 0

        current_chunk.append(split)
        current_length = length_function(separator.join(current_chunk))

    # Flush remaining
    if current_chunk:
        merged = separator.join(current_chunk)
        if merged:
            final_chunks.append(merged)

    return final_chunks


async def generate_embeddings(
    texts: list[str],
    embedding_config: dict,
    db,
    organization_id: str = None,
) -> list[list[float]]:
    """
    Generate embeddings for a list of texts.

    Uses the embedding provider configured in the knowledge base.

    IMPORTANT: This must use the SAME model, dimension, and API key as search_service
    to ensure embeddings are in the same vector space for accurate similarity search.
    """
    from ...core.encryption import decrypt_credential_data

    # Support both naming conventions (like search_service does)
    provider = embedding_config.get("provider") or embedding_config.get("provider_id", "openai")
    model = embedding_config.get("model") or embedding_config.get("model_id", "text-embedding-3-small")
    provider_credential_id = embedding_config.get("provider_credential_id") or embedding_config.get("credential_id")
    integration_name = embedding_config.get("integration_name")
    dimension = embedding_config.get("dimension")  # Critical for consistent embeddings

    logger.info(f"Embedding config: provider={provider}, model={model}, dimension={dimension}, integration={integration_name}")

    if provider == "local":
        from ...services.knowledge.local_embeddings import embed
        return await embed(texts)

    # Only use a credential selected by the workspace.
    api_key = None
    auth_data = {}

    if not api_key and provider_credential_id:
        # Use specific credential — scoped to the knowledge base's organization so a
        # KB cannot embed with another tenant's provider credential (cross-tenant
        # key use / cost theft). A foreign credential_id resolves to None and falls
        # back to settings below.
        from ...models import OrganizationIntegrationCredential
        from sqlalchemy import select

        cred_query = select(OrganizationIntegrationCredential).where(
            OrganizationIntegrationCredential.credential_id == provider_credential_id
        )
        if organization_id:
            cred_query = cred_query.where(
                OrganizationIntegrationCredential.organization_id == UUID(organization_id)
            )
        cred_result = await db.execute(cred_query)
        credential = cred_result.scalar_one_or_none()

        if credential and credential.integration_name == provider:
            auth_data = decrypt_credential_data(
                organization_id=organization_id or str(credential.organization_id),
                credential_id=credential.credential_id,
                encrypted_data=credential.encrypted_auth_data
            )
            api_key = auth_data.get("api_key")

    if not api_key:
        raise ValueError(f"No API key found for embedding provider: {provider}")

    # Generate embeddings - pass dimension for consistent vector space
    if provider == "openai":
        from app.services.model_endpoints import custom_base, DEFAULT_BASES
        base = custom_base(provider, auth_data) or DEFAULT_BASES["openai"]
        embeddings_url = base + "/embeddings"
        embed_model = model
        return await _openai_embeddings(
            texts, embed_model, api_key, dimension=dimension, embeddings_url=embeddings_url
        )
    elif provider == "cohere":
        return await _cohere_embeddings(texts, model, api_key)
    else:
        raise ValueError(f"Unsupported embedding provider: {provider}")


async def _openai_embeddings(
    texts: list[str],
    model: str,
    api_key: str,
    dimension: int = None,
    embeddings_url: str = "https://api.openai.com/v1/embeddings",
) -> list[list[float]]:
    """
    Generate embeddings using OpenAI API.

    Args:
        texts: List of texts to embed
        model: Model name (e.g., "text-embedding-3-large")
        api_key: OpenAI API key
        dimension: Optional dimension for the embedding (important for text-embedding-3-* models)

    IMPORTANT: For text-embedding-3-large and text-embedding-3-small models,
    the `dimensions` parameter controls the output size. If not specified,
    defaults are 3072 for large and 1536 for small. To ensure consistent
    embeddings with search queries, always pass the same dimension.
    """
    import httpx

    # Batch texts (OpenAI limit is ~8k tokens per request)
    batch_size = 100
    all_embeddings = []

    async with httpx.AsyncClient() as client:
        for i in range(0, len(texts), batch_size):
            batch = texts[i:i + batch_size]

            # Build request body
            request_body = {
                "model": model,
                "input": batch,
            }

            # Add dimensions if specified (critical for consistent vector space)
            if dimension:
                request_body["dimensions"] = dimension
                logger.debug(f"Using dimension {dimension} for embeddings")

            response = await client.post(
                embeddings_url,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json=request_body,
                timeout=60.0,
            )
            response.raise_for_status()

            data = response.json()
            batch_embeddings = [item["embedding"] for item in data["data"]]
            all_embeddings.extend(batch_embeddings)

            # Log first batch embedding dimension for verification
            if i == 0 and batch_embeddings:
                logger.info(f"Embedding dimension: {len(batch_embeddings[0])}")

    return all_embeddings


async def _cohere_embeddings(
    texts: list[str],
    model: str,
    api_key: str,
) -> list[list[float]]:
    """Generate embeddings using Cohere API."""
    import httpx

    batch_size = 96  # Cohere limit
    all_embeddings = []

    async with httpx.AsyncClient() as client:
        for i in range(0, len(texts), batch_size):
            batch = texts[i:i + batch_size]

            response = await client.post(
                "https://api.cohere.ai/v1/embed",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "texts": batch,
                    "input_type": "search_document",
                },
                timeout=60.0,
            )
            response.raise_for_status()

            data = response.json()
            all_embeddings.extend(data["embeddings"])

    return all_embeddings
