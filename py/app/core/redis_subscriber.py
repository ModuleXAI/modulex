"""
Redis Pub/Sub subscriber for cross-instance event broadcasting.

This enables SSE events to work across multiple app instances:
- Instance A receives event → publishes to Redis
- Instance B subscribes to Redis → receives event → forwards to local SSE connections
"""
import asyncio
import logging
from typing import Optional, Set

logger = logging.getLogger(__name__)


class RedisSubscriber:
    """Subscribes to Redis Pub/Sub and forwards events to local SSE subscribers"""

    def __init__(self, redis_client):
        self.redis = redis_client
        self._subscribed_runs: Set[str] = set()
        self._subscriber_task: Optional[asyncio.Task] = None
        self._running = False
        self._pubsub = None

    async def start(self):
        """Start the Redis Pub/Sub subscriber"""
        if not self.redis.is_enabled:
            logger.info("[RedisSubscriber] Redis not available, skipping pub/sub")
            return

        if self._running:
            logger.warning("[RedisSubscriber] Already running")
            return

        try:
            # Create pub/sub connection
            self._pubsub = self.redis._redis.pubsub()
            self._running = True

            # Start background subscriber task
            self._subscriber_task = asyncio.create_task(self._subscriber_loop())
            logger.info("[RedisSubscriber] Started")
        except Exception as e:
            logger.error("[RedisSubscriber] Failed to start: %s", e)
            self._running = False

    async def stop(self):
        """Stop the Redis Pub/Sub subscriber"""
        if not self._running:
            return

        self._running = False

        # Cancel subscriber task
        if self._subscriber_task:
            self._subscriber_task.cancel()
            try:
                await self._subscriber_task
            except asyncio.CancelledError:
                pass

        # Close pub/sub connection
        if self._pubsub:
            try:
                await self._pubsub.close()
            except Exception as e:
                logger.error("[RedisSubscriber] Error closing pub/sub: %s", e)
            self._pubsub = None

        logger.info("[RedisSubscriber] Stopped")

    async def subscribe_to_run(self, run_id: str):
        """Subscribe to events for a specific run_id"""
        if not self.redis.is_enabled or not self._pubsub:
            return

        if run_id in self._subscribed_runs:
            return

        try:
            channel = f"run:channel:{run_id}"
            await self._pubsub.subscribe(channel)
            self._subscribed_runs.add(run_id)
            logger.info("[RedisSubscriber] Subscribed to run: %s", run_id)
        except Exception as e:
            logger.error("[RedisSubscriber] Failed to subscribe to %s: %s", run_id, e)

    async def unsubscribe_from_run(self, run_id: str):
        """Unsubscribe from events for a specific run_id"""
        if not self.redis.is_enabled or not self._pubsub:
            return

        if run_id not in self._subscribed_runs:
            return

        try:
            channel = f"run:channel:{run_id}"
            await self._pubsub.unsubscribe(channel)
            self._subscribed_runs.discard(run_id)
            logger.info("[RedisSubscriber] Unsubscribed from run: %s", run_id)
        except Exception as e:
            logger.error("[RedisSubscriber] Failed to unsubscribe from %s: %s", run_id, e)

    async def _subscriber_loop(self):
        """Background loop that listens for Redis Pub/Sub messages"""
        logger.info("[RedisSubscriber] Subscriber loop started")

        while self._running:
            try:
                # Only try to get messages if we have active subscriptions
                if not self._subscribed_runs:
                    await asyncio.sleep(1)  # Wait for subscriptions
                    continue

                # Wait for message with timeout
                message = await asyncio.wait_for(
                    self._pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0),
                    timeout=2.0
                )

                if message and message['type'] == 'message':
                    await self._handle_message(message)

            except asyncio.TimeoutError:
                continue
            except asyncio.CancelledError:
                logger.info("[RedisSubscriber] Subscriber loop cancelled")
                break
            except Exception as e:
                logger.error("[RedisSubscriber] Error in subscriber loop: %s", e, exc_info=True)
                await asyncio.sleep(1)  # Prevent tight loop on errors

        logger.info("[RedisSubscriber] Subscriber loop stopped")

    async def _handle_message(self, message):
        """Handle incoming Redis Pub/Sub message"""
        try:
            # Extract run_id from channel name
            channel = message['channel']
            if isinstance(channel, bytes):
                channel = channel.decode('utf-8')

            # Channel format: "run:channel:{run_id}"
            if not channel.startswith("run:channel:"):
                return

            run_id = channel.replace("run:channel:", "")
            event_json = message['data']

            if isinstance(event_json, bytes):
                event_json = event_json.decode('utf-8')

            # Forward to local SSE subscribers
            await self._forward_to_local_subscribers(run_id, event_json)

        except Exception as e:
            logger.error("[RedisSubscriber] Failed to handle message: %s", e)

    async def _forward_to_local_subscribers(self, run_id: str, event_json: str):
        """Forward event to local SSE subscribers for this run_id"""
        try:
            # Import here to avoid circular dependency
            from app.api.orchestrator import _SUBSCRIBERS

            subs = _SUBSCRIBERS.get(run_id)
            if not subs:
                return

            # Forward to all local SSE queues
            for q in list(subs):
                try:
                    q.put_nowait(event_json)
                except Exception as e:
                    logger.warning(
                        "[RedisSubscriber] Failed to forward to local queue: %s", e
                    )

            logger.debug(
                "[RedisSubscriber] Forwarded event to %d local subscribers for run %s",
                len(subs), run_id
            )

        except Exception as e:
            logger.error(
                "[RedisSubscriber] Failed to forward event for run %s: %s",
                run_id, e
            )


# Global singleton
redis_subscriber: Optional[RedisSubscriber] = None


def init_redis_subscriber(redis_client):
    """Initialize the global Redis subscriber"""
    global redis_subscriber
    redis_subscriber = RedisSubscriber(redis_client)
    return redis_subscriber


def get_redis_subscriber() -> Optional[RedisSubscriber]:
    """Get the global Redis subscriber instance"""
    return redis_subscriber
