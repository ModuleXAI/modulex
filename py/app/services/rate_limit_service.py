"""
Two-Level Rate Limiting Service

Implements sliding window rate limiting with:
- Per API key limits: Each key has its own rate limit
- Per user aggregate limits: Total requests across all user's API keys
- Security alert detection: Tracks suspicious authentication failures

Uses Redis sorted sets for efficient sliding window implementation.
Falls back gracefully if Redis is unavailable.
"""
import logging
import time
from typing import Tuple, Optional, Dict, Any
from dataclasses import dataclass

from ..core.config import settings

logger = logging.getLogger(__name__)


@dataclass
class RateLimitResult:
    """
    Rate limit check result.

    Contains all information needed for rate limit headers and decisions.
    """
    allowed: bool  # Whether request is allowed
    limit: int  # Maximum requests per window
    remaining: int  # Requests remaining in window
    reset_at: int  # Unix timestamp when window resets
    retry_after: Optional[int] = None  # Seconds until allowed (if denied)


class RateLimitService:
    """
    Redis-based two-level rate limiting.

    Sliding Window Algorithm:
        Uses Redis sorted sets with timestamps as scores.
        - Each request adds an entry with current timestamp
        - Old entries (outside window) are removed
        - Count of entries = requests in current window

    Advantages over fixed windows:
        - No burst at window boundaries
        - Smoother rate limiting
        - More accurate enforcement
    """

    # Window size in seconds (1 minute)
    WINDOW_SIZE = 60

    # Security thresholds
    SUSPICIOUS_FAILURE_THRESHOLD = 10  # Failed attempts before alert
    SUSPICIOUS_WINDOW = 300  # 5 minute window for tracking failures

    def __init__(self, redis_client):
        """
        Initialize rate limiter.

        Args:
            redis_client: RedisClient instance from core.redis_client
        """
        self.redis = redis_client
        self._default_key_limit = settings.API_KEY_DEFAULT_RATE_LIMIT
        self._default_user_limit = settings.API_KEY_USER_RATE_LIMIT

    async def check_and_consume(
        self,
        key_id: str,
        user_id: str,
        key_limit: Optional[int] = None
    ) -> Tuple[RateLimitResult, RateLimitResult]:
        """
        Check rate limits and consume one token if allowed.

        Checks BOTH per-key and per-user limits. Request is only
        allowed if BOTH limits have remaining capacity.

        Args:
            key_id: API key UUID string
            user_id: User UUID string
            key_limit: Optional custom limit for this key (uses default if None)

        Returns:
            Tuple of (key_result, user_result) - both must be allowed
        """
        if not self.redis.is_enabled:
            # Redis not available - fail open to prevent service disruption
            logger.warning("[rate_limit] Redis unavailable, allowing request")
            return (
                RateLimitResult(allowed=True, limit=0, remaining=0, reset_at=0),
                RateLimitResult(allowed=True, limit=0, remaining=0, reset_at=0)
            )

        now = int(time.time())
        window_start = now - self.WINDOW_SIZE

        key_limit = key_limit or self._default_key_limit
        user_limit = self._default_user_limit

        # Redis keys for rate limiting
        key_rate_key = f"ratelimit:apikey:{key_id}"
        user_rate_key = f"ratelimit:user:{user_id}"

        try:
            # Use pipeline for atomic operations
            pipe = self.redis._redis.pipeline(transaction=True)

            # Remove old entries outside window
            pipe.zremrangebyscore(key_rate_key, 0, window_start)
            pipe.zremrangebyscore(user_rate_key, 0, window_start)

            # Count current entries in window
            pipe.zcard(key_rate_key)
            pipe.zcard(user_rate_key)

            results = await pipe.execute()

            key_count = results[2]
            user_count = results[3]

            # Check if limits allow this request
            key_allowed = key_count < key_limit
            user_allowed = user_count < user_limit

            # Only consume if BOTH limits allow
            if key_allowed and user_allowed:
                # Add new entry with unique member (timestamp + random)
                # Using unique member prevents issues with multiple requests at same ms
                member = f"{now}:{key_id[:8]}"

                add_pipe = self.redis._redis.pipeline(transaction=True)
                add_pipe.zadd(key_rate_key, {member: now})
                add_pipe.zadd(user_rate_key, {member: now})
                # Set TTL slightly longer than window to auto-cleanup
                add_pipe.expire(key_rate_key, self.WINDOW_SIZE + 10)
                add_pipe.expire(user_rate_key, self.WINDOW_SIZE + 10)
                await add_pipe.execute()

                key_count += 1
                user_count += 1

            reset_at = now + self.WINDOW_SIZE

            key_result = RateLimitResult(
                allowed=key_allowed and user_allowed,
                limit=key_limit,
                remaining=max(0, key_limit - key_count),
                reset_at=reset_at,
                retry_after=self.WINDOW_SIZE if not key_allowed else None
            )

            user_result = RateLimitResult(
                allowed=key_allowed and user_allowed,
                limit=user_limit,
                remaining=max(0, user_limit - user_count),
                reset_at=reset_at,
                retry_after=self.WINDOW_SIZE if not user_allowed else None
            )

            if not (key_allowed and user_allowed):
                reason = "key limit" if not key_allowed else "user limit"
                logger.warning(
                    f"[rate_limit] Request denied ({reason}): "
                    f"key={key_id[:8]}..., user={user_id[:8]}..., "
                    f"key_count={key_count}/{key_limit}, user_count={user_count}/{user_limit}"
                )

            return key_result, user_result

        except Exception as e:
            logger.error(f"[rate_limit] Check failed: {e}")
            # Fail-open on errors to prevent service disruption
            return (
                RateLimitResult(allowed=True, limit=key_limit, remaining=key_limit, reset_at=0),
                RateLimitResult(allowed=True, limit=user_limit, remaining=user_limit, reset_at=0)
            )

    def build_checks(
        self,
        rate_class: str,
        org_id: str,
        user_id: str,
        api_key_id: Optional[str] = None,
        entitlements: Optional[Dict[str, Any]] = None,
        api_key_limit: Optional[int] = None,
    ) -> list:
        """Phase 6 Task 3 — build the stacked (redis_key, limit) tuples for a rate class.

        PRIMARY org-class: ratelimit:{class}:org:{org} @ entitlements.rate_limit[class]
        (int | None=unlimited | 0=block). SECONDARY per-user(1000) always. SECONDARY per-key
        only for API-key traffic. The flat `rate_limit` shape ({sync_exec:int|null, api:int|null,
        async_exec:int|null}) matches the resolver bundle + catalog JSON."""
        rl = (entitlements or {}).get("rate_limit") or {}
        org_limit = rl.get(rate_class) if rate_class in rl else None
        checks = [(f"ratelimit:{rate_class}:org:{org_id}", org_limit)]
        checks.append((f"ratelimit:user:{user_id}", self._default_user_limit))
        if api_key_id:
            checks.append((f"ratelimit:apikey:{api_key_id}", api_key_limit or self._default_key_limit))
        return checks

    async def check_and_consume_class(
        self,
        rate_class: str,
        checks: list,
    ) -> Tuple[bool, RateLimitResult]:
        """Phase 6 Task 2 — multi-tuple ALL-MUST-PASS sliding-window check (item 56/57/58).

        Each (redis_key, limit): limit is None → SKIP (unlimited, never written); limit == 0 →
        DENY immediately (block); positive int → sliding window. Admits iff EVERY tuple passes,
        then ZADDs a unique member into every counted key (overshoot-by-N tolerated — no Lua).
        Fail-OPEN: Redis disabled or any error → allow (item 57). Returns (allowed, most-constraining
        RateLimitResult) for the 429 envelope."""
        if not self.redis.is_enabled:
            return (True, RateLimitResult(allowed=True, limit=0, remaining=0, reset_at=0))

        now = int(time.time())
        window_start = now - self.WINDOW_SIZE
        active = []  # (key, limit) positive-int windows
        for key, limit in checks:
            if limit is None:
                continue  # unlimited → skip entirely (never counted/written)
            if int(limit) == 0:
                # explicit block (0 != unlimited) — deny before touching Redis
                return (False, RateLimitResult(
                    allowed=False, limit=0, remaining=0,
                    reset_at=now + self.WINDOW_SIZE, retry_after=self.WINDOW_SIZE))
            active.append((key, int(limit)))

        if not active:
            return (True, RateLimitResult(allowed=True, limit=0, remaining=0,
                                          reset_at=now + self.WINDOW_SIZE))
        try:
            pipe = self.redis._redis.pipeline(transaction=True)
            for key, _ in active:
                pipe.zremrangebyscore(key, 0, window_start)
            for key, _ in active:
                pipe.zcard(key)
            results = await pipe.execute()
            counts = results[len(active):]

            overall = True
            worst = None  # most-constraining RateLimitResult
            for (key, limit), count in zip(active, counts):
                ok = count < limit
                if not ok:
                    overall = False
                remaining = max(0, limit - count)
                res = RateLimitResult(
                    allowed=ok, limit=limit, remaining=remaining,
                    reset_at=now + self.WINDOW_SIZE,
                    retry_after=self.WINDOW_SIZE if not ok else None)
                if worst is None or remaining < worst.remaining:
                    worst = res

            if overall:
                import uuid as _uuid
                member = f"{now}:{_uuid.uuid4().hex}"  # unique → no same-second collision undercount
                add = self.redis._redis.pipeline(transaction=True)
                for key, _ in active:
                    add.zadd(key, {member: now})
                    add.expire(key, self.WINDOW_SIZE + 10)
                await add.execute()
                if worst is not None:
                    worst.remaining = max(0, worst.remaining - 1)

            # reflect the overall verdict on the returned result
            if worst is not None:
                worst.allowed = overall
                worst.retry_after = self.WINDOW_SIZE if not overall else None
            return (overall, worst or RateLimitResult(allowed=overall, limit=0, remaining=0, reset_at=now + self.WINDOW_SIZE))
        except Exception as e:
            logger.error(f"[rate_limit] check_and_consume_class failed: {e}")
            return (True, RateLimitResult(allowed=True, limit=0, remaining=0, reset_at=0))

    async def record_auth_failure(
        self,
        identifier: str,
        ip_address: str
    ) -> bool:
        """
        Record authentication failure for security monitoring.

        Tracks failed authentication attempts by identifier + IP.
        Logs warning when threshold is exceeded (potential attack).

        Args:
            identifier: Key hint or other identifier
            ip_address: Client IP address

        Returns:
            True if recorded, False on error
        """
        if not self.redis.is_enabled:
            return False

        try:
            import uuid as _uuid
            now = int(time.time())
            # Bucket by the REAL client IP, NOT the attacker-supplied `identifier` (key hint). Keying
            # on the hint let the 2026-07-16 brute force evade this entirely: 3,608 attempts spread
            # across 2,488 distinct hints = ~1.45 per counter vs a threshold of 10 → mathematically
            # incapable of firing (incident §11). `identifier` is retained for the log line only.
            key = f"auth_failures:ip:{ip_address}"

            pipe = self.redis._redis.pipeline(transaction=True)
            # Unique member per attempt: a second-resolution member (str(now)) collapses same-second
            # failures into ONE zset entry, undercounting ~19x at 66 req/s. Mirrors the fix already
            # live in check_and_consume_class.
            pipe.zadd(key, {f"{now}:{_uuid.uuid4().hex}": now})
            # Remove old entries
            pipe.zremrangebyscore(key, 0, now - self.SUSPICIOUS_WINDOW)
            # Count failures in window
            pipe.zcard(key)
            # Set TTL to auto-cleanup
            pipe.expire(key, self.SUSPICIOUS_WINDOW + 60)
            results = await pipe.execute()

            failure_count = results[2]

            if failure_count >= self.SUSPICIOUS_FAILURE_THRESHOLD:
                logger.warning(
                    f"[SECURITY] Suspicious auth failures detected: "
                    f"identifier={identifier}, ip={ip_address}, "
                    f"count={failure_count} in {self.SUSPICIOUS_WINDOW}s window"
                )
                # Blocking/CAPTCHA is deliberately deferred to an infra-level control (alerting +
                # WAF), NOT an in-app IP block: request.client.host here is the ingress proxy, so an
                # app-level block would take out every customer. See incident §11 remediation.

            return True

        except Exception as e:
            logger.error(f"[rate_limit] Failed to record auth failure: {e}")
            return False

    async def get_key_usage_stats(self, key_id: str) -> Dict[str, Any]:
        """
        Get current usage statistics for an API key.

        Useful for displaying in dashboard or API response.

        Args:
            key_id: API key UUID string

        Returns:
            Dict with usage stats
        """
        if not self.redis.is_enabled:
            return {"error": "Stats unavailable - Redis not connected"}

        try:
            now = int(time.time())
            key = f"ratelimit:apikey:{key_id}"

            # Get current count in window
            pipe = self.redis._redis.pipeline()
            pipe.zremrangebyscore(key, 0, now - self.WINDOW_SIZE)
            pipe.zcard(key)
            results = await pipe.execute()

            count = results[1]

            return {
                "current_window_requests": count,
                "limit_per_minute": self._default_key_limit,
                "remaining": max(0, self._default_key_limit - count),
                "window_start": now - self.WINDOW_SIZE,
                "window_end": now,
                "reset_at": now + self.WINDOW_SIZE
            }

        except Exception as e:
            logger.error(f"[rate_limit] Failed to get key stats: {e}")
            return {"error": str(e)}

    async def get_user_usage_stats(self, user_id: str) -> Dict[str, Any]:
        """
        Get current aggregate usage statistics for a user.

        Shows total usage across all user's API keys.

        Args:
            user_id: User UUID string

        Returns:
            Dict with usage stats
        """
        if not self.redis.is_enabled:
            return {"error": "Stats unavailable - Redis not connected"}

        try:
            now = int(time.time())
            key = f"ratelimit:user:{user_id}"

            pipe = self.redis._redis.pipeline()
            pipe.zremrangebyscore(key, 0, now - self.WINDOW_SIZE)
            pipe.zcard(key)
            results = await pipe.execute()

            count = results[1]

            return {
                "current_window_requests": count,
                "limit_per_minute": self._default_user_limit,
                "remaining": max(0, self._default_user_limit - count),
                "window_start": now - self.WINDOW_SIZE,
                "window_end": now,
                "reset_at": now + self.WINDOW_SIZE
            }

        except Exception as e:
            logger.error(f"[rate_limit] Failed to get user stats: {e}")
            return {"error": str(e)}

    async def clear_key_limits(self, key_id: str) -> bool:
        """
        Clear rate limit counters for an API key.

        Useful for testing or when revoking a key.

        Args:
            key_id: API key UUID string

        Returns:
            True if cleared, False on error
        """
        if not self.redis.is_enabled:
            return False

        try:
            key = f"ratelimit:apikey:{key_id}"
            await self.redis._redis.delete(key)
            logger.debug(f"[rate_limit] Cleared limits for key: {key_id[:8]}...")
            return True
        except Exception as e:
            logger.error(f"[rate_limit] Failed to clear key limits: {e}")
            return False
