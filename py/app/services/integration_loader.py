"""
Integration Loader Service

This service loads integration metadata from the database catalog.
The catalog is synced from JSON schemas on every deployment.

Integration schemas are used for credential management UI, NOT for tool execution.
Tool execution uses tools (py/app/tools/).
"""

from typing import Dict, List, Optional, Any
from enum import Enum
from sqlalchemy import select

from ..core.database import AsyncSessionLocal
from ..models.integration import IntegrationCatalog


class IntegrationType(str, Enum):
    """Integration type enum"""
    TOOL = "tool"
    LLM_PROVIDER = "llm_provider"


class IntegrationLoaderError(Exception):
    """Base exception for integration loader errors"""


class IntegrationNotFoundError(IntegrationLoaderError):
    """Raised when integration not found"""


class IntegrationLoader:
    """
    Load and manage integration metadata from database catalog.

    This loader reads from the integration_catalog table which is
    synced from JSON schemas on every deployment.

    Example:
        loader = IntegrationLoader()

        # Get all tools
        tools = await loader.get_all_tools()

        # Get specific integration
        github = await loader.get_integration("github")

        # Get auth schemas for an integration
        auth_schemas = await loader.get_auth_schemas("github")
    """

    @staticmethod
    def _catalog_to_dict(catalog: IntegrationCatalog) -> Dict[str, Any]:
        """Convert IntegrationCatalog model to dictionary format."""
        return {
            "name": catalog.name,
            "display_name": catalog.display_name,
            "description": catalog.description,
            "integration_type": catalog.integration_type,
            "logo": catalog.logo,
            "app_url": catalog.app_url,
            "docs_url": catalog.docs_url,
            "categories": catalog.categories or [],
            "actions": catalog.actions,
            "models": catalog.models,
            "auth_schemas": catalog.auth_schemas or [],
            "version": catalog.version,
            "status": catalog.status,
            "recommended": catalog.recommended,
            "metadata": catalog.extra_metadata or {},
        }

    async def load_tool_integrations(self) -> Dict[str, Dict[str, Any]]:
        """
        Load all tool integration metadata from database.

        Returns:
            Dictionary mapping tool names to their metadata
        """
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(IntegrationCatalog).where(
                    IntegrationCatalog.integration_type == IntegrationType.TOOL.value
                )
            )
            tools_models = result.scalars().all()

            tools = {}
            for tool_model in tools_models:
                tool_dict = self._catalog_to_dict(tool_model)
                tools[tool_model.name] = tool_dict

            return tools

    async def load_llm_integrations(self) -> Dict[str, Dict[str, Any]]:
        """
        Load all LLM provider integration metadata from database.

        Returns:
            Dictionary mapping LLM provider names to their metadata
        """
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(IntegrationCatalog).where(
                    IntegrationCatalog.integration_type == IntegrationType.LLM_PROVIDER.value
                )
            )
            llm_models = result.scalars().all()

            llm_providers = {}
            for llm_model in llm_models:
                llm_dict = self._catalog_to_dict(llm_model)
                llm_providers[llm_model.name] = llm_dict

            return llm_providers

    async def get_all_integrations(self) -> Dict[str, Dict[str, Any]]:
        """
        Load all integrations (tools and LLM providers) from database.

        Returns:
            Dictionary with 'tools' and 'llm_providers' keys
        """
        tools = await self.load_tool_integrations()
        llm_providers = await self.load_llm_integrations()

        return {
            "tools": tools,
            "llm_providers": llm_providers
        }

    async def get_integration(
        self,
        name: str,
        integration_type: Optional[IntegrationType] = None
    ) -> Dict[str, Any]:
        """
        Get a specific integration by name from database.

        Args:
            name: Integration name (e.g., 'github', 'openai')
            integration_type: Optional type filter

        Returns:
            Integration metadata dictionary

        Raises:
            IntegrationNotFoundError: If integration not found
        """
        async with AsyncSessionLocal() as db:
            query = select(IntegrationCatalog).where(
                IntegrationCatalog.name == name
            )

            if integration_type:
                query = query.where(
                    IntegrationCatalog.integration_type == integration_type.value
                )

            result = await db.execute(query)
            catalog = result.scalar_one_or_none()

            if not catalog:
                raise IntegrationNotFoundError(f"Integration not found: {name}")

            return self._catalog_to_dict(catalog)

    async def get_integration_by_name(self, name: str) -> Dict[str, Any]:
        """
        Alias for get_integration for backward compatibility.

        Args:
            name: Integration name

        Returns:
            Integration metadata dictionary
        """
        return await self.get_integration(name)

    async def get_auth_schemas(self, integration_name: str) -> List[Dict[str, Any]]:
        """
        Get auth schemas for a specific integration.

        Args:
            integration_name: Name of the integration

        Returns:
            List of auth schemas

        Raises:
            IntegrationNotFoundError: If integration not found
        """
        integration = await self.get_integration(integration_name)
        return integration.get("auth_schemas", [])

    async def get_all_tools(self) -> Dict[str, Dict[str, Any]]:
        """
        Get all tool integrations.

        Returns:
            Dictionary of tool integrations
        """
        return await self.load_tool_integrations()

    async def get_all_llm_providers(self) -> Dict[str, Dict[str, Any]]:
        """
        Get all LLM provider integrations.

        Returns:
            Dictionary of LLM provider integrations
        """
        return await self.load_llm_integrations()

    async def get_integration_metadata(self, name: str) -> Dict[str, Any]:
        """
        Get metadata for an integration (display info only).

        Args:
            name: Integration name

        Returns:
            Dictionary with display metadata
        """
        integration = await self.get_integration(name)

        # Return same structure for consistency
        return {
            "name": integration.get("name"),
            "display_name": integration.get("display_name"),
            "description": integration.get("description"),
            "logo": integration.get("logo"),
            "app_url": integration.get("app_url"),
            "docs_url": integration.get("docs_url"),
            "categories": integration.get("categories", []),
            "integration_type": integration.get("integration_type"),
            "version": integration.get("version"),
            "status": integration.get("status", "active"),
            "recommended": integration.get("recommended", False)
        }

    async def list_integrations(
        self,
        category: Optional[str] = None,
        include_details: bool = False,
    ) -> List[Dict[str, Any]]:
        """
        List all available integrations with metadata.

        Args:
            category: Optional category filter
            include_details: If True, include actions, models, and auth_schemas
                in each entry. A single SELECT returns them — callers that need
                this data should prefer this flag over per-item get_integration
                lookups to avoid an N+1 query pattern.

        Returns:
            List of integration metadata
        """
        async with AsyncSessionLocal() as db:
            query = select(IntegrationCatalog)

            # Filter by category if specified (using JSONB contains)
            if category:
                # PostgreSQL JSONB contains operator
                query = query.where(
                    IntegrationCatalog.categories.contains([category])
                )

            result = await db.execute(query)
            catalogs = result.scalars().all()

            integrations = []
            for catalog in catalogs:
                metadata = {
                    "name": catalog.name,
                    "display_name": catalog.display_name,
                    "description": catalog.description,
                    "logo": catalog.logo,
                    "app_url": catalog.app_url,
                    "docs_url": catalog.docs_url,
                    "categories": catalog.categories or [],
                    "integration_type": catalog.integration_type,
                    "version": catalog.version,
                    "status": catalog.status,
                    "recommended": catalog.recommended,
                }
                if include_details:
                    metadata["actions"] = catalog.actions
                    metadata["models"] = catalog.models
                    metadata["auth_schemas"] = catalog.auth_schemas or []
                integrations.append(metadata)

            return integrations

    async def get_categories(self) -> List[str]:
        """
        Get all unique categories across all integrations.

        Returns:
            List of category names
        """
        async with AsyncSessionLocal() as db:
            # Get all integrations
            result = await db.execute(select(IntegrationCatalog))
            catalogs = result.scalars().all()

            # Extract unique categories
            categories = set()
            for catalog in catalogs:
                if catalog.categories:
                    categories.update(catalog.categories)

            return sorted(list(categories))


# Global instance
_loader_instance: Optional[IntegrationLoader] = None


def get_integration_loader() -> IntegrationLoader:
    """
    Get the global IntegrationLoader instance.

    Returns:
        IntegrationLoader instance
    """
    global _loader_instance
    if _loader_instance is None:
        _loader_instance = IntegrationLoader()
    return _loader_instance
