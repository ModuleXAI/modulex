"""Tests for RedisEventService.subscribe_to_events SSE streaming behavior.

Covers the composer SSE-lifecycle fixes:
  - replay terminates on a terminal event already in history (so a reconnect
    to a finished/paused run closes cleanly instead of hanging on a dead
    pub/sub channel — S1 pile-up / S2 never-stops),
  - the history-only `interrupted` marker terminates replay the same way,
  - a Redis read-gap TimeoutError yields a heartbeat and KEEPS the stream
    alive (the spurious "Run failed" root cause was the read timeout closing
    the stream — S4),
  - a live terminal event ends the subscription and the channel is cleaned up.
"""
import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from redis.exceptions import TimeoutError as RedisTimeoutError

from app.services.redis_event_service import RedisEventService


def _live_msg(payload: dict) -> dict:
    """Shape of a redis pub/sub message (decode_responses=True → str data)."""
    return {"type": "message", "data": json.dumps(payload)}


def _make_service(history, get_message_side_effect):
    svc = RedisEventService(redis_url="redis://unused")
    redis_mock = MagicMock()
    redis_mock.lrange = AsyncMock(return_value=history)
    pubsub = MagicMock()
    pubsub.subscribe = AsyncMock()
    pubsub.unsubscribe = AsyncMock()
    pubsub.close = AsyncMock()
    pubsub.get_message = AsyncMock(side_effect=get_message_side_effect)
    redis_mock.pubsub = MagicMock(return_value=pubsub)
    svc._redis = redis_mock  # bypass connect()
    return svc, pubsub


@pytest.mark.asyncio
async def test_replay_terminates_on_terminal_done():
    history = [
        json.dumps({"type": "tool_call", "data": {"tool": "x"}}),
        json.dumps({"type": "done", "data": {}}),
    ]
    svc, pubsub = _make_service(history, get_message_side_effect=[])

    out = [e async for e in svc.subscribe_to_events("run-1")]

    assert [e["type"] for e in out] == ["tool_call", "done"]
    # Must NOT subscribe to a dead channel after replaying a terminal event.
    pubsub.subscribe.assert_not_called()


@pytest.mark.asyncio
async def test_replay_terminates_on_interrupted_marker():
    history = [
        json.dumps({"type": "user_input_request", "data": {"request_id": "r"}}),
        json.dumps({"type": "interrupted", "data": {"request_id": "r"}}),
    ]
    svc, pubsub = _make_service(history, get_message_side_effect=[])

    out = [e async for e in svc.subscribe_to_events("run-2")]

    assert [e["type"] for e in out] == ["user_input_request", "interrupted"]
    pubsub.subscribe.assert_not_called()


@pytest.mark.asyncio
async def test_heartbeat_on_read_timeout_then_done():
    # No history; first live read times out (agent thinking), then 'done'.
    svc, pubsub = _make_service(
        history=[],
        get_message_side_effect=[
            RedisTimeoutError("timeout reading from redis"),
            _live_msg({"type": "done", "data": {}}),
        ],
    )

    out = [e async for e in svc.subscribe_to_events("run-3")]

    # The read timeout must NOT close the stream — it yields a heartbeat and
    # keeps waiting, then delivers the real 'done'.
    assert out[0] == {"type": "heartbeat"}
    assert out[-1]["type"] == "done"
    pubsub.subscribe.assert_awaited_once()
    pubsub.unsubscribe.assert_awaited_once()
    pubsub.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_heartbeat_on_empty_poll_then_terminal():
    # get_message returning None (poll window elapsed, no message) also yields
    # a heartbeat and keeps the stream alive.
    svc, pubsub = _make_service(
        history=[],
        get_message_side_effect=[None, _live_msg({"type": "cancelled", "reason": "x"})],
    )

    out = [e async for e in svc.subscribe_to_events("run-4")]

    assert out[0] == {"type": "heartbeat"}
    assert out[-1]["type"] == "cancelled"


@pytest.mark.asyncio
async def test_no_history_live_terminal_only():
    svc, pubsub = _make_service(
        history=[],
        get_message_side_effect=[_live_msg({"type": "done", "data": {}})],
    )

    out = [e async for e in svc.subscribe_to_events("run-5")]

    assert [e["type"] for e in out] == ["done"]
    pubsub.unsubscribe.assert_awaited_once()
