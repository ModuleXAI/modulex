"""
Redis Event Service for Workflow Execution Streaming

Handles publishing and subscribing to workflow execution events via Redis Pub/Sub.
"""
import json
import logging
from typing import Dict, Any, AsyncGenerator, Optional, Union
from datetime import datetime, timezone
import redis.asyncio as redis
from pydantic import ValidationError

from ..models.workflow_events import (
    WorkflowEvent,
    parse_workflow_event,
    BaseWorkflowEvent
)

logger = logging.getLogger(__name__)


# ──────────────────────────── Composer HITL pending state ────────────────────────────
# Master plan: MODULEX_COMPOSER_INTERRUPT_PLAN.md v2.1 §6.4, §10.1.
# Phase 5c verdict: unchanged (briefing §11.5.17) — no native thread-locking
# in langgraph 1.2.x; Redis CAS sentinel + 3-layer guard stays.
COMPOSER_PENDING_TTL_SECONDS = 7 * 24 * 3600  # 7 days


# ──────────────────────────── SSE streaming tuning ────────────────────────────
# Event types that end a subscription (no live producer afterwards). NOTE:
# "interrupted" is a HISTORY-ONLY marker (see append_history_event) so a
# reconnect to a paused run closes cleanly; it is NOT published live.
TERMINAL_EVENT_TYPES = {"done", "error", "cancelled", "interrupted"}

# The pub/sub connection inherits a short socket_timeout (see
# app/core/redis_client.py), so a blocking read during an inter-event gap
# (model thinking, large tool-result processing) raises TimeoutError. The
# live loop in subscribe_to_events treats that as keep-waiting and emits a
# heartbeat every poll window so the SSE/proxy connection never idle-closes.
HEARTBEAT_TIMEOUT_SECONDS = 15


def _composer_pending_key(chat_id: str) -> str:
    return f"composer:chat:{chat_id}:pending"


class RedisEventService:
    """
    Service for publishing and subscribing to workflow execution events.

    Uses Redis for real-time event streaming, allowing multiple clients
    to subscribe to the same workflow execution.
    """

    def __init__(self, redis_url: str = "redis://localhost:6379"):
        """
        Initialize Redis Event Service.

        Args:
            redis_url: Redis connection URL
        """
        self.redis_url = redis_url
        self._redis: Optional[redis.Redis] = None

    async def connect(self):
        """Establish Redis connection"""
        if not self._redis:
            self._redis = await redis.from_url(
                self.redis_url,
                encoding="utf-8",
                decode_responses=True,
                max_connections=50,  # per-replica pool bound (see redis_client.py)
            )
            from urllib.parse import urlsplit
            logger.info("Connected to Redis: %s", urlsplit(self.redis_url).hostname or "localhost")

    async def disconnect(self):
        """Close Redis connection"""
        if self._redis:
            await self._redis.aclose()
            self._redis = None
            logger.info("Disconnected from Redis")

    def _get_channel_name(self, run_id: str) -> str:
        """Get Redis channel name for a workflow run"""
        return f"workflow:run:{run_id}:events"

    def _get_status_key(self, run_id: str) -> str:
        """Get Redis key for workflow run status"""
        return f"workflow:run:{run_id}:status"

    def _get_cancel_key(self, run_id: str) -> str:
        """Get Redis key for workflow cancellation flag"""
        return f"workflow:run:{run_id}:cancel"

    async def publish_event(
        self,
        run_id: str,
        event: Union[Dict[str, Any], BaseWorkflowEvent],
    ) -> None:
        """
        Publish an event to a workflow run's channel.

        Args:
            run_id: Unique workflow run ID
            event: Event data to publish (dict or Pydantic model)
        """
        if not self._redis:
            await self.connect()

        # Convert Pydantic model to dict if needed
        if isinstance(event, BaseWorkflowEvent):
            event_dict = event.model_dump(exclude_none=True)
        else:
            event_dict = event

        channel = self._get_channel_name(run_id)
        event_json = json.dumps(event_dict)

        # Publish to channel
        await self._redis.publish(channel, event_json)

        # Also append to list for history (with TTL)
        history_key = f"workflow:run:{run_id}:history"
        await self._redis.rpush(history_key, event_json)
        await self._redis.expire(history_key, 3600)  # 1 hour TTL

        logger.debug(f"Published event to {channel}: {event_dict.get('type')}")

    async def append_history_event(
        self,
        run_id: str,
        event: Dict[str, Any],
    ) -> None:
        """Append an event to a run's history list WITHOUT publishing it live.

        Used for the `interrupted` terminal marker: a paused run's live
        subscribers already received `user_input_request`, so we must NOT
        publish a live terminal (it would close the active client's stream
        before the FE can render the question). But a LATER reconnect replays
        history — appending the marker here lets `subscribe_to_events` stop the
        replay cleanly instead of falling through to a dead pub/sub channel.
        """
        if not self._redis:
            await self.connect()

        history_key = f"workflow:run:{run_id}:history"
        await self._redis.rpush(history_key, json.dumps(event))
        await self._redis.expire(history_key, 3600)  # 1 hour TTL (matches publish_event)

    async def set_status(
        self,
        run_id: str,
        status: str,
        thread_id: Optional[str] = None,
        organization_id: Optional[str] = None,
        error: Optional[str] = None,
        **extra_data
    ) -> None:
        """
        Set workflow run status in Redis.

        Args:
            run_id: Unique workflow run ID
            status: Status (running, completed, failed, interrupted)
            thread_id: Thread ID for the workflow
            organization_id: Organization ID that owns this workflow run
            error: Error message if failed
            **extra_data: Additional status data
        """
        if not self._redis:
            await self.connect()

        status_key = self._get_status_key(run_id)
        status_data = {
            "run_id": run_id,
            "status": status,
            "thread_id": thread_id,
            "organization_id": organization_id,
            "error": error,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            **extra_data
        }

        await self._redis.setex(
            status_key,
            3600,  # 1 hour TTL
            json.dumps(status_data)
        )

        logger.info(f"Set status for run {run_id}: {status}")

    async def get_status(self, run_id: str) -> Optional[Dict[str, Any]]:
        """
        Get workflow run status from Redis.

        Args:
            run_id: Unique workflow run ID

        Returns:
            Status data or None if not found
        """
        if not self._redis:
            await self.connect()

        status_key = self._get_status_key(run_id)
        status_json = await self._redis.get(status_key)

        if status_json:
            return json.loads(status_json)
        return None

    async def set_cancel_flag(self, run_id: str, reason: str = "User requested cancellation") -> None:
        """
        Set cancellation flag for a workflow run.

        Args:
            run_id: Unique workflow run ID
            reason: Reason for cancellation
        """
        if not self._redis:
            await self.connect()

        cancel_key = self._get_cancel_key(run_id)
        cancel_data = {
            "run_id": run_id,
            "reason": reason,
            "cancelled_at": datetime.now(timezone.utc).isoformat()
        }

        # Set with 1 hour TTL
        await self._redis.setex(
            cancel_key,
            3600,
            json.dumps(cancel_data)
        )

        logger.info(f"Set cancel flag for run {run_id}: {reason}")

    async def is_cancelled(self, run_id: str) -> bool:
        """
        Check if workflow run has been cancelled.

        Args:
            run_id: Unique workflow run ID

        Returns:
            True if cancelled, False otherwise
        """
        if not self._redis:
            await self.connect()

        cancel_key = self._get_cancel_key(run_id)
        return await self._redis.exists(cancel_key) > 0

    async def get_cancel_info(self, run_id: str) -> Optional[Dict[str, Any]]:
        """
        Get cancellation info for a workflow run.

        Args:
            run_id: Unique workflow run ID

        Returns:
            Cancellation data or None if not cancelled
        """
        if not self._redis:
            await self.connect()

        cancel_key = self._get_cancel_key(run_id)
        cancel_json = await self._redis.get(cancel_key)

        if cancel_json:
            return json.loads(cancel_json)
        return None

    async def subscribe_to_events(
        self,
        run_id: str,
        parse_events: bool = False
    ) -> AsyncGenerator[Union[Dict[str, Any], WorkflowEvent], None]:
        """
        Subscribe to workflow run events.

        Args:
            run_id: Unique workflow run ID
            parse_events: If True, parse events into Pydantic models

        Yields:
            Event dictionaries (or Pydantic models if parse_events=True)
        """
        if not self._redis:
            await self.connect()

        channel = self._get_channel_name(run_id)

        def _event_type(ev: Any) -> Optional[str]:
            return ev.type if isinstance(ev, BaseWorkflowEvent) else ev.get("type")

        # 1) Replay buffered history first. If the run already reached a
        #    terminal state (done/error/cancelled, or the interrupted marker),
        #    yield up to and including that event then STOP. A finished or
        #    paused run has NO live producer, so we must not fall through to
        #    the pub/sub loop below (it would block until socket_timeout and,
        #    pre-fix, hang the SSE forever — the never-ending composer stream).
        history_key = f"workflow:run:{run_id}:history"
        history = await self._redis.lrange(history_key, 0, -1)

        for event_json in history:
            try:
                event = json.loads(event_json)
            except json.JSONDecodeError:
                logger.error(f"Failed to decode historical event: {event_json}")
                continue
            if parse_events:
                try:
                    event = parse_workflow_event(event)
                except (ValidationError, ValueError) as e:
                    logger.warning(f"Failed to parse historical event: {e}")
                    # Yield raw dict if parsing fails
            yield event
            if _event_type(event) in TERMINAL_EVENT_TYPES:
                logger.info(
                    f"Replayed terminal event for run {run_id}; closing "
                    f"stream (no live producer)"
                )
                return

        # 2) Subscribe to live events. The underlying Redis connection has a
        #    short socket_timeout, so a blocking read during an inter-event
        #    gap raises TimeoutError. That is NORMAL (the agent is thinking /
        #    processing a large tool result) — we must keep waiting, not close
        #    the stream. Closing it mid-run is exactly what made the FE render
        #    a spurious "Run failed". On each gap we emit a heartbeat so the
        #    client/proxy connection stays alive.
        from redis.exceptions import (
            TimeoutError as RedisTimeoutError,
            ConnectionError as RedisConnectionError,
        )

        pubsub = self._redis.pubsub()
        await pubsub.subscribe(channel)
        logger.info(f"Subscribed to channel: {channel}")

        try:
            while True:
                try:
                    message = await pubsub.get_message(
                        ignore_subscribe_messages=True,
                        timeout=HEARTBEAT_TIMEOUT_SECONDS,
                    )
                except RedisTimeoutError:
                    # Socket read gap — agent is between events. Keep alive.
                    if not parse_events:
                        yield {"type": "heartbeat"}
                    continue
                except RedisConnectionError as e:
                    # Genuine connection loss — end the stream; the client's
                    # reconnect path will re-subscribe and replay history.
                    logger.warning(
                        f"pubsub connection lost for run {run_id}: {e}"
                    )
                    break

                if message is None:
                    # No event within the poll window — keepalive heartbeat.
                    if not parse_events:
                        yield {"type": "heartbeat"}
                    continue
                if message.get("type") != "message":
                    continue

                try:
                    event = json.loads(message["data"])
                except json.JSONDecodeError:
                    logger.error(f"Failed to decode event: {message['data']}")
                    continue

                if parse_events:
                    try:
                        event = parse_workflow_event(event)
                    except (ValidationError, ValueError) as e:
                        logger.warning(f"Failed to parse event: {e}")
                        # Yield raw dict if parsing fails

                yield event

                if _event_type(event) in TERMINAL_EVENT_TYPES:
                    logger.info(f"Received terminal event for run {run_id}")
                    break
        finally:
            await pubsub.unsubscribe(channel)
            await pubsub.close()
            logger.info(f"Unsubscribed from channel: {channel}")

    # ──────────────────────────── Composer HITL helpers (Phase 0) ────────────────────────────
    async def set_composer_pending_request(
        self,
        chat_id: str,
        request_id: str,
        triggered_by_user_id: str,
        kind: str,
    ) -> None:
        """Mark a composer chat as having a pending HITL interrupt.

        TTL: COMPOSER_PENDING_TTL_SECONDS (7 days). Overwrites any prior
        pending state for the chat (a chat can only have one pending
        interrupt at a time).
        """
        if not self._redis:
            await self.connect()

        payload = json.dumps({
            "request_id": request_id,
            "triggered_by_user_id": triggered_by_user_id,
            "kind": kind,
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
        await self._redis.set(
            _composer_pending_key(chat_id),
            payload,
            ex=COMPOSER_PENDING_TTL_SECONDS,
        )

    async def get_composer_pending_request(
        self, chat_id: str
    ) -> Optional[Dict[str, Any]]:
        """Return the pending request JSON or None if no pending interrupt."""
        if not self._redis:
            await self.connect()

        raw = await self._redis.get(_composer_pending_key(chat_id))
        if raw is None:
            return None
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        return json.loads(raw)

    async def clear_composer_pending_request(
        self,
        chat_id: str,
        expected_request_id: str,
    ) -> bool:
        """Atomically delete the pending request iff it matches expected_request_id.

        Uses Redis optimistic locking (WATCH/MULTI/EXEC) for the
        compare-and-delete. Returns True if deletion happened (caller
        won the race). Returns False if no pending request, request_id
        mismatch, or a concurrent modification aborted the transaction.

        This is the source of truth for resume race protection
        (master plan §6.4, briefing §11.5.17).
        """
        if not self._redis:
            await self.connect()

        from redis.exceptions import WatchError

        key = _composer_pending_key(chat_id)
        async with self._redis.pipeline() as pipe:
            try:
                await pipe.watch(key)
                current = await pipe.get(key)
                if current is None:
                    await pipe.unwatch()
                    return False
                if isinstance(current, bytes):
                    current = current.decode("utf-8")
                data = json.loads(current)
                if data.get("request_id") != expected_request_id:
                    await pipe.unwatch()
                    return False
                pipe.multi()
                pipe.delete(key)
                result = await pipe.execute()
                # result is [int_count_of_keys_deleted]
                return bool(result and result[0] == 1)
            except WatchError:
                # Another writer touched the key during our WATCH; treat as loss
                return False

    async def get_composer_pending_ttl(self, chat_id: str) -> int:
        """Return remaining TTL in seconds for the pending key. -2 if absent."""
        if not self._redis:
            await self.connect()
        return await self._redis.ttl(_composer_pending_key(chat_id))


# Singleton instance
_redis_service: Optional[RedisEventService] = None


async def get_redis_service() -> RedisEventService:
    """
    Get or create Redis Event Service singleton.

    Returns:
        RedisEventService instance
    """
    global _redis_service

    if _redis_service is None:
        # Import settings to get Redis URL
        from ..core.config import settings
        redis_url = settings.REDIS_URL
        _redis_service = RedisEventService(redis_url)
        await _redis_service.connect()

    return _redis_service
