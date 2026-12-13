"""
Search Service for Knowledge Base

Provides vector similarity search and hybrid search capabilities.
Uses pgvector for efficient vector operations.

Example:
    service = SearchService(db)

    # Semantic search
    results = await service.search(
        knowledge_base_id=kb_id,
        query="how to configure authentication",
        top_k=5
    )

    # Search with filters
    results = await service.search(
        knowledge_base_id=kb_id,
        query="API endpoints",
        top_k=10,
        filters={"document_id": doc_id}
    )

Author: ModuleX Team
Date: 2025-01-XX
"""

import uuid
import logging
from typing import Dict, List, Optional, Any, Union
from datetime import datetime
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, text, func
from sqlalchemy.orm import selectinload

from app.models.knowledge_base import KnowledgeBase, KBDocument, KBChunk

logger = logging.getLogger(__name__)


class SearchServiceError(Exception):
    """Base exception for search service errors."""


class SearchAccessDeniedError(SearchServiceError):
    """Raised when access to knowledge base is denied."""


class EmbeddingError(SearchServiceError):
    """Raised when embedding generation fails."""


class SearchService:
    """
    Service for searching knowledge base content.

    Provides:
    - Vector similarity search using pgvector
    - Hybrid search (vector + keyword)
    - Metadata filtering
    - Multi-knowledge-base search
    """

    def __init__(self, db: AsyncSession):
        """
        Initialize search service.

        Args:
            db: Database session
        """
        self.db = db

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
            raise SearchAccessDeniedError(
                f"Knowledge base not found or access denied: {knowledge_base_id}"
            )

        return kb

    # ==================== Embedding ====================

    async def _generate_embedding(
        self,
        text: str,
        embedding_config: Dict[str, Any],
        organization_id: str
    ) -> List[float]:
        """
        Generate embedding for text using configured provider.

        Args:
            text: Text to embed
            embedding_config: Embedding configuration from knowledge base
            organization_id: Organization ID for credential lookup

        Returns:
            Embedding vector as list of floats
        """
        # Support both naming conventions (provider/provider_id, model/model_id)
        provider = embedding_config.get("provider") or embedding_config.get("provider_id", "openai")
        model = embedding_config.get("model") or embedding_config.get("model_id", "text-embedding-3-small")
        credential_id = (
            embedding_config.get("provider_credential_id") or
            embedding_config.get("credential_id")
        )
        integration_name = embedding_config.get("integration_name")
        dimension = embedding_config.get("dimension")

        if provider == "local":
            from .local_embeddings import embed
            return (await embed([text]))[0]
        if provider == "openai":
            return await self._generate_openai_embedding(
                text=text,
                model=model,
                credential_id=credential_id,
                organization_id=organization_id,
                integration_name=integration_name,
                dimension=dimension
            )
        elif provider == "cohere":
            return await self._generate_cohere_embedding(
                text=text,
                model=model,
                credential_id=credential_id,
                organization_id=organization_id,
                integration_name=integration_name
            )
        else:
            raise EmbeddingError(f"Unsupported embedding provider: {provider}")

    async def _generate_openai_embedding(
        self,
        text: str,
        model: str,
        credential_id: Optional[str],
        organization_id: str,
        integration_name: Optional[str] = None,
        dimension: Optional[int] = None
    ) -> List[float]:
        """Generate embedding using OpenAI API."""
        try:
            import openai

            # Resolve the selected workspace credential.
            auth_data = await self._embedding_auth(
                credential_id=credential_id,
                organization_id=organization_id,
                provider="openai",
                integration_name=integration_name,
                model_id=model
            )

            from app.services.model_endpoints import custom_base
            client = openai.AsyncOpenAI(api_key=auth_data["api_key"], base_url=custom_base("openai", auth_data))

            # Build embedding request params
            embed_params = {
                "model": model,
                "input": text
            }

            # Add dimensions if specified (for models like text-embedding-3-*)
            if dimension:
                embed_params["dimensions"] = dimension

            response = await client.embeddings.create(**embed_params)

            # Keep the local usage counters in sync with provider usage.
            try:
                self._last_embedding_tokens = int(getattr(response.usage, "prompt_tokens", 0) or 0)
                self._last_embedding_model = model  # catalog model id (NOT the OpenRouter slug)
            except Exception:
                self._last_embedding_tokens = None

            return response.data[0].embedding

        except ImportError:
            raise EmbeddingError("openai package not installed")
        except EmbeddingError:
            raise
        except Exception as e:
            raise EmbeddingError("OpenAI embedding failed.") from None

    async def _generate_cohere_embedding(
        self,
        text: str,
        model: str,
        credential_id: Optional[str],
        organization_id: str,
        integration_name: Optional[str] = None
    ) -> List[float]:
        """Generate embedding using Cohere API."""
        try:
            import cohere

            auth_data = await self._embedding_auth(
                credential_id=credential_id,
                organization_id=organization_id,
                provider="cohere",
                integration_name=integration_name,
                model_id=model
            )

            client = cohere.AsyncClient(api_key=auth_data["api_key"])

            response = await client.embed(
                texts=[text],
                model=model,
                input_type="search_query"
            )

            # Keep the local usage counters in sync with provider usage.
            try:
                toks = 0
                meta = getattr(response, "meta", None)
                billed = getattr(meta, "billed_units", None) if meta is not None else None
                if billed is not None:
                    toks = int(getattr(billed, "input_tokens", 0) or 0)
                if toks <= 0:
                    toks = max(1, len(text) // 4)  # ~4 chars/token heuristic
                    logger.warning(
                        "[retrieval] Cohere returned no token count for model %s; "
                        "estimating %s tokens from input length", model, toks,
                    )
                self._last_embedding_tokens = toks
                self._last_embedding_model = model  # catalog model id
            except Exception:
                self._last_embedding_tokens = None

            return response.embeddings[0]

        except ImportError:
            raise EmbeddingError("cohere package not installed")
        except EmbeddingError:
            raise
        except Exception as e:
            raise EmbeddingError("Cohere embedding failed.") from None

    async def _embedding_auth(
        self,
        credential_id: Optional[str],
        organization_id: str,
        provider: str,
        integration_name: Optional[str] = None,
        model_id: Optional[str] = None
    ) -> dict:
        """Resolve the key and the endpoint from the same workspace credential."""
        from app.services.credential_service import CredentialService

        cred_service = CredentialService(self.db)

        if credential_id:
            # Use specific credential
            cred_data = await cred_service.get_credential_for_execution(
                credential_id=uuid.UUID(credential_id),
                organization_id=organization_id
            )
        else:
            # Find default credential for provider
            from app.models.credential import OrganizationIntegrationCredential
            from sqlalchemy import select, and_

            # Try integration_name first, then provider
            lookup_name = integration_name or provider

            result = await self.db.execute(
                select(OrganizationIntegrationCredential).where(
                    and_(
                        OrganizationIntegrationCredential.organization_id == uuid.UUID(organization_id),
                        OrganizationIntegrationCredential.integration_name == lookup_name,
                        OrganizationIntegrationCredential.is_default == True
                    )
                )
            )
            default_cred = result.scalar_one_or_none()

            if not default_cred:
                raise EmbeddingError(
                    f"No default credential found for {lookup_name}. "
                    f"Please add a {lookup_name} credential to your organization."
                )

            cred_data = await cred_service.get_credential_for_execution(
                credential_id=default_cred.credential_id,
                organization_id=organization_id
            )

        if cred_data.get("integration_name") != provider:
            raise EmbeddingError("Select a matching embedding credential")
        # Extract API key from credential data
        auth_data = cred_data.get("auth_data", {})
        api_key = auth_data.get("api_key")

        if not api_key:
            raise EmbeddingError(f"No API key found in {provider} credential")

        return auth_data

    # ==================== Search ====================

    async def search(
        self,
        knowledge_base_id: uuid.UUID,
        organization_id: str,
        query: str,
        top_k: int = 5,
        min_score: float = 0.0,
        filters: Optional[Dict[str, Any]] = None,
        include_content: bool = True,
        include_metadata: bool = True
    ) -> Dict[str, Any]:
        """
        Perform semantic search on a knowledge base.

        Args:
            knowledge_base_id: Knowledge base ID
            organization_id: Organization ID
            query: Search query text
            top_k: Number of results to return
            min_score: Minimum similarity score (0-1)
            filters: Optional metadata filters
            include_content: Include chunk content in results
            include_metadata: Include chunk metadata in results

        Returns:
            Search results dictionary with matches and metadata

        Example:
            results = await service.search(
                knowledge_base_id=kb_id,
                organization_id=org_id,
                query="authentication setup",
                top_k=5,
                filters={"document_id": doc_id}
            )
        """
        # Validate access
        kb = await self._validate_knowledge_base_access(knowledge_base_id, organization_id)

        # Generate query embedding
        query_embedding = await self._generate_embedding(
            text=query,
            embedding_config=kb.embedding_config,
            organization_id=organization_id
        )

        # Build search query using pgvector cosine distance
        # Lower distance = more similar, so we ORDER BY distance ASC
        # Convert distance to similarity score: 1 - distance
        results = await self._vector_search(
            knowledge_base_id=knowledge_base_id,
            query_embedding=query_embedding,
            top_k=top_k,
            min_score=min_score,
            filters=filters
        )

        # Format results
        matches = []
        for chunk, score, doc_filename in results:
            match = {
                "chunk_id": str(chunk.id),
                "document_id": str(chunk.document_id),
                "document_filename": doc_filename,
                "chunk_index": chunk.chunk_index,
                "score": score
            }

            if include_content:
                match["content"] = chunk.content

            if include_metadata:
                match["metadata"] = chunk.chunk_metadata or {}

            matches.append(match)

        return {
            "query": query,
            "knowledge_base_id": str(knowledge_base_id),
            "top_k": top_k,
            "total_matches": len(matches),
            "matches": matches
        }

    async def _vector_search(
        self,
        knowledge_base_id: uuid.UUID,
        query_embedding: List[float],
        top_k: int,
        min_score: float,
        filters: Optional[Dict[str, Any]]
    ) -> List[tuple]:
        """
        Execute vector similarity search using pgvector.

        Returns list of (chunk, score, document_filename) tuples.
        """
        logger.debug(f"Vector search: query dimension = {len(query_embedding)}")

        # Convert embedding to string format for pgvector
        # Embed directly in SQL since asyncpg has issues with ::vector type cast in params
        embedding_str = f"'[{','.join(str(x) for x in query_embedding)}]'::vector"

        # Build base query with cosine distance using CTE
        # 1 - cosine_distance gives similarity score
        # Using CTE to compute score once and filter/sort on it
        base_sql = f"""
            WITH scored_chunks AS (
                SELECT
                    c.id,
                    c.document_id,
                    c.knowledge_base_id,
                    c.content,
                    c.chunk_index,
                    c.token_count,
                    c.start_char,
                    c.end_char,
                    c.metadata,
                    c.created_at,
                    d.filename as document_filename,
                    1 - (c.embedding <=> {embedding_str}) as score
                FROM kb_chunks c
                JOIN kb_documents d ON c.document_id = d.id
                WHERE c.knowledge_base_id = :kb_id
                AND c.embedding IS NOT NULL
            )
            SELECT * FROM scored_chunks
            WHERE score >= {float(min_score)}
        """

        params = {
            "kb_id": str(knowledge_base_id)
        }

        # Add filters (referencing CTE columns without table alias)
        filter_clauses = []
        if filters:
            if "document_id" in filters:
                filter_clauses.append("document_id = :doc_id")
                params["doc_id"] = str(filters["document_id"])

            if "document_ids" in filters:
                doc_ids = [str(d) for d in filters["document_ids"]]
                placeholders = ",".join(f":doc_{i}" for i in range(len(doc_ids)))
                filter_clauses.append(f"document_id IN ({placeholders})")
                for i, doc_id in enumerate(doc_ids):
                    params[f"doc_{i}"] = doc_id

        if filter_clauses:
            base_sql = base_sql + " AND " + " AND ".join(filter_clauses)

        # Add ordering and limit
        base_sql = base_sql + " ORDER BY score DESC LIMIT :limit"
        params["limit"] = top_k

        logger.debug(f"Vector search SQL (preview): {base_sql[:200]}...")
        logger.debug(f"Vector search params: kb_id={params.get('kb_id')}, limit={params.get('limit')}")

        result = await self.db.execute(text(base_sql), params)
        rows = result.fetchall()

        logger.debug(f"Vector search: returned {len(rows)} rows")

        # Convert to chunk objects with score
        results = []
        for row in rows:
            # asyncpg returns UUID objects directly, no need to parse
            # Handle both asyncpg UUID and string UUID
            row_id = row.id if isinstance(row.id, uuid.UUID) else uuid.UUID(str(row.id))
            row_doc_id = row.document_id if isinstance(row.document_id, uuid.UUID) else uuid.UUID(str(row.document_id))
            row_kb_id = row.knowledge_base_id if isinstance(row.knowledge_base_id, uuid.UUID) else uuid.UUID(str(row.knowledge_base_id))

            chunk = KBChunk(
                id=row_id,
                document_id=row_doc_id,
                knowledge_base_id=row_kb_id,
                content=row.content,
                chunk_index=row.chunk_index,
                token_count=row.token_count,
                start_char=row.start_char,
                end_char=row.end_char,
                chunk_metadata=row.metadata,
                created_at=row.created_at
            )
            results.append((chunk, row.score, row.document_filename))

        return results

    async def search_multiple(
        self,
        knowledge_base_ids: List[uuid.UUID],
        organization_id: str,
        query: str,
        top_k: int = 5,
        min_score: float = 0.0,
        include_content: bool = True
    ) -> Dict[str, Any]:
        """
        Search across multiple knowledge bases.

        Args:
            knowledge_base_ids: List of knowledge base IDs
            organization_id: Organization ID
            query: Search query
            top_k: Number of results per knowledge base
            min_score: Minimum similarity score
            include_content: Include chunk content

        Returns:
            Combined search results from all knowledge bases
        """
        all_matches = []

        for kb_id in knowledge_base_ids:
            try:
                result = await self.search(
                    knowledge_base_id=kb_id,
                    organization_id=organization_id,
                    query=query,
                    top_k=top_k,
                    min_score=min_score,
                    include_content=include_content
                )
                all_matches.extend(result["matches"])
            except SearchAccessDeniedError:
                # Skip KBs user doesn't have access to
                continue

        # Sort by score and take top_k overall
        all_matches.sort(key=lambda x: x["score"], reverse=True)
        top_matches = all_matches[:top_k]

        return {
            "query": query,
            "knowledge_bases_searched": len(knowledge_base_ids),
            "top_k": top_k,
            "total_matches": len(top_matches),
            "matches": top_matches
        }

    # ==================== Hybrid Search ====================

    async def hybrid_search(
        self,
        knowledge_base_id: uuid.UUID,
        organization_id: str,
        query: str,
        top_k: int = 5,
        keyword_weight: float = 0.3,
        semantic_weight: float = 0.7,
        min_score: float = 0.0,
        filters: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Perform hybrid search combining keyword and semantic search.

        Args:
            knowledge_base_id: Knowledge base ID
            organization_id: Organization ID
            query: Search query
            top_k: Number of results
            keyword_weight: Weight for keyword matching (0-1)
            semantic_weight: Weight for semantic matching (0-1)
            min_score: Minimum combined score
            filters: Optional metadata filters

        Returns:
            Hybrid search results
        """
        # Validate access
        kb = await self._validate_knowledge_base_access(knowledge_base_id, organization_id)

        # Get semantic search results
        semantic_results = await self.search(
            knowledge_base_id=knowledge_base_id,
            organization_id=organization_id,
            query=query,
            top_k=top_k * 2,  # Get more for reranking
            min_score=0.0,  # Filter later
            filters=filters
        )

        # Get keyword search results using PostgreSQL full-text search
        keyword_results = await self._keyword_search(
            knowledge_base_id=knowledge_base_id,
            query=query,
            top_k=top_k * 2,
            filters=filters
        )

        # Combine scores
        chunk_scores = {}

        for match in semantic_results["matches"]:
            chunk_id = match["chunk_id"]
            chunk_scores[chunk_id] = {
                "semantic_score": match["score"] * semantic_weight,
                "keyword_score": 0,
                "data": match
            }

        for chunk_id, keyword_score in keyword_results.items():
            if chunk_id in chunk_scores:
                chunk_scores[chunk_id]["keyword_score"] = keyword_score * keyword_weight
            else:
                # Get chunk data for keyword-only matches
                chunk_scores[chunk_id] = {
                    "semantic_score": 0,
                    "keyword_score": keyword_score * keyword_weight,
                    "data": None  # Will need to fetch
                }

        # Calculate combined scores and filter
        results = []
        for chunk_id, scores in chunk_scores.items():
            combined = scores["semantic_score"] + scores["keyword_score"]
            if combined >= min_score and scores["data"]:
                result = scores["data"].copy()
                result["score"] = combined
                result["semantic_score"] = scores["semantic_score"] / semantic_weight if semantic_weight > 0 else 0
                result["keyword_score"] = scores["keyword_score"] / keyword_weight if keyword_weight > 0 else 0
                results.append(result)

        # Sort and limit
        results.sort(key=lambda x: x["score"], reverse=True)
        results = results[:top_k]

        return {
            "query": query,
            "knowledge_base_id": str(knowledge_base_id),
            "search_type": "hybrid",
            "weights": {
                "keyword": keyword_weight,
                "semantic": semantic_weight
            },
            "top_k": top_k,
            "total_matches": len(results),
            "matches": results
        }

    async def _keyword_search(
        self,
        knowledge_base_id: uuid.UUID,
        query: str,
        top_k: int,
        filters: Optional[Dict[str, Any]]
    ) -> Dict[str, float]:
        """
        Perform keyword search using PostgreSQL full-text search.

        Returns dict of chunk_id -> relevance score.
        """
        # Build tsquery from search terms
        search_terms = query.replace("'", "''")

        query_sql = text("""
            SELECT
                c.id::text as chunk_id,
                ts_rank(
                    to_tsvector('english', c.content),
                    plainto_tsquery('english', :query)
                ) as rank
            FROM kb_chunks c
            WHERE c.knowledge_base_id = :kb_id
            AND to_tsvector('english', c.content) @@ plainto_tsquery('english', :query)
            ORDER BY rank DESC
            LIMIT :limit
        """)

        params = {
            "kb_id": str(knowledge_base_id),
            "query": search_terms,
            "limit": top_k
        }

        result = await self.db.execute(query_sql, params)
        rows = result.fetchall()

        # Normalize scores to 0-1 range
        if not rows:
            return {}

        max_rank = max(row.rank for row in rows) or 1
        return {
            row.chunk_id: row.rank / max_rank
            for row in rows
        }

    # ==================== Retrieval for RAG ====================

    async def retrieve_context(
        self,
        knowledge_base_id: uuid.UUID,
        organization_id: str,
        query: str,
        max_tokens: int = 2000,
        top_k: int = 10,
        min_score: float = 0.3
    ) -> str:
        """
        Retrieve context for RAG (Retrieval-Augmented Generation).

        Returns concatenated chunks formatted for LLM context.

        Args:
            knowledge_base_id: Knowledge base ID
            organization_id: Organization ID
            query: Search query
            max_tokens: Maximum tokens in context
            top_k: Maximum number of chunks
            min_score: Minimum similarity score

        Returns:
            Formatted context string for LLM
        """
        results = await self.search(
            knowledge_base_id=knowledge_base_id,
            organization_id=organization_id,
            query=query,
            top_k=top_k,
            min_score=min_score,
            include_content=True,
            include_metadata=True
        )

        if not results["matches"]:
            return ""

        # Build context with source attribution
        context_parts = []
        total_tokens = 0

        for match in results["matches"]:
            chunk_tokens = match.get("token_count") or len(match["content"].split()) * 1.3
            if total_tokens + chunk_tokens > max_tokens:
                break

            source = f"[Source: {match['document_filename']}, Chunk {match['chunk_index'] + 1}]"
            context_parts.append(f"{source}\n{match['content']}")
            total_tokens += chunk_tokens

        return "\n\n---\n\n".join(context_parts)

    async def retrieve_for_workflow(
        self,
        credential_id: uuid.UUID,
        organization_id: str,
        query: str,
        top_k: int = 5,
        min_score: float = 0.3,
        output_format: str = "chunks"
    ) -> Dict[str, Any]:
        """
        Retrieve from knowledge base using credential ID.

        This method is used by workflow nodes that reference
        knowledge bases via credentials.

        Args:
            credential_id: Credential ID linked to knowledge base
            organization_id: Organization ID
            query: Search query
            top_k: Number of results
            min_score: Minimum score
            output_format: "chunks" | "context" | "both"

        Returns:
            Retrieval results in requested format
        """
        from app.services.credential_service import CredentialService
        from app.core.encryption import decrypt_credential_data

        # Get knowledge base ID from credential
        cred_service = CredentialService(self.db)
        cred_data = await cred_service.get_credential_for_execution(
            credential_id=credential_id,
            organization_id=organization_id
        )

        auth_data = cred_data.get("auth_data", {})
        kb_id = auth_data.get("knowledge_base_id")

        if not kb_id:
            raise SearchServiceError(
                "Credential is not linked to a knowledge base"
            )

        # Perform search
        results = await self.search(
            knowledge_base_id=uuid.UUID(kb_id),
            organization_id=organization_id,
            query=query,
            top_k=top_k,
            min_score=min_score
        )

        if output_format == "context":
            context = await self.retrieve_context(
                knowledge_base_id=uuid.UUID(kb_id),
                organization_id=organization_id,
                query=query,
                max_tokens=2000,
                top_k=top_k,
                min_score=min_score
            )
            return {"context": context}

        elif output_format == "both":
            context = await self.retrieve_context(
                knowledge_base_id=uuid.UUID(kb_id),
                organization_id=organization_id,
                query=query,
                max_tokens=2000,
                top_k=top_k,
                min_score=min_score
            )
            return {
                "chunks": results["matches"],
                "context": context
            }

        return {"chunks": results["matches"]}
