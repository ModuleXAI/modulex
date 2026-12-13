"""
Background Workers

Procrastinate-based PostgreSQL queue for background job processing.

Usage:
    # Start worker
    procrastinate worker --app=app.workers.procrastinate_app

    # Or with Python
    python -m app.workers.run_worker
"""
from .procrastinate_app import app as procrastinate_app
from .tasks import ingest_document_task, reprocess_document_task

__all__ = [
    "procrastinate_app",
    "ingest_document_task",
    "reprocess_document_task",
]
