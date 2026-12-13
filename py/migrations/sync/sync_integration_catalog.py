"""
Sync Integration Catalog

This migration syncs integration metadata from JSON schemas to the database.
Runs on every deployment to ensure database catalog is always up-to-date.

Strategy: TRUNCATE & RELOAD
- Clears all existing catalog entries
- Reloads from JSON integration schemas
- Ensures database matches code
"""
import logging as _logging
startup_log = _logging.getLogger(__name__)

import sys
from pathlib import Path

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.services.integration_catalog_service import get_catalog_service
from app.core.redis_client import redis_client


async def sync_integration_catalog():
    """
    Sync integration catalog from JSON schemas to database.

    This is a recurring migration that runs on every deployment.
    """
    startup_log.debug("Local schema initialization step")

    catalog_service = get_catalog_service()
    sync_result = await catalog_service.sync_catalog()

    if sync_result['success']:
        startup_log.debug("Local schema initialization step")
        startup_log.debug("Local schema initialization step")
        startup_log.debug("Local schema initialization step")

        # Invalidate related caches after successful sync
        await redis_client.delete_llm_catalog_cache()
        await redis_client.invalidate_integration_browse_cache()
        startup_log.debug("Local schema initialization step")
    else:
        startup_log.warning("Local schema initialization step")
        raise Exception(f"Integration catalog sync failed: {sync_result.get('error')}")


if __name__ == "__main__":
    import asyncio
    asyncio.run(sync_integration_catalog())
