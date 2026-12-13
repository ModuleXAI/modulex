"""
Background event worker for async Redis operations.

Solves the sync/async conflict:
- _on_event callback is sync (called by agent)
- Redis operations are async
- Solution: Queue events in sync callback, process async in background
"""
import asyncio
import json
import logging
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)


class EventWorker:
    """Background worker for processing events asynchronously"""

    def __init__(self, redis_client):
        self.redis = redis_client
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=10000)
        self.worker_task: Optional[asyncio.Task] = None
        self._running = False

    async def start(self):
        """Start the background worker"""
        if self._running:
            logger.warning("[EventWorker] Already running")
            return

        self._running = True
        self.worker_task = asyncio.create_task(self._worker())
        logger.info("[EventWorker] Started")

    async def stop(self):
        """Stop the background worker gracefully"""
        if not self._running:
            return

        self._running = False

        if self.worker_task:
            self.worker_task.cancel()
            try:
                await self.worker_task
            except asyncio.CancelledError:
                pass

        # Process remaining items
        pending = self.queue.qsize()
        if pending > 0:
            logger.info("[EventWorker] Processing %d remaining events before shutdown", pending)
            # Give 5 seconds to process remaining
            try:
                await asyncio.wait_for(self.queue.join(), timeout=5.0)
            except asyncio.TimeoutError:
                logger.warning("[EventWorker] Timeout processing remaining events")

        logger.info("[EventWorker] Stopped")

    def enqueue(self, run_id: str, event: Dict[str, Any]) -> bool:
        """
        Enqueue an event for async processing.
        This is SYNC and safe to call from any callback.

        Returns:
            bool: True if enqueued successfully, False if queue full
        """
        try:
            event_json = json.dumps(event, separators=(",", ":"))
            self.queue.put_nowait((run_id, event_json))
            return True
        except asyncio.QueueFull:
            logger.error("[EventWorker] Queue full (10000 events), dropping event for run %s", run_id)
            return False
        except Exception as e:
            logger.error("[EventWorker] Failed to enqueue event: %s", e)
            return False

    async def _worker(self):
        """Background worker loop (async)"""
        logger.info("[EventWorker] Worker loop started")

        while self._running:
            try:
                # Get event from queue (with timeout to check _running flag)
                try:
                    run_id, event_json = await asyncio.wait_for(
                        self.queue.get(),
                        timeout=1.0
                    )
                except asyncio.TimeoutError:
                    continue

                # Process event
                await self._process_event(run_id, event_json)

                # Mark as done
                self.queue.task_done()

            except asyncio.CancelledError:
                logger.info("[EventWorker] Worker cancelled")
                break
            except Exception as e:
                logger.error("[EventWorker] Worker error: %s", e, exc_info=True)
                # Continue processing other events

        logger.info("[EventWorker] Worker loop stopped")

    async def _process_event(self, run_id: str, event_json: str):
        """Process a single event (write to Redis)"""
        if not self.redis.is_enabled:
            # Redis not available, skip (in-memory already saved)
            return

        try:
            # Parse event
            event_data = json.loads(event_json)

            # Write to Redis Stream
            await self.redis.add_event(run_id, event_data, max_len=1000)

            # Publish to Pub/Sub (for other instances)
            await self.redis.publish_event(run_id, event_json)

        except Exception as e:
            logger.error(
                "[EventWorker] Failed to write event to Redis for run %s: %s",
                run_id, e
            )
            # Don't raise - continue processing other events


# Global instance (will be initialized in main.py)
event_worker: Optional[EventWorker] = None


def init_event_worker(redis_client):
    """Initialize the global event worker"""
    global event_worker
    event_worker = EventWorker(redis_client)
    return event_worker


def get_event_worker() -> Optional[EventWorker]:
    """Get the global event worker instance"""
    return event_worker
