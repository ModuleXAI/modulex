"""Make abandoned in-flight documents retryable again.

A document is set to ``processing`` when a worker picks up its ``ingest_document`` job. If that run
dies in a way that never records an outcome — the worker is killed mid-task, or the ingest raises on
a connection the failure handler then cannot write through — the row is left in ``processing``
forever. That state is a dead end for the user: ``retry_failed_document`` only accepts ``failed``, so
the retry endpoint refuses the document and the only way out is delete-and-re-upload.

This step finds those abandoned rows and marks them ``failed``, which puts them back on the normal
retry path. It deliberately does NOT re-queue them: an automatic requeue at every boot would
re-charge and re-run ingests nobody asked for, and a document that fails for a persistent reason
would loop. The user clicks retry.

ABANDONED is proven by two conditions that must BOTH hold, because either alone has a false
positive:

  1. no LIVE ``ingest_document`` job (``todo`` or ``doing``) carries this document id — a job that is
     queued or actually running means the ingest is alive, however long it has taken; and
  2. the row is older than STRANDED_AFTER — this covers the gap between committing the row and the
     job appearing in the queue, during which condition (1) is briefly and legitimately true.

Condition (1) is the real test and (2) is the guard on its one blind spot, so a genuinely in-flight
ingest is never failed out from under itself.

Conservative by construction: a worker that dies leaving its job stuck in ``doing`` keeps the
document in ``processing``. That is the intended trade — under-rescuing is recoverable by hand,
while wrongly failing a live ingest is not. In practice this is a narrow residue: procrastinate
handles SIGTERM by retrying the job, so an ordinary scale-in or deploy puts it back on ``todo``
rather than abandoning it. Only a hard kill (grace period exceeded, OOM) leaves a job in ``doing``.

Only ``processing`` is rescued, and ``pending`` must NOT be added to it. Enqueue failures already
mark the row ``failed`` where they happen, so the remaining pending-stranding needs a hard kill in
the sub-second window between the commit and the defer. More importantly the age guard cannot
protect that state: ``retry_failed_document`` resets ``processing_started_at`` to NULL, so for a
retried document the COALESCE below falls back to the original upload time — arbitrarily old. A
pending row would therefore be eligible the instant a user clicks retry, and any replica booting
during the commit-to-defer window would fail the document out from under the job about to run it.
``processing`` is safe precisely because entering it stamps ``processing_started_at``, which gives
the age test a real anchor.

Idempotent: once marked, the rows no longer match.

Can be run:
- Automatically: via the startup migration sequence (app/api/system.py)
- Manually: python py/migrations/schema/rescue_stranded_kb_documents.py
"""
import asyncio
import logging
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from app.core.database import AsyncSessionLocal
from sqlalchemy import text

logger = logging.getLogger(__name__)

# How long a document may sit in `processing` with no live job before it counts as abandoned.
# Only has to outlast the commit→enqueue gap (sub-second); the rest is margin.
#
# A timedelta, NOT a string: the CAST below declares this parameter's type to the driver, which then
# requires the matching Python type. A string here fails with "'str' object has no attribute 'days'".
STRANDED_AFTER = timedelta(minutes=15)

# The queue is the authority on whether an ingest is still alive. `status IN ('todo','doing')` uses
# inline literals, which Postgres resolves against the enum. The interval is a bind parameter and is
# CAST explicitly, because an UNTYPED parameter leaves Postgres unable to resolve the expression —
# the CAST and the timedelta above are two halves of one requirement.
RESCUE_SQL = """
UPDATE kb_documents d
SET status = 'failed',
    error_message = 'Ingestion stopped before completing. Retry to process this document again.'
WHERE d.status = 'processing'
  AND COALESCE(d.processing_started_at, d.created_at) < now() - CAST(:age AS interval)
  AND NOT EXISTS (
      SELECT 1
      FROM procrastinate_jobs j
      WHERE j.task_name = 'ingest_document'
        AND j.status IN ('todo', 'doing')
        AND j.args->>'document_id' = d.id::text
  )
RETURNING d.id, d.filename, d.knowledge_base_id
"""

# The rescue reads the queue, so it cannot run before procrastinate's own schema exists.
QUEUE_TABLE_SQL = "SELECT to_regclass('public.procrastinate_jobs') IS NOT NULL"


async def run_migration() -> None:
    """Mark abandoned ``processing`` documents as ``failed`` so the retry endpoint accepts them."""
    async with AsyncSessionLocal() as db:
        if not (await db.execute(text(QUEUE_TABLE_SQL))).scalar():
            # Loud: without the queue table the abandoned check has no authority to consult, and
            # silently skipping would look identical to "nothing was stranded".
            logger.error(
                "[INGEST][RESCUE] procrastinate_jobs is missing — cannot distinguish abandoned "
                "documents from live ones. Skipped."
            )
            return

        rows = (await db.execute(text(RESCUE_SQL), {"age": STRANDED_AFTER})).fetchall()
        await db.commit()

    if not rows:
        logger.info("Stranded-document check: none found")
        return

    print(f"🩺 Stranded ingest rescue: {len(rows)} document(s) marked failed (retryable)")
    for row in rows:
        logger.warning(
            "[INGEST][RESCUE] Document %r (%s) in knowledge base %s was abandoned in 'processing' "
            "— marked failed so it can be retried.",
            row.filename, row.id, row.knowledge_base_id,
        )


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    await run_migration()


if __name__ == "__main__":
    asyncio.run(main())
