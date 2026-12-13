"""
Sync OAuth2 providers from integration schemas to database

⚠️ MIGRATION TYPE: RECURRING (Runs on every startup)
This migration syncs modulex_oauth_providers table with integration schemas.

Flow:
1. Load all tool integration schemas (modulex_integrations package +
   legacy py/app/integrations/tools/*_integration.json fallback).
2. Extract OAuth2 auth schemas with setup_environment_variables.
3. Check if environment variables exist in config.
4. Safety guard: refuse to TRUNCATE if the loader returned 0 schemas
   (signals a missing/broken modulex_integrations install).
5. Clear and repopulate modulex_oauth_providers table.

This ensures the database always reflects the current integration schemas
and available OAuth2 credentials from environment configuration.

Author: ModuleX Team
Date: 2025-10-19
"""
import logging
import json
from pathlib import Path
from typing import List, Dict, Optional
from sqlalchemy import text

from app.core.database import AsyncSessionLocal
from app.core.config import _get_secret
from app.core.encryption import encrypt_oauth_provider_value

logger = logging.getLogger(__name__)


async def load_integration_schemas() -> List[Dict]:
    """Load all tool integration schemas (package + legacy JSON fallback).

    Delegates to ``app.integrations.package_loader.load_all_tool_schemas``
    so this sync shares a single source of truth with
    ``IntegrationCatalogService``. Before the integrations-repo split this
    function scanned the filesystem directly, which silently broke after
    60+ tool schemas moved into the ``modulex_integrations`` distribution.
    """
    from app.integrations.package_loader import load_all_tool_schemas
    legacy_path = Path(__file__).parent.parent.parent / "app" / "integrations" / "tools"
    return load_all_tool_schemas(legacy_tools_path=legacy_path)


def extract_oauth2_providers(schemas: List[Dict]) -> List[Dict]:
    """Extract OAuth2 provider configurations from integration schemas"""
    providers = []

    for schema in schemas:
        integration_name = schema.get("name")
        display_name = schema.get("display_name", integration_name)
        auth_schemas = schema.get("auth_schemas", [])

        for auth_schema in auth_schemas:
            if auth_schema.get("auth_type") != "oauth2":
                continue

            oauth_config = auth_schema.get("oauth_config", {})
            setup_vars = auth_schema.get("setup_environment_variables", [])

            # Extract client_id and client_secret variable names
            client_id_var = None
            client_secret_var = None

            for var in setup_vars:
                var_name = var.get("name", "")
                # Variable names are already uppercase in the new convention
                if "CLIENT_ID" in var_name:
                    client_id_var = var_name
                elif "CLIENT_SECRET" in var_name:
                    client_secret_var = var_name

            if not client_id_var or not client_secret_var:
                logger.warning(
                    f"OAuth2 schema for {integration_name} missing CLIENT_ID or CLIENT_SECRET variable names"
                )
                continue

            # Resolve credentials directly via _get_secret (env → Key Vault).
            # We can't go through `settings.X` here because the Settings class
            # only declares attributes for a curated subset of OAuth providers;
            # newer integrations shipped by modulex_integrations (linkedin,
            # jira, zoom, docusign, …) would silently be skipped otherwise.
            client_id = _get_secret(client_id_var, "") or None
            client_secret = _get_secret(client_secret_var, "") or None

            if not client_id or not client_secret:
                logger.info(
                    f"OAuth2 credentials not configured for {integration_name} "
                    f"({client_id_var}, {client_secret_var})"
                )
                continue

            # Build provider configuration
            provider = {
                "provider_name": integration_name,
                "display_name": display_name,
                "client_id": client_id,
                "client_secret": client_secret,
                "auth_url": oauth_config.get("auth_url", ""),
                "token_url": oauth_config.get("token_url", ""),
                "scopes": oauth_config.get("scopes", []),
                "token_auth_method": oauth_config.get("token_auth_method", "body"),
            }

            providers.append(provider)
            logger.info(f"✓ Found OAuth2 provider: {integration_name} (credentials available)")

    return providers


async def sync_oauth_providers():
    """Sync OAuth2 providers to database"""
    async with AsyncSessionLocal() as db:
        try:
            logger.info("=" * 70)
            logger.info("Starting OAuth2 providers sync...")
            logger.info("=" * 70)

            # Load integration schemas
            logger.info("Loading integration schemas...")
            schemas = await load_integration_schemas()
            logger.info(f"Loaded {len(schemas)} integration schemas")

            # Defense against the integrations-repo migration class of bug:
            # if no schemas are loaded the modulex_integrations package is
            # almost certainly missing or import-broken. Wiping the table in
            # that state strands every OAuth2 provider until the next
            # successful sync, so bail out loudly instead.
            if not schemas:
                logger.error(
                    "Refusing to sync OAuth2 providers: integration schema "
                    "loader returned 0 entries. The modulex_integrations "
                    "package is likely missing or failed to import. Existing "
                    "modulex_oauth_providers rows have been preserved."
                )
                return

            # Extract OAuth2 providers with credentials
            logger.info("Extracting OAuth2 providers...")
            providers = extract_oauth2_providers(schemas)
            logger.info(f"Found {len(providers)} OAuth2 providers with configured credentials")

            # Clear existing providers
            logger.info("Clearing existing OAuth2 providers...")
            await db.execute(text("DELETE FROM modulex_oauth_providers"))

            # Insert new providers
            if providers:
                logger.info("Inserting OAuth2 providers...")

                for provider in providers:
                    # Encrypt credentials
                    encrypted_client_id = encrypt_oauth_provider_value(provider["client_id"])
                    encrypted_client_secret = encrypt_oauth_provider_value(provider["client_secret"])

                    # Insert provider
                    # Note: Using CAST() instead of :: to avoid SQLAlchemy bind parameter confusion
                    await db.execute(text("""
                        INSERT INTO modulex_oauth_providers (
                            provider_name,
                            display_name,
                            encrypted_client_id,
                            encrypted_client_secret,
                            auth_url,
                            token_url,
                            scopes,
                            token_auth_method,
                            is_active,
                            is_available,
                            encryption_key_version
                        ) VALUES (
                            :provider_name,
                            :display_name,
                            :encrypted_client_id,
                            :encrypted_client_secret,
                            :auth_url,
                            :token_url,
                            CAST(:scopes AS jsonb),
                            :token_auth_method,
                            TRUE,
                            TRUE,
                            1
                        )
                    """), {
                        "provider_name": provider["provider_name"],
                        "display_name": provider["display_name"],
                        "encrypted_client_id": encrypted_client_id,
                        "encrypted_client_secret": encrypted_client_secret,
                        "auth_url": provider["auth_url"],
                        "token_url": provider["token_url"],
                        "scopes": json.dumps(provider["scopes"]),
                        "token_auth_method": provider["token_auth_method"],
                    })

                    logger.info(f"  ✓ Inserted: {provider['provider_name']}")

            # Commit changes
            await db.commit()

            logger.info("=" * 70)
            logger.info(f"✅ OAuth2 providers sync completed successfully")
            logger.info(f"   Total providers synced: {len(providers)}")
            logger.info("=" * 70)

        except Exception as e:
            await db.rollback()
            logger.error(f"❌ OAuth2 providers sync failed: {e}")
            raise


async def run_migration():
    """Run migration function called by startup sequence"""
    await sync_oauth_providers()


async def main():
    """Main function to run migration"""
    await sync_oauth_providers()


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
