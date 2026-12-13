"""Repair knowledge bases configured for a non-storable embedding dimension.

``kb_chunks.embedding`` is a fixed-width pgvector column (see EMBEDDING_COLUMN_DIMENSION). Any KB
whose ``embedding_config.dimension`` differs cannot ingest at all: the chunk INSERT fails with
``expected 1536 dimensions, not N``.

Such KBs were produced by auto-discovery, which returned the FIRST ``is_embedding`` model in the
integration catalog together with its NATIVE width — and the catalog lists text-embedding-3-large
(3072) before text-embedding-3-small (1536). That selection is fixed at the source; this migration
repairs the rows already written.

SAFETY: only KBs with ZERO chunks are rewritten. Rewriting the dimension of a KB that already has
vectors would leave a mixed vector space (old rows at the old width, new rows at the new one),
silently corrupting similarity search — so those are reported and left alone for a human decision.
Documents in a repaired KB stay in their existing state and can be re-ingested via the retry
endpoint.

Idempotent: re-running matches nothing once the configs agree with the column.

Can be run:
- Automatically: via the startup migration sequence (app/api/system.py)
- Manually: python py/migrations/schema/fix_kb_embedding_dimension.py
"""
import asyncio
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.core.database import AsyncSessionLocal
from app.models.knowledge_base import EMBEDDING_COLUMN_DIMENSION
from sqlalchemy import text

logger = logging.getLogger(__name__)

# KBs whose configured dimension does not match the column, split by whether they already have
# vectors (unsafe to rewrite) or not (safe).
SELECT_MISMATCHED_SQL = """
SELECT kb.id,
       kb.name,
       kb.embedding_config->>'dimension' AS configured_dimension,
       (SELECT count(*) FROM kb_chunks c WHERE c.knowledge_base_id = kb.id) AS chunk_count
FROM knowledge_bases kb
WHERE COALESCE(kb.embedding_config->>'dimension', :dim) <> :dim
"""

# Only rewrite the dimension; the model id is left as-is because text-embedding-3-* models honour
# the `dimensions` request parameter and will return the column width.
#
# The CAST is load-bearing: to_jsonb() is polymorphic (anyelement), and the driver sends a bind
# parameter untyped, so Postgres cannot resolve the overload and fails with
# "could not determine polymorphic type because input has type unknown". Typing the parameter
# explicitly is what makes it resolvable.
REPAIR_SQL = """
UPDATE knowledge_bases
SET embedding_config = jsonb_set(
        embedding_config, '{dimension}', to_jsonb(CAST(:dim_int AS integer)), true
    )
WHERE id = :kb_id
"""


async def run_migration() -> None:
    """Repair chunk-free KBs whose configured embedding dimension cannot be stored."""
    dim = str(EMBEDDING_COLUMN_DIMENSION)

    async with AsyncSessionLocal() as db:
        rows = (await db.execute(text(SELECT_MISMATCHED_SQL), {"dim": dim})).fetchall()
        if not rows:
            logger.info("Embedding-dimension check: no mismatched knowledge bases")
            return

        repaired, skipped = 0, []
        for row in rows:
            if (row.chunk_count or 0) > 0:
                # Has vectors at the old width — rewriting would create a mixed vector space.
                skipped.append((row.name, row.configured_dimension, row.chunk_count))
                continue
            await db.execute(
                text(REPAIR_SQL),
                {"kb_id": row.id, "dim_int": EMBEDDING_COLUMN_DIMENSION},
            )
            repaired += 1
            logger.info(
                "Repaired knowledge base %s (%s): dimension %s -> %s",
                row.name, row.id, row.configured_dimension, EMBEDDING_COLUMN_DIMENSION,
            )
        await db.commit()

    print(
        f"🧬 Embedding-dimension repair: {repaired} knowledge base(s) set to "
        f"{EMBEDDING_COLUMN_DIMENSION}"
    )
    for name, configured, chunks in skipped:
        # Loud, because these silently cannot ingest AND cannot be auto-fixed.
        logger.error(
            "[EMBEDDING][MANUAL] Knowledge base %r is configured for dimension %s but already has "
            "%s chunks — NOT rewritten (would mix vector widths). Re-embed it or recreate it.",
            name, configured, chunks,
        )


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    await run_migration()


if __name__ == "__main__":
    asyncio.run(main())
