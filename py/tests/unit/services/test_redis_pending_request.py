"""Exercise pending requests on a private, disposable Unix socket."""
import asyncio
import secrets
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import uuid

import pytest

from app.services.redis_event_service import COMPOSER_PENDING_TTL_SECONDS, RedisEventService


@pytest.fixture(scope="module")
def local_cache():
    binary = shutil.which("valkey-server") or shutil.which("redis-server")
    if not binary:
        pytest.fail("Install valkey-server to run the cache tests")
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="mx-test-") as work:
        path = Path(work) / "cache.sock"
        with subprocess.Popen(
            [binary, "--port", "0", "--unixsocket", str(path), "--unixsocketperm", "700",
             "--save", "", "--appendonly", "no"],
            cwd=work, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        ) as proc:
            try:
                deadline = time.monotonic() + 10
                while not path.exists():
                    if time.monotonic() > deadline or proc.poll() is not None:
                        pytest.fail("Local test cache did not start")
                    time.sleep(0.02)
                yield f"unix://{path}"
            finally:
                proc.terminate()
                proc.wait(timeout=10)


@pytest.fixture
async def redis_service(local_cache):
    svc = RedisEventService(local_cache)
    await svc.connect()
    try:
        yield svc
    finally:
        await svc.disconnect()


@pytest.mark.asyncio
async def test_set_and_get_pending(redis_service):
    chat_id = str(uuid.uuid4())
    request_id = "req-abc"
    user_id = str(uuid.uuid4())

    await redis_service.set_composer_pending_request(
        chat_id=chat_id,
        request_id=request_id,
        triggered_by_user_id=user_id,
        kind="single_choice",
    )

    pending = await redis_service.get_composer_pending_request(chat_id)
    assert pending is not None
    assert pending["request_id"] == request_id
    assert pending["triggered_by_user_id"] == user_id
    assert pending["kind"] == "single_choice"
    assert "created_at" in pending

    # Cleanup
    await redis_service.clear_composer_pending_request(chat_id, expected_request_id=request_id)


@pytest.mark.asyncio
async def test_atomic_clear_matching_id_returns_true(redis_service):
    chat_id = str(uuid.uuid4())
    await redis_service.set_composer_pending_request(
        chat_id=chat_id,
        request_id="req-1",
        triggered_by_user_id=str(uuid.uuid4()),
        kind="yes_no",
    )
    ok = await redis_service.clear_composer_pending_request(
        chat_id, expected_request_id="req-1"
    )
    assert ok is True
    # Now empty
    assert await redis_service.get_composer_pending_request(chat_id) is None


@pytest.mark.asyncio
async def test_atomic_clear_mismatch_returns_false(redis_service):
    chat_id = str(uuid.uuid4())
    await redis_service.set_composer_pending_request(
        chat_id=chat_id,
        request_id="req-real",
        triggered_by_user_id=str(uuid.uuid4()),
        kind="yes_no",
    )
    ok = await redis_service.clear_composer_pending_request(
        chat_id, expected_request_id="req-wrong"
    )
    assert ok is False
    # Original still there
    pending = await redis_service.get_composer_pending_request(chat_id)
    assert pending is not None
    assert pending["request_id"] == "req-real"

    # Cleanup
    await redis_service.clear_composer_pending_request(chat_id, expected_request_id="req-real")


@pytest.mark.asyncio
async def test_get_pending_returns_none_when_absent(redis_service):
    chat_id = str(uuid.uuid4())
    assert await redis_service.get_composer_pending_request(chat_id) is None


@pytest.mark.asyncio
async def test_ttl_is_set(redis_service):
    chat_id = str(uuid.uuid4())
    await redis_service.set_composer_pending_request(
        chat_id=chat_id,
        request_id="r",
        triggered_by_user_id=str(uuid.uuid4()),
        kind="yes_no",
    )
    ttl = await redis_service.get_composer_pending_ttl(chat_id)
    # Should be close to COMPOSER_PENDING_TTL_SECONDS, allow 5s drift
    assert COMPOSER_PENDING_TTL_SECONDS - 5 <= ttl <= COMPOSER_PENDING_TTL_SECONDS

    await redis_service.clear_composer_pending_request(chat_id, expected_request_id="r")


@pytest.mark.asyncio
async def test_oauth_state_is_private_bound_and_consumed_once(local_cache, caplog):
    from redis.asyncio import Redis
    from app.core.redis_client import RedisClient

    state, other, key = (secrets.token_urlsafe(32) for _ in range(3))
    flow = {"client_secret": key, "code_verifier": secrets.token_urlsafe(32)}
    store = RedisClient()
    async with Redis.from_url(local_cache, decode_responses=True) as db:
        store._enabled = True
        store._redis = db
        assert await store.set_oauth_state(state, flow)
        assert not await store.set_oauth_state(state, {})
        cache_key = store._oauth_key(state)
        assert state not in cache_key
        assert 0 < await db.ttl(cache_key) <= 300
        ciphertext = await db.get(cache_key)
        assert ciphertext and key not in ciphertext and flow["code_verifier"] not in ciphertext
        # Each cache entry is cryptographically bound to the matching consent.
        await db.set(store._oauth_key(other), ciphertext, ex=60)
        assert await store.get_oauth_state(other) is None
        assert await store.check_oauth_state_exists(state)
        results = await asyncio.gather(*(store.get_oauth_state(state) for _ in range(5)))
        assert results.count(flow) == 1 and results.count(None) == 4
        assert not await store.check_oauth_state_exists(state)
        assert not await store.set_oauth_state(other, flow, ttl_seconds=301)
        assert not any(value in caplog.text for value in (key, state, flow["code_verifier"]))
