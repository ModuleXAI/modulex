"""Agentic knowledge (RAG) tools for the assistant profile.

Unlike the legacy /workflows/run LLM mode — which ran a vector search on EVERY
turn (FE-attached knowledge_config, unconditional injection) — the assistant
decides WHEN retrieval is relevant and WHICH knowledge base to search:

  - list_knowledge_bases(): the org's KBs (id, name, description) so the agent
    can match the user's question to the right KB by name/topic.
  - search_knowledge(query, knowledge_base_id): semantic search over ONE KB.

Credentials, embeddings, and vector store are resolved INTERNALLY by
SearchService (which org-validates the KB) — the agent only ever supplies a
knowledge_base_id from the org's own list and a query, never a credential.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

# Per-match content cap so a few large chunks don't blow the agent context.
_MAX_MATCH_CHARS = 1500


def create_knowledge_tools(
    organization_id: str,
    db_session_maker: Any,
) -> List[Callable]:
    """Build the knowledge tools bound to this org context."""

    async def list_knowledge_bases() -> Dict[str, Any]:
        """List the organization's knowledge bases (stored document collections).

        Call this when the user's question might be answerable from their own
        uploaded documents, to find the relevant knowledge base by name/topic
        before searching it. Returns id, name, description, and document count
        for each active knowledge base. If the list is empty, the org has no
        knowledge bases — answer from your own knowledge instead.
        """
        from app.services.knowledge.knowledge_base_service import KnowledgeBaseService

        async with db_session_maker() as db:
            svc = KnowledgeBaseService(db)
            kbs = await svc.list_knowledge_bases(organization_id, status="active")

        return {
            "knowledge_bases": [
                {
                    "knowledge_base_id": str(kb.get("id")),
                    "name": kb.get("name"),
                    "description": kb.get("description"),
                    "document_count": (kb.get("stats") or {}).get("document_count")
                    if isinstance(kb.get("stats"), dict)
                    else kb.get("document_count"),
                }
                for kb in kbs
            ],
            "count": len(kbs),
        }

    async def search_knowledge(
        query: str,
        knowledge_base_id: str,
        top_k: int = 5,
    ) -> Dict[str, Any]:
        """Semantic search over ONE of the organization's knowledge bases.

        Use this ONLY when the user's question may be answerable from their
        stored documents — skip it for general/chit-chat questions (that is the
        whole point: retrieval is on-demand, not every message). First call
        `list_knowledge_bases` to pick the relevant `knowledge_base_id`.

        Args:
            query: the natural-language search query.
            knowledge_base_id: id of the KB to search (from list_knowledge_bases).
            top_k: number of chunks to return (default 5).

        Returns matches (content + similarity score + source), or an empty list
        if nothing relevant is found.
        """
        from app.services.knowledge.search_service import SearchService

        try:
            kb_uuid = uuid.UUID(str(knowledge_base_id))
        except (ValueError, AttributeError, TypeError):
            return {"status": "error", "error": "knowledge_base_id must be a valid id from list_knowledge_bases."}

        try:
            async with db_session_maker() as db:
                svc = SearchService(db)
                results = await svc.search(
                    knowledge_base_id=kb_uuid,
                    organization_id=organization_id,  # org-validated inside search()
                    query=query,
                    top_k=top_k,
                    min_score=0.3,
                )
        except Exception as exc:  # pragma: no cover — surface as a tool error
            logger.warning(
                "[search_knowledge] kb=%s failed: %s", knowledge_base_id, exc
            )
            return {"status": "error", "error": str(exc)[:300]}

        matches = results.get("matches", []) if isinstance(results, dict) else []
        out = []
        for m in matches:
            content = m.get("content", "") or ""
            out.append({
                "content": content[:_MAX_MATCH_CHARS],
                "score": m.get("score"),
                # SearchService emits `document_filename`; fall back for forward-compat.
                "source": (
                    m.get("document_filename")
                    or m.get("document_name")
                    or m.get("filename")
                    or m.get("document_id")
                ),
            })

        return {"status": "ok", "matches": out, "count": len(out)}

    return [list_knowledge_bases, search_knowledge]
