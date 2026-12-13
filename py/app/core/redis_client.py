"""
Redis connection manager with fallback support
"""
import hashlib
import json
import logging
from datetime import datetime
from typing import Optional, Any, Dict, List

try:
    import redis.asyncio as aioredis
    REDIS_AVAILABLE = True
except ImportError:
    REDIS_AVAILABLE = False

from app.core.config import settings

logger = logging.getLogger(__name__)



class RedisClient:
    """Redis client with automatic fallback to in-memory"""

    def __init__(self):
        self._redis: Optional[Any] = None
        self._enabled = False

    async def connect(self) -> bool:
        """Connect to Redis, fallback mode if fails"""
        if not REDIS_AVAILABLE:
            logger.warning("[Redis] redis package not available")
            return False

        try:
            self._redis = await aioredis.from_url(
                settings.REDIS_URL,
                encoding="utf-8",
                decode_responses=True,
                socket_connect_timeout=3,
                socket_timeout=3,
                # Bound simultaneous connections in the local service.
                max_connections=50,
            )
            await self._redis.ping()
            self._enabled = True
            logger.info('Local cache connected')
            return True
        except Exception:
            logger.warning("Local cache unavailable")
            self._redis = None
            self._enabled = False
            return False

    async def disconnect(self):
        """Close Redis connection"""
        if self._redis:
            try:
                await self._redis.aclose()
            except Exception:
                pass
            self._redis = None
            self._enabled = False

    @property
    def is_enabled(self) -> bool:
        """Is Redis available?"""
        return self._enabled and self._redis is not None

    async def ping(self) -> bool:
        return self.is_enabled and bool(await self._redis.ping())

    async def add_event(self, run_id: str, event_data: Dict[str, Any], max_len: int = 1000) -> bool:
        """Add event to Redis Stream"""
        if not self.is_enabled:
            return False
        try:
            stream_key = f"run:events:{run_id}"
            await self._redis.xadd(
                stream_key,
                {"data": json.dumps(event_data, default=str)},
                maxlen=max_len,
                approximate=True
            )
            await self._redis.expire(stream_key, 600)
            return True
        except Exception as e:
            logger.error("[Redis] add_event failed: %s", e)
            return False

    async def publish_event(self, run_id: str, event_json: str) -> bool:
        """Publish event to pub/sub channel"""
        if not self.is_enabled:
            return False
        try:
            channel = f"run:channel:{run_id}"
            await self._redis.publish(channel, event_json)
            return True
        except Exception as e:
            logger.error("[Redis] publish_event failed: %s", e)
            return False

    @staticmethod
    def _oauth_key(state: str) -> str:
        return "oauth:state:" + hashlib.sha256(state.encode("utf-8")).hexdigest()

    async def set_oauth_state(self, state: str, flow_data: Dict[str, Any], ttl_seconds: int = 300) -> bool:
        """Store only authenticated ciphertext. Keep the state itself out of cache keys."""
        if not self.is_enabled or not 0 < ttl_seconds <= 300:
            return False
        try:
            from app.core.encryption import oauth_state_cipher
            value = oauth_state_cipher(state).encrypt(json.dumps(flow_data, default=str).encode())
            return bool(await self._redis.set(self._oauth_key(state), value, ex=ttl_seconds, nx=True))
        except Exception:
            logger.error("Authorization state storage unavailable")
            return False

    async def get_oauth_state(self, state: str) -> Optional[Dict[str, Any]]:
        """Consume consent once, even if two copies of a callback arrive together."""
        if not self.is_enabled or not state or len(state) > 512:
            return None
        try:
            from app.core.encryption import oauth_state_cipher
            payload = await self._redis.getdel(self._oauth_key(state))
            if not payload:
                return None
            data = json.loads(oauth_state_cipher(state).decrypt(payload, ttl=300))
            return data if isinstance(data, dict) else None
        except Exception:
            logger.error("Authorization state unavailable")
            return None

    async def check_oauth_state_exists(self, state: str) -> bool:
        if not self.is_enabled or not state or len(state) > 512:
            return False
        try:
            return bool(await self._redis.exists(self._oauth_key(state)))
        except Exception:
            return False

    # Chat Cache Methods
    async def get_public_chat_cache(self, organization_id: str) -> Optional[list]:
        """
        Get public chats cache for organization.

        Args:
            organization_id: Organization UUID as string

        Returns:
            List of chat dictionaries or None if not cached
        """
        if not self.is_enabled:
            return None

        try:
            key = f"chat_cache:org:{organization_id}"
            value = await self._redis.get(key)

            if not value:
                return None

            chats = json.loads(value)
            logger.debug(f"[Redis] Public chat cache HIT for org: {organization_id[:8]}...")
            return chats

        except Exception as e:
            logger.error(f"[Redis] Failed to get public chat cache: {e}")
            return None

    async def set_public_chat_cache(
        self,
        organization_id: str,
        chats: list,
        ttl_seconds: int = 300
    ) -> bool:
        """
        Set public chats cache for organization.

        Args:
            organization_id: Organization UUID as string
            chats: List of chat dictionaries
            ttl_seconds: Time to live in seconds (default 300 = 5 minutes)

        Returns:
            True if successful, False otherwise
        """
        if not self.is_enabled:
            return False

        try:
            key = f"chat_cache:org:{organization_id}"
            value = json.dumps(chats, default=str)
            await self._redis.setex(key, ttl_seconds, value)
            logger.debug(f"[Redis] Cached {len(chats)} public chats for org: {organization_id[:8]}... (TTL: {ttl_seconds}s)")
            return True
        except Exception as e:
            logger.error(f"[Redis] Failed to set public chat cache: {e}")
            return False

    async def get_private_chat_cache(
        self,
        organization_id: str,
        user_id: str
    ) -> Optional[list]:
        """
        Get private chats cache for user in organization.

        Args:
            organization_id: Organization UUID as string
            user_id: User UUID as string

        Returns:
            List of chat dictionaries or None if not cached
        """
        if not self.is_enabled:
            return None

        try:
            key = f"chat_cache:org:{organization_id}:user:{user_id}"
            value = await self._redis.get(key)

            if not value:
                return None

            chats = json.loads(value)
            logger.debug(f"[Redis] Private chat cache HIT for org: {organization_id[:8]}... user: {user_id[:8]}...")
            return chats

        except Exception as e:
            logger.error(f"[Redis] Failed to get private chat cache: {e}")
            return None

    async def set_private_chat_cache(
        self,
        organization_id: str,
        user_id: str,
        chats: list,
        ttl_seconds: int = 300
    ) -> bool:
        """
        Set private chats cache for user in organization.

        Args:
            organization_id: Organization UUID as string
            user_id: User UUID as string
            chats: List of chat dictionaries
            ttl_seconds: Time to live in seconds (default 300 = 5 minutes)

        Returns:
            True if successful, False otherwise
        """
        if not self.is_enabled:
            return False

        try:
            key = f"chat_cache:org:{organization_id}:user:{user_id}"
            value = json.dumps(chats, default=str)
            await self._redis.setex(key, ttl_seconds, value)
            logger.debug(f"[Redis] Cached {len(chats)} private chats for org: {organization_id[:8]}... user: {user_id[:8]}... (TTL: {ttl_seconds}s)")
            return True
        except Exception as e:
            logger.error(f"[Redis] Failed to set private chat cache: {e}")
            return False

    async def delete_public_chat_cache(
        self,
        organization_id: str,
        chat_id: str = None,
        event_type: str = None
    ) -> bool:
        """
        Delete public chats cache for organization.
        Also notifies all connected users in the organization via SSE.

        Args:
            organization_id: Organization UUID as string
            chat_id: Chat UUID as string (optional, for tracking which chat triggered the update)
            event_type: Event type (e.g., "message_add", "chat_update") for throttle config

        Returns:
            True if successful, False otherwise
        """
        if not self.is_enabled:
            # Even if Redis is disabled, still notify SSE clients
            from .chat_sse_manager import chat_sse_manager
            await chat_sse_manager.notify_organization(organization_id, chat_id, event_type)
            return False

        try:
            key = f"chat_cache:org:{organization_id}"
            deleted = await self._redis.delete(key)

            if deleted:
                logger.info(f"[Redis] Deleted public chat cache for org: {organization_id[:8]}...")
            else:
                logger.debug(f"[Redis] Public chat cache not found for org: {organization_id[:8]}... (already expired or never cached)")

            # Always notify SSE clients, regardless of cache state
            from .chat_sse_manager import chat_sse_manager
            await chat_sse_manager.notify_organization(organization_id, chat_id, event_type)

            return deleted > 0
        except Exception as e:
            logger.error(f"[Redis] Failed to delete public chat cache: {e}")

            # Still notify SSE clients even on error
            from .chat_sse_manager import chat_sse_manager
            await chat_sse_manager.notify_organization(organization_id, chat_id, event_type)

            return False

    async def delete_private_chat_cache(
        self,
        organization_id: str,
        user_id: str,
        chat_id: str = None,
        event_type: str = None
    ) -> bool:
        """
        Delete private chats cache for user in organization.
        Also notifies the specific user via SSE.

        Args:
            organization_id: Organization UUID as string
            user_id: User UUID as string (whose cache to invalidate)
            chat_id: Chat UUID as string (optional, for tracking which chat triggered the update)
            event_type: Event type (e.g., "message_add", "chat_update") for throttle config

        Returns:
            True if successful, False otherwise
        """
        if not self.is_enabled:
            # Even if Redis is disabled, still notify SSE client
            from .chat_sse_manager import chat_sse_manager
            await chat_sse_manager.notify_user(organization_id, user_id, chat_id, event_type)
            return False

        try:
            key = f"chat_cache:org:{organization_id}:user:{user_id}"
            deleted = await self._redis.delete(key)

            if deleted:
                logger.info(f"[Redis] Deleted private chat cache for org: {organization_id[:8]}... user: {user_id[:8]}...")
            else:
                logger.debug(f"[Redis] Private chat cache not found for org: {organization_id[:8]}... user: {user_id[:8]}... (already expired or never cached)")

            # Always notify SSE client, regardless of cache state
            from .chat_sse_manager import chat_sse_manager
            await chat_sse_manager.notify_user(organization_id, user_id, chat_id, event_type)

            return deleted > 0
        except Exception as e:
            logger.error(f"[Redis] Failed to delete private chat cache: {e}")

            # Still notify SSE client even on error
            from .chat_sse_manager import chat_sse_manager
            await chat_sse_manager.notify_user(organization_id, user_id, chat_id, event_type)

            return False

    # Distributed Lock Methods
    async def acquire_lock(
        self,
        lock_key: str,
        timeout_seconds: int = 10,
        retry_times: int = 3,
        retry_delay: float = 0.1
    ) -> bool:
        """
        Acquire a distributed lock using Redis SET NX EX.

        Args:
            lock_key: The lock key (e.g., "lock:chat_list:org:{org_id}")
            timeout_seconds: Lock timeout in seconds (auto-expire to prevent deadlock)
            retry_times: Number of retry attempts if lock is held by another process
            retry_delay: Delay between retries in seconds

        Returns:
            True if lock was acquired, False otherwise
        """
        if not self.is_enabled:
            logger.warning(f"[Redis Lock] Cannot acquire lock - Redis not available: {lock_key[:50]}...")
            return False

        try:
            import asyncio

            for attempt in range(retry_times):
                # Try to acquire lock using SET NX EX
                # NX = Only set if key does not exist
                # EX = Set expiration time in seconds
                acquired = await self._redis.set(
                    lock_key,
                    "locked",  # Value doesn't matter, we just need the key
                    nx=True,  # Only set if not exists
                    ex=timeout_seconds  # Auto-expire after timeout
                )

                if acquired:
                    logger.debug(f"[Redis Lock] Acquired lock: {lock_key[:50]}... (timeout: {timeout_seconds}s)")
                    return True

                # Lock is held by another process, retry after delay
                if attempt < retry_times - 1:
                    logger.debug(f"[Redis Lock] Lock held, retrying ({attempt + 1}/{retry_times}): {lock_key[:50]}...")
                    await asyncio.sleep(retry_delay)

            logger.warning(f"[Redis Lock] Failed to acquire lock after {retry_times} attempts: {lock_key[:50]}...")
            return False

        except Exception as e:
            logger.error(f"[Redis Lock] Failed to acquire lock: {e}")
            return False

    async def release_lock(self, lock_key: str) -> bool:
        """
        Release a distributed lock.

        Args:
            lock_key: The lock key to release

        Returns:
            True if lock was released, False otherwise
        """
        if not self.is_enabled:
            return False

        try:
            deleted = await self._redis.delete(lock_key)
            if deleted:
                logger.debug(f"[Redis Lock] Released lock: {lock_key[:50]}...")
            return deleted > 0
        except Exception as e:
            logger.error(f"[Redis Lock] Failed to release lock: {e}")
            return False

    # Workflow Builder Details Cache Methods (Global, 60 min TTL)
    async def get_workflow_builder_cache(
        self,
        node_type: Optional[str] = None,
        category: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Get workflow builder details from cache.

        Cache key includes filters to ensure correct data is returned.

        Args:
            node_type: Optional filter (function, transformer)
            category: Optional filter

        Returns:
            Cached response dict or None if not cached
        """
        if not self.is_enabled:
            return None

        try:
            # Build cache key based on filters
            cache_key = self._build_workflow_builder_cache_key(node_type, category)
            value = await self._redis.get(cache_key)

            if not value:
                return None

            data = json.loads(value)
            logger.debug(f"[Redis] Workflow builder cache HIT: {cache_key}")
            return data

        except Exception as e:
            logger.error(f"[Redis] Failed to get workflow builder cache: {e}")
            return None

    async def set_workflow_builder_cache(
        self,
        data: Dict[str, Any],
        node_type: Optional[str] = None,
        category: Optional[str] = None,
        ttl_seconds: int = 3600  # 60 minutes default
    ) -> bool:
        """
        Set workflow builder details cache.

        Args:
            data: Response data to cache
            node_type: Optional filter (function, transformer)
            category: Optional filter
            ttl_seconds: Time to live in seconds (default 3600 = 60 minutes)

        Returns:
            True if successful, False otherwise
        """
        if not self.is_enabled:
            return False

        try:
            cache_key = self._build_workflow_builder_cache_key(node_type, category)
            value = json.dumps(data, default=str)
            await self._redis.setex(cache_key, ttl_seconds, value)
            logger.debug(f"[Redis] Cached workflow builder details: {cache_key} (TTL: {ttl_seconds}s)")
            return True
        except Exception as e:
            logger.error(f"[Redis] Failed to set workflow builder cache: {e}")
            return False

    async def get_workflow_builder_cache_raw(
        self,
        node_type: Optional[str] = None,
        category: Optional[str] = None
    ) -> Optional[str]:
        """Like get_workflow_builder_cache but returns the RAW cached JSON string
        (no json.loads). Lets the caller return the bytes directly and skip a
        deserialize + re-serialize round-trip of the large builder payload. Reads the
        same key as get_workflow_builder_cache."""
        if not self.is_enabled:
            return None
        try:
            cache_key = self._build_workflow_builder_cache_key(node_type, category)
            return await self._redis.get(cache_key)
        except Exception as e:
            logger.error(f"[Redis] Failed to get workflow builder cache (raw): {e}")
            return None

    async def set_workflow_builder_cache_raw(
        self,
        raw: str,
        node_type: Optional[str] = None,
        category: Optional[str] = None,
        ttl_seconds: int = 3600
    ) -> bool:
        """Store a PRE-SERIALIZED JSON string for the workflow builder cache (caller
        controls separators so the bytes match the live response). Pairs with
        get_workflow_builder_cache_raw; writes the same key as set_workflow_builder_cache."""
        if not self.is_enabled:
            return False
        try:
            cache_key = self._build_workflow_builder_cache_key(node_type, category)
            await self._redis.setex(cache_key, ttl_seconds, raw)
            logger.debug(f"[Redis] Cached workflow builder details (raw): {cache_key} (TTL: {ttl_seconds}s)")
            return True
        except Exception as e:
            logger.error(f"[Redis] Failed to set workflow builder cache (raw): {e}")
            return False

    async def invalidate_workflow_builder_cache(self) -> int:
        """
        Invalidate all workflow builder cache entries.

        Called by sync_workflow_builder_details on deployment — but that call is a no-op
        today: the sync runs inside run_startup_sequence(), which app/main.py awaits BEFORE
        redis_client.connect(), so `is_enabled` is still False and this returns 0 without
        deleting anything. Do not rely on it for format migration; bump the version segments
        (see _BUILDER_CACHE_VERSION below).

        Returns:
            Number of keys deleted
        """
        if not self.is_enabled:
            return 0

        try:
            # Find all workflow builder cache keys
            pattern = "workflow_builder:*"
            keys = []
            async for key in self._redis.scan_iter(match=pattern):
                keys.append(key)

            if keys:
                deleted = await self._redis.delete(*keys)
                logger.info(f"[Redis] Invalidated {deleted} workflow builder cache entries")
                return deleted
            return 0
        except Exception as e:
            logger.error(f"[Redis] Failed to invalidate workflow builder cache: {e}")
            return 0

    # Bump when the workflow-builder cached FORMAT changes (raw-bytes storage,
    # separators, field shape). The new value yields a NEW key, so the next read is a
    # clean miss -> recompute -> store the new format, and old-format blobs from the
    # previous deploy are never read (they just expire on TTL). This versioned key is
    # the ONLY format-migration mechanism that actually lands: invalidate_workflow_builder_cache
    # IS called (sync_workflow_builder_details), but that call runs before Redis is connected
    # and returns 0 — see the caveat on that method. So: no effective deploy-time flush.
    # History: bumped to "raw1" with the raw-bytes cache (compact, ensure_ascii=False,
    # "cached":true baked in) so it never reads the prior dict-format blob.
    # Bump on ANY change to the builder-details payload shape or contents. This is the only
    # invalidation this cache has — there is no deploy-time flush — so a stale 60-minute blob from
    # the previous deploy is served until the version segment changes. raw2 = files node added.
    # raw3 = files `list` operation + field_specs.
    # raw4 = conditional node split into if_else / llm_router / loop.
    # TRAP: this is not the only version segment in the key. The caller folds its OWN version
    # ("v3", app/api/workflows.py get_workflow_builder_details) into the node_type argument, and
    # a payload change needs BOTH bumped — bumping only one still yields a fresh key, but leaves
    # the other frozen at a value that no longer means what it says.
    _BUILDER_CACHE_VERSION = "raw4"

    def _build_workflow_builder_cache_key(
        self,
        node_type: Optional[str] = None,
        category: Optional[str] = None
    ) -> str:
        """Build cache key for workflow builder details (versioned by cached format)."""
        parts = ["workflow_builder", self._BUILDER_CACHE_VERSION]
        if node_type:
            parts.append(f"type:{node_type}")
        if category:
            parts.append(f"cat:{category}")
        if len(parts) == 2:  # only the prefix + format version -> no filters
            parts.append("all")  # No filters = all data
        return ":".join(parts)

    # Integration Browse Cache Methods (Global, 10 min TTL)
    async def get_integration_browse_cache(
        self,
        category: Optional[str] = None,
        integration_type: Optional[str] = None,
        auth_type: Optional[str] = None,
        search: Optional[str] = None,
        include_details: bool = True,
        paginate: bool = True,
        page: int = 1,
        page_size: int = 50
    ) -> Optional[Dict[str, Any]]:
        """
        Get integration browse results from cache.

        Args:
            category: Category filter
            integration_type: Type filter (tool, llm_provider)
            auth_type: Auth type filter
            search: Search query
            include_details: Whether details are included
            paginate: Whether pagination is enabled
            page: Page number
            page_size: Page size

        Returns:
            Cached response dict or None if not cached
        """
        if not self.is_enabled:
            return None

        try:
            cache_key = self._build_integration_browse_cache_key(
                category, integration_type, auth_type, search,
                include_details, paginate, page, page_size
            )
            value = await self._redis.get(cache_key)

            if not value:
                return None

            data = json.loads(value)
            logger.debug(f"[Redis] Integration browse cache HIT: {cache_key}")
            return data

        except Exception as e:
            logger.error(f"[Redis] Failed to get integration browse cache: {e}")
            return None

    async def set_integration_browse_cache(
        self,
        data: Dict[str, Any],
        category: Optional[str] = None,
        integration_type: Optional[str] = None,
        auth_type: Optional[str] = None,
        search: Optional[str] = None,
        include_details: bool = True,
        paginate: bool = True,
        page: int = 1,
        page_size: int = 50,
        ttl_seconds: int = 600  # 10 minutes default
    ) -> bool:
        """
        Set integration browse cache.

        Args:
            data: Response data to cache
            category: Category filter
            integration_type: Type filter
            auth_type: Auth type filter
            search: Search query
            include_details: Whether details are included
            paginate: Whether pagination is enabled
            page: Page number
            page_size: Page size
            ttl_seconds: Time to live in seconds (default 600 = 10 minutes)

        Returns:
            True if successful, False otherwise
        """
        if not self.is_enabled:
            return False

        try:
            cache_key = self._build_integration_browse_cache_key(
                category, integration_type, auth_type, search,
                include_details, paginate, page, page_size
            )
            value = json.dumps(data, default=str)
            await self._redis.setex(cache_key, ttl_seconds, value)
            logger.debug(f"[Redis] Cached integration browse: {cache_key} (TTL: {ttl_seconds}s)")
            return True
        except Exception as e:
            logger.error(f"[Redis] Failed to set integration browse cache: {e}")
            return False

    async def invalidate_integration_browse_cache(self) -> int:
        """
        Invalidate all integration browse cache entries.

        Called when sync_integration_catalog runs on deployment.

        Returns:
            Number of keys deleted
        """
        if not self.is_enabled:
            return 0

        try:
            pattern = "integration_browse:*"
            keys = []
            async for key in self._redis.scan_iter(match=pattern):
                keys.append(key)

            if keys:
                deleted = await self._redis.delete(*keys)
                logger.info(f"[Redis] Invalidated {deleted} integration browse cache entries")
                return deleted
            return 0
        except Exception as e:
            logger.error(f"[Redis] Failed to invalidate integration browse cache: {e}")
            return 0

    def _build_integration_browse_cache_key(
        self,
        category: Optional[str] = None,
        integration_type: Optional[str] = None,
        auth_type: Optional[str] = None,
        search: Optional[str] = None,
        include_details: bool = True,
        paginate: bool = True,
        page: int = 1,
        page_size: int = 50
    ) -> str:
        """Build cache key for integration browse."""
        parts = ["integration_browse"]

        if category:
            parts.append(f"cat:{category}")
        if integration_type:
            parts.append(f"type:{integration_type}")
        if auth_type:
            parts.append(f"auth:{auth_type}")
        if search:
            # Normalize search for consistent cache keys
            parts.append(f"q:{search.lower().strip()}")

        parts.append(f"details:{include_details}")

        if paginate:
            parts.append(f"p:{page}:{page_size}")
        else:
            parts.append("all")

        return ":".join(parts)

    # ==================== Organization Membership Cache ====================
    # Caches user's role in an organization to avoid repeated DB lookups
    # TTL: 5 minutes (300 seconds) - with active invalidation on membership changes

    async def get_org_membership_cache(
        self,
        user_id: str,
        organization_id: str
    ) -> Optional[str]:
        """
        Get cached organization membership role.

        Args:
            user_id: User ID
            organization_id: Organization ID

        Returns:
            Role string (member, admin, owner) if cached, None otherwise
        """
        if not self.is_enabled:
            return None

        try:
            cache_key = f"org_membership:{user_id}:{organization_id}"
            role = await self._redis.get(cache_key)

            if role:
                logger.debug(f"[Redis] Org membership cache HIT: user={user_id[:8]}... org={organization_id[:8]}...")
                return role

            return None

        except Exception as e:
            logger.error(f"[Redis] Failed to get org membership cache: {e}")
            return None

    async def set_org_membership_cache(
        self,
        user_id: str,
        organization_id: str,
        role: str,
        ttl_seconds: int = 1800  # 30 minutes (active invalidation on membership changes)
    ) -> bool:
        """
        Cache organization membership role.

        Args:
            user_id: User ID
            organization_id: Organization ID
            role: User's role in the organization (member, admin, owner)
            ttl_seconds: Time to live in seconds (default 30 min, actively invalidated)

        Returns:
            True if successful, False otherwise
        """
        if not self.is_enabled:
            return False

        try:
            cache_key = f"org_membership:{user_id}:{organization_id}"
            await self._redis.setex(cache_key, ttl_seconds, role)
            logger.debug(
                f"[Redis] Cached org membership: user={user_id[:8]}... "
                f"org={organization_id[:8]}... role={role} (TTL: {ttl_seconds}s)"
            )
            return True

        except Exception as e:
            logger.error(f"[Redis] Failed to set org membership cache: {e}")
            return False

    async def delete_org_membership_cache(
        self,
        user_id: str,
        organization_id: str
    ) -> bool:
        """
        Delete cached organization membership (invalidation).

        Called when:
        - User is removed from organization
        - User's role is changed
        - User is added to organization (to ensure fresh state)

        Args:
            user_id: User ID
            organization_id: Organization ID

        Returns:
            True if deleted or didn't exist, False on error
        """
        if not self.is_enabled:
            return True  # No cache to delete

        try:
            cache_key = f"org_membership:{user_id}:{organization_id}"
            deleted = await self._redis.delete(cache_key)
            if deleted:
                logger.info(
                    f"[Redis] Invalidated org membership cache: "
                    f"user={user_id[:8]}... org={organization_id[:8]}..."
                )
            return True

        except Exception as e:
            logger.error(f"[Redis] Failed to delete org membership cache: {e}")
            return False

    # ==================== User Organizations Cache ====================
    # Caches the list of organizations a user belongs to
    # TTL: 5 minutes (300 seconds) - with active invalidation on membership changes

    async def get_user_organizations_cache(
        self,
        user_id: str
    ) -> Optional[List[Dict[str, Any]]]:
        """
        Get cached user organizations list.

        Args:
            user_id: User ID

        Returns:
            List of organization dicts if cached, None otherwise
        """
        if not self.is_enabled:
            return None

        try:
            cache_key = f"user_organizations:{user_id}"
            value = await self._redis.get(cache_key)

            if value:
                logger.debug(f"[Redis] User organizations cache HIT: user={user_id[:8]}...")
                return json.loads(value)

            return None

        except Exception as e:
            logger.error(f"[Redis] Failed to get user organizations cache: {e}")
            return None

    async def set_user_organizations_cache(
        self,
        user_id: str,
        organizations: List[Dict[str, Any]],
        ttl_seconds: int = 1800  # 30 minutes (active invalidation on membership changes)
    ) -> bool:
        """
        Cache user organizations list.

        Args:
            user_id: User ID
            organizations: List of organization dicts
            ttl_seconds: Time to live in seconds (default 30 min, actively invalidated)

        Returns:
            True if successful, False otherwise
        """
        if not self.is_enabled:
            return False

        try:
            cache_key = f"user_organizations:{user_id}"
            value = json.dumps(organizations, default=str)
            await self._redis.setex(cache_key, ttl_seconds, value)
            logger.debug(
                f"[Redis] Cached user organizations: user={user_id[:8]}... "
                f"count={len(organizations)} (TTL: {ttl_seconds}s)"
            )
            return True

        except Exception as e:
            logger.error(f"[Redis] Failed to set user organizations cache: {e}")
            return False

    async def delete_user_organizations_cache(
        self,
        user_id: str
    ) -> bool:
        """
        Delete cached user organizations (invalidation).

        Called when:
        - User is added to an organization
        - User is removed from an organization
        - User's role changes in an organization

        Args:
            user_id: User ID

        Returns:
            True if deleted or didn't exist, False on error
        """
        if not self.is_enabled:
            return True  # No cache to delete

        try:
            cache_key = f"user_organizations:{user_id}"
            deleted = await self._redis.delete(cache_key)
            if deleted:
                logger.info(f"[Redis] Invalidated user organizations cache: user={user_id[:8]}...")
            return True

        except Exception as e:
            logger.error(f"[Redis] Failed to delete user organizations cache: {e}")
            return False


    # ============================================================================
    # LLM Catalog Cache (global, rarely changes)
    # ============================================================================

    async def get_llm_catalog_cache(self) -> Optional[List[Dict[str, Any]]]:
        """
        Get cached LLM providers from integration_catalog.

        Returns:
            List of provider dicts if cached, None if not cached or error
        """
        if not self.is_enabled:
            return None

        try:
            cache_key = "llm_catalog"
            data = await self._redis.get(cache_key)
            if data:
                logger.debug("[Redis] LLM catalog cache HIT")
                return json.loads(data)
            logger.debug("[Redis] LLM catalog cache MISS")
            return None

        except Exception as e:
            logger.error(f"[Redis] Failed to get LLM catalog cache: {e}")
            return None

    async def set_llm_catalog_cache(
        self,
        providers: List[Dict[str, Any]],
        ttl_seconds: int = 3600  # 1 hour (rarely changes)
    ) -> bool:
        """
        Cache LLM providers from integration_catalog.

        Args:
            providers: List of provider dicts with their models
            ttl_seconds: Cache TTL (default 1 hour - data rarely changes)

        Returns:
            True if cached successfully, False on error
        """
        if not self.is_enabled:
            return False

        try:
            cache_key = "llm_catalog"
            await self._redis.set(
                cache_key,
                json.dumps(providers),
                ex=ttl_seconds
            )
            logger.info(f"[Redis] Cached LLM catalog: {len(providers)} providers, TTL={ttl_seconds}s")
            return True

        except Exception as e:
            logger.error(f"[Redis] Failed to cache LLM catalog: {e}")
            return False

    async def delete_llm_catalog_cache(self) -> bool:
        """
        Invalidate LLM catalog cache.

        Returns:
            True if deleted or didn't exist, False on error
        """
        if not self.is_enabled:
            return True

        try:
            cache_key = "llm_catalog"
            deleted = await self._redis.delete(cache_key)
            if deleted:
                logger.info("[Redis] Invalidated LLM catalog cache")
            return True

        except Exception as e:
            logger.error(f"[Redis] Failed to delete LLM catalog cache: {e}")
            return False

    # ============================================================================
    # Organization Credentials Cache (per organization)
    # ============================================================================

    async def get_org_credentials_cache(
        self,
        organization_id: str
    ) -> Optional[Dict[str, str]]:
        """
        Get cached credential mapping for an organization.
        Maps integration_name -> credential_display_name for default credentials.

        Args:
            organization_id: Organization ID

        Returns:
            Dict mapping integration_name to display_name, None if not cached
        """
        if not self.is_enabled:
            return None

        try:
            cache_key = f"org_credentials:{organization_id}"
            data = await self._redis.get(cache_key)
            if data:
                logger.debug(f"[Redis] Org credentials cache HIT: org={organization_id[:8]}...")
                return json.loads(data)
            logger.debug(f"[Redis] Org credentials cache MISS: org={organization_id[:8]}...")
            return None

        except Exception as e:
            logger.error(f"[Redis] Failed to get org credentials cache: {e}")
            return None

    async def set_org_credentials_cache(
        self,
        organization_id: str,
        credential_map: Dict[str, str],
        ttl_seconds: int = 1800  # 30 minutes (active invalidation on CRUD)
    ) -> bool:
        """
        Cache credential mapping for an organization.

        Args:
            organization_id: Organization ID
            credential_map: Dict mapping integration_name to credential display_name
            ttl_seconds: Cache TTL (default 30 min, actively invalidated on changes)

        Returns:
            True if cached successfully, False on error
        """
        if not self.is_enabled:
            return False

        try:
            cache_key = f"org_credentials:{organization_id}"
            await self._redis.set(
                cache_key,
                json.dumps(credential_map),
                ex=ttl_seconds
            )
            logger.info(f"[Redis] Cached org credentials: org={organization_id[:8]}..., {len(credential_map)} credentials, TTL={ttl_seconds}s")
            return True

        except Exception as e:
            logger.error(f"[Redis] Failed to cache org credentials: {e}")
            return False

    async def delete_org_credentials_cache(self, organization_id: str) -> bool:
        """
        Invalidate credentials cache for an organization.
        Call this when credentials are added, updated, or deleted.

        Args:
            organization_id: Organization ID

        Returns:
            True if deleted or didn't exist, False on error
        """
        if not self.is_enabled:
            return True

        try:
            cache_key = f"org_credentials:{organization_id}"
            deleted = await self._redis.delete(cache_key)
            if deleted:
                logger.info(f"[Redis] Invalidated org credentials cache: org={organization_id[:8]}...")
            return True

        except Exception as e:
            logger.error(f"[Redis] Failed to delete org credentials cache: {e}")
            return False

    # ============================================================================
    # Knowledge Base Cache (per organization)
    # ============================================================================

    async def get_knowledge_bases_cache(
        self,
        organization_id: str
    ) -> Optional[List[Dict[str, Any]]]:
        """
        Get cached knowledge bases list for an organization.

        Args:
            organization_id: Organization ID

        Returns:
            List of knowledge base dicts, None if not cached
        """
        if not self.is_enabled:
            return None

        try:
            cache_key = f"knowledge_bases:{organization_id}"
            data = await self._redis.get(cache_key)
            if data:
                logger.debug(f"[Redis] Knowledge bases cache HIT: org={organization_id[:8]}...")
                return json.loads(data)
            logger.debug(f"[Redis] Knowledge bases cache MISS: org={organization_id[:8]}...")
            return None

        except Exception as e:
            logger.error(f"[Redis] Failed to get knowledge bases cache: {e}")
            return None

    async def set_knowledge_bases_cache(
        self,
        organization_id: str,
        knowledge_bases: List[Dict[str, Any]],
        ttl_seconds: int = 1800  # 30 minutes (active invalidation on CRUD)
    ) -> bool:
        """
        Cache knowledge bases list for an organization.

        Args:
            organization_id: Organization ID
            knowledge_bases: List of knowledge base dicts
            ttl_seconds: Cache TTL (default 30 min, actively invalidated on changes)

        Returns:
            True if cached successfully, False on error
        """
        if not self.is_enabled:
            return False

        try:
            cache_key = f"knowledge_bases:{organization_id}"
            await self._redis.set(
                cache_key,
                json.dumps(knowledge_bases, default=str),
                ex=ttl_seconds
            )
            logger.info(f"[Redis] Cached knowledge bases: org={organization_id[:8]}..., {len(knowledge_bases)} KBs, TTL={ttl_seconds}s")
            return True

        except Exception as e:
            logger.error(f"[Redis] Failed to cache knowledge bases: {e}")
            return False

    async def delete_knowledge_bases_cache(self, organization_id: str) -> bool:
        """
        Invalidate knowledge bases cache for an organization.
        Call this when KBs are created, deleted, updated, or documents change.

        Args:
            organization_id: Organization ID

        Returns:
            True if deleted or didn't exist, False on error
        """
        if not self.is_enabled:
            return True

        try:
            cache_key = f"knowledge_bases:{organization_id}"
            deleted = await self._redis.delete(cache_key)
            if deleted:
                logger.info(f"[Redis] Invalidated knowledge bases cache: org={organization_id[:8]}...")
            return True

        except Exception as e:
            logger.error(f"[Redis] Failed to delete knowledge bases cache: {e}")
            return False



redis_client = RedisClient()
