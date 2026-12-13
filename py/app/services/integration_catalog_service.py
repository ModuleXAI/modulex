"""
Integration Catalog Sync Service

This service syncs integration metadata from JSON schemas to the database.
It runs on every deployment to ensure database catalog is always up-to-date.
"""
import logging as _logging
startup_log = _logging.getLogger(__name__)

import json
from pathlib import Path
from typing import Dict, Any, List
from sqlalchemy import delete

from ..core.database import AsyncSessionLocal, Base
from ..models.integration import IntegrationCatalog


class IntegrationCatalogService:
    """
    Service for syncing integration catalog from JSON schemas to database.

    Key Design Principles:
    1. TRUNCATE & RELOAD: Every deployment clears and reloads all data
    2. Single Source of Truth: JSON files are authoritative
    3. No manual DB updates: Catalog is always synced from code
    4. Fast queries: DB provides indexed, fast access for API endpoints
    """

    def __init__(self, integrations_base_path: str = None):
        """
        Initialize the catalog sync service.

        Args:
            integrations_base_path: Optional path to integrations folder.
                                   Defaults to py/app/integrations/
        """
        if integrations_base_path:
            self.base_path = Path(integrations_base_path)
        else:
            # Default to py/app/integrations/
            current_file = Path(__file__)
            app_dir = current_file.parent.parent
            self.base_path = app_dir / "integrations"

        self.tools_path = self.base_path / "tools"
        self.llm_providers_path = self.base_path / "llm_providers"

    def _load_json_file(self, file_path: Path) -> Dict[str, Any]:
        """Load and parse a JSON file."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception as e:
            startup_log.debug("Local schema initialization step")
            return None

    def _load_all_tools(self) -> List[Dict[str, Any]]:
        """Load all tool integration schemas.

        Delegates to ``package_loader.load_all_tool_schemas`` so this
        service shares a single source of truth with the OAuth provider
        sync and any other startup task that needs the full tool list.
        """
        from app.integrations.package_loader import load_all_tool_schemas
        return load_all_tool_schemas(legacy_tools_path=self.tools_path)

    def _load_all_llm_providers(self) -> List[Dict[str, Any]]:
        """Load all LLM provider integration schemas from JSON files."""
        if not self.llm_providers_path.exists():
            return []

        providers = []
        for file_path in self.llm_providers_path.glob("*_integration.json"):
            schema = self._load_json_file(file_path)
            if schema:
                schema['integration_type'] = 'llm_provider'
                providers.append(schema)

        from app.services.local_model import catalog_entry
        local = catalog_entry()
        if local:
            providers.append(local)
        return providers

    def _schema_to_catalog_entry(self, schema: Dict[str, Any]) -> Dict[str, Any]:
        """
        Convert JSON schema to catalog entry format.

        Extracts only the fields needed for the catalog table.
        """
        # Get metadata object if it exists
        metadata = schema.get('metadata', {})

        return {
            'name': schema['name'],
            'display_name': schema['display_name'],
            'description': schema['description'],
            'integration_type': schema['integration_type'],
            'logo': schema.get('logo'),
            'app_url': schema.get('app_url'),
            'docs_url': schema.get('docs_url'),
            'categories': schema.get('categories', []),
            'actions': schema.get('actions'),  # Tools only
            'models': schema.get('models'),    # LLM providers only
            'auth_schemas': schema.get("auth_schemas", []),
            'version': schema.get('version'),
            'status': metadata.get('status', 'active'),
            'recommended': metadata.get('recommended', False),
            'extra_metadata': metadata if metadata else None,
        }

    async def sync_catalog(self) -> Dict[str, Any]:
        """
        Sync integration catalog from JSON schemas to database.

        This method:
        1. Creates table if not exists
        2. Loads all tools and LLM providers from JSON files
        3. Clears the integration_catalog table (TRUNCATE)
        4. Inserts all integrations with fresh data
        5. Returns sync statistics

        Returns:
            Dict with sync statistics (synced_count, tools_count, llm_providers_count)
        """
        async with AsyncSessionLocal() as db:
            try:
                # Step 0: Ensure table exists (create if not)
                startup_log.debug("Local schema initialization step")
                from ..core.database import engine

                # Create table if it doesn't exist
                async with engine.begin() as conn:
                    await conn.run_sync(Base.metadata.create_all, tables=[IntegrationCatalog.__table__])

                startup_log.debug("Local schema initialization step")

                # Step 1: Load all integrations from JSON
                startup_log.debug("Local schema initialization step")
                tools = self._load_all_tools()
                llm_providers = self._load_all_llm_providers()

                startup_log.debug("Local schema initialization step")
                startup_log.debug("Local schema initialization step")

                # Step 2: Clear existing catalog (TRUNCATE equivalent)
                startup_log.debug("Local schema initialization step")
                if not tools or not llm_providers:
                    raise RuntimeError("Integration catalog is missing required definitions")
                await db.execute(delete(IntegrationCatalog))

                # Step 3: Insert all integrations
                startup_log.debug("Local schema initialization step")
                synced_count = 0

                # Insert tools
                for tool_schema in tools:
                    catalog_entry = self._schema_to_catalog_entry(tool_schema)
                    catalog_model = IntegrationCatalog(**catalog_entry)
                    db.add(catalog_model)
                    synced_count += 1

                # Insert LLM providers
                for llm_schema in llm_providers:
                    catalog_entry = self._schema_to_catalog_entry(llm_schema)
                    catalog_model = IntegrationCatalog(**catalog_entry)
                    db.add(catalog_model)
                    synced_count += 1

                # Commit all insertions
                await db.commit()

                # Invalidate Redis caches that mirror the catalog. The LLM catalog cache
                # has a 1-hour TTL, so without busting it here a catalog change (e.g. a
                # model status/rename) would not surface in GET /organization/llms or the
                # builder details for up to an hour after deploy.
                try:
                    from ..core.redis_client import redis_client
                    invalidated = await redis_client.invalidate_integration_browse_cache()
                    if invalidated > 0:
                        startup_log.debug("Local schema initialization step")
                    if await redis_client.delete_llm_catalog_cache():
                        startup_log.debug("Local schema initialization step")
                except Exception as cache_error:
                    startup_log.warning("Local schema initialization step")

                result = {
                    'success': True,
                    'synced_count': synced_count,
                    'tools_count': len(tools),
                    'llm_providers_count': len(llm_providers),
                    'message': f'Successfully synced {synced_count} integrations to catalog'
                }

                startup_log.debug("Local schema initialization step")
                return result

            except Exception as e:
                await db.rollback()
                error_msg = f"Failed to sync integration catalog: {str(e)}"
                startup_log.warning("Local schema initialization step")
                return {
                    'success': False,
                    'error': error_msg,
                    'synced_count': 0
                }


# Global service instance
_catalog_service_instance = None


def get_catalog_service() -> IntegrationCatalogService:
    """Get the global IntegrationCatalogService instance."""
    global _catalog_service_instance
    if _catalog_service_instance is None:
        _catalog_service_instance = IntegrationCatalogService()
    return _catalog_service_instance
