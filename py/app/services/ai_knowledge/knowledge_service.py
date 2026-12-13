"""
AI Knowledge Service

Provides comprehensive knowledge for AI-powered workflow generation.
Combines static schema knowledge (from JSON files) with dynamic integration
data (from database) to enable LLM-based workflow generation.
"""

import json
import logging
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...core.database import AsyncSessionLocal
from ...models.integration import IntegrationCatalog

logger = logging.getLogger(__name__)


class AIKnowledgeService:
    """
    Central service for AI workflow generation knowledge.

    Provides:
    - Static schema knowledge (node types, operations, patterns)
    - Dynamic integration knowledge (tools, LLM providers)
    - Example workflow patterns
    - Caching for performance
    """

    def __init__(self):
        """Initialize the AI Knowledge Service."""
        # Paths
        current_file = Path(__file__)
        self.data_path = current_file.parent.parent.parent.parent / "data" / "ai_knowledge"
        # Cache
        self._static_knowledge_cache: Optional[Dict[str, Any]] = None

    def _load_static_knowledge(self) -> Dict[str, Any]:
        """Load static knowledge from JSON file."""
        if self._static_knowledge_cache is not None:
            return self._static_knowledge_cache

        static_file = self.data_path / "static_knowledge.json"
        if not static_file.exists():
            logger.warning(f"Static knowledge file not found: {static_file}")
            return {}

        try:
            with open(static_file, 'r', encoding='utf-8') as f:
                self._static_knowledge_cache = json.load(f)
                return self._static_knowledge_cache
        except Exception as e:
            logger.error(f"Failed to load static knowledge: {e}")
            return {}

    async def get_tools(self, db: Optional[AsyncSession] = None) -> List[Dict[str, Any]]:
        """
        Get all available tool integrations from database.

        Returns simplified tool definitions for AI consumption.
        """
        async def _fetch_tools(session: AsyncSession) -> List[Dict[str, Any]]:
            result = await session.execute(
                select(IntegrationCatalog).where(
                    IntegrationCatalog.integration_type == 'tool',
                    IntegrationCatalog.status == 'active'
                )
            )
            tools = result.scalars().all()

            return [
                {
                    "name": tool.name,
                    "display_name": tool.display_name,
                    "description": tool.description,
                    "categories": tool.categories or [],
                    "actions": self._simplify_actions(tool.actions or []),
                    "auth_required": len(tool.auth_schemas or []) > 0
                }
                for tool in tools
            ]

        if db is not None:
            return await _fetch_tools(db)

        async with AsyncSessionLocal() as session:
            return await _fetch_tools(session)

    async def get_llm_providers(self, db: Optional[AsyncSession] = None) -> List[Dict[str, Any]]:
        """
        Get all available LLM providers from database.

        Returns simplified provider definitions for AI consumption.
        """
        async def _fetch_providers(session: AsyncSession) -> List[Dict[str, Any]]:
            result = await session.execute(
                select(IntegrationCatalog).where(
                    IntegrationCatalog.integration_type == 'llm_provider',
                    IntegrationCatalog.status == 'active'
                )
            )
            providers = result.scalars().all()

            return [
                {
                    "name": provider.name,
                    "display_name": provider.display_name,
                    "description": provider.description,
                    "models": self._simplify_models(provider.models or [])
                }
                for provider in providers
            ]

        if db is not None:
            return await _fetch_providers(db)

        async with AsyncSessionLocal() as session:
            return await _fetch_providers(session)

    async def get_integration_details(
        self,
        integration_name: str,
        db: Optional[AsyncSession] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Get detailed information about a specific integration.

        Includes all actions/models and their full parameter schemas.
        """
        async def _fetch_details(session: AsyncSession) -> Optional[Dict[str, Any]]:
            result = await session.execute(
                select(IntegrationCatalog).where(
                    IntegrationCatalog.name == integration_name
                )
            )
            integration = result.scalar_one_or_none()

            if not integration:
                return None

            return {
                "name": integration.name,
                "display_name": integration.display_name,
                "description": integration.description,
                "integration_type": integration.integration_type,
                "categories": integration.categories or [],
                "actions": integration.actions or [],
                "models": integration.models or [],
                "auth_schemas": integration.auth_schemas or []
            }

        if db is not None:
            return await _fetch_details(db)

        async with AsyncSessionLocal() as session:
            return await _fetch_details(session)

    def _simplify_actions(self, actions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Simplify action definitions for AI consumption."""
        return [
            {
                "name": action.get("name"),
                "description": action.get("description"),
                "parameters": self._extract_parameter_names(action.get("parameters", {}))
            }
            for action in actions
        ]

    def _simplify_models(self, models: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Simplify model definitions for AI consumption."""
        return [
            {
                "id": model.get("id"),
                "display_name": model.get("display_name"),
                "supports_vision": model.get("supports_vision", False),
                "max_output_tokens": model.get("max_output_tokens")
            }
            for model in models
        ]

    def _extract_parameter_names(self, parameters: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Extract parameter names and basic info from schema."""
        result = []
        for name, schema in parameters.items():
            result.append({
                "name": name,
                "type": schema.get("type", "string"),
                "required": schema.get("required", False),
                "description": schema.get("description", "")
            })
        return result

    def get_workflow_schema(self) -> Dict[str, Any]:
        """
        Get complete workflow schema knowledge.

        Includes node types, transformer operations, and reference syntax.
        """
        static = self._load_static_knowledge()
        return static.get("workflow_schema", {})

    def get_node_types(self) -> List[Dict[str, Any]]:
        """Get all available node types with their configurations."""
        static = self._load_static_knowledge()
        return static.get("workflow_schema", {}).get("node_types", [])

    def get_transformer_operations(self) -> Dict[str, Any]:
        """Get all available transformer operations."""
        static = self._load_static_knowledge()
        return static.get("workflow_schema", {}).get("transformer_operations", {})

    def get_workflow_patterns(self) -> List[Dict[str, Any]]:
        """Get common workflow patterns for reference."""
        static = self._load_static_knowledge()
        return static.get("workflow_patterns", [])

    def get_example_workflows(self, pattern_filter: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        Get example workflows.

        Note: Example workflow files have been removed.
        Returns workflow patterns from static knowledge as reference instead.
        """
        return []

    async def get_complete_knowledge(self, db: Optional[AsyncSession] = None) -> Dict[str, Any]:
        """
        Get complete AI knowledge combining static and dynamic sources.

        This is the main method for feeding knowledge to the AI agent.
        """
        static = self._load_static_knowledge()

        # Get dynamic integrations
        tools = await self.get_tools(db)
        llm_providers = await self.get_llm_providers(db)

        return {
            "version": static.get("version", "1.0.0"),
            "generated_at": datetime.utcnow().isoformat(),
            "workflow_schema": static.get("workflow_schema", {}),
            "workflow_patterns": static.get("workflow_patterns", []),
            "best_practices": static.get("best_practices", {}),
            "integrations": {
                "tools": tools,
                "llm_providers": llm_providers
            }
        }

    def get_node_types_summary(self) -> str:
        """
        Get a concise summary of node types for system prompts.

        Returns a formatted string suitable for LLM consumption.
        """
        node_types = self.get_node_types()

        lines = []
        for nt in node_types:
            type_name = nt.get("type", "")
            desc = nt.get("description", "")
            when_to_use = nt.get("when_to_use", "")
            lines.append(f"- **{type_name}**: {desc}")
            if when_to_use:
                lines.append(f"  When to use: {when_to_use}")

        return "\n".join(lines)

    def invalidate_cache(self):
        """Invalidate all cached data."""
        self._static_knowledge_cache = None
        self._examples_cache = None
        logger.info("AI Knowledge cache invalidated")


# Global service instance
_ai_knowledge_service: Optional[AIKnowledgeService] = None


def get_ai_knowledge_service() -> AIKnowledgeService:
    """Get the global AIKnowledgeService instance."""
    global _ai_knowledge_service
    if _ai_knowledge_service is None:
        _ai_knowledge_service = AIKnowledgeService()
    return _ai_knowledge_service
