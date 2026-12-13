"""
API Key Management Service

Handles creation, listing, revocation, and verification of user API keys.
All database operations are performed through this service.
"""
import logging
from typing import Optional, List, Dict, Any
from datetime import datetime, timezone
from uuid import UUID
from sqlalchemy import select, and_, func
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.database import AsyncSessionLocal
from ..core.config import settings
from ..core.api_key_utils import generate_api_key, mask_api_key
from ..models.user_api_key import UserApiKey
from ..models.organization import OrganizationMember

logger = logging.getLogger(__name__)


class ApiKeyServiceError(Exception):
    """Base exception for API key service errors"""

    def __init__(self, message: str, code: str = "API_KEY_ERROR"):
        self.message = message
        self.code = code
        super().__init__(message)


class ApiKeyService:
    """Service for managing user API keys"""

    @staticmethod
    async def create_api_key(
        user_id: str,
        name: str,
        organization_id: Optional[str] = None,
        expires_at: Optional[datetime] = None,
        rate_limit_per_minute: int = None,
        key_metadata: Optional[Dict[str, Any]] = None,
        db: Optional[AsyncSession] = None
    ) -> Dict[str, Any]:
        """
        Create a new API key for a user.

        IMPORTANT: The full API key is returned ONLY in this response.
        It cannot be retrieved later - only the hint will be visible.

        Args:
            user_id: User UUID string
            name: Friendly name for the key (e.g., "Production Server")
            organization_id: Optional org scope (null = all user's orgs)
            expires_at: Optional expiration datetime (null = never)
            rate_limit_per_minute: Custom rate limit (uses default if None)
            key_metadata: Optional metadata dict
            db: Optional database session

        Returns:
            Dict with key details including the full key

        Raises:
            ApiKeyServiceError: If creation fails
        """
        rate_limit = rate_limit_per_minute or settings.API_KEY_DEFAULT_RATE_LIMIT
        max_keys = settings.API_KEY_MAX_PER_USER

        async def _create(session: AsyncSession) -> Dict[str, Any]:
            # Check key limit for user
            count_result = await session.execute(
                select(func.count()).select_from(UserApiKey).where(
                    and_(
                        UserApiKey.user_id == UUID(user_id),
                        UserApiKey.is_active == True
                    )
                )
            )
            current_count = count_result.scalar() or 0

            if current_count >= max_keys:
                raise ApiKeyServiceError(
                    f"Maximum API keys ({max_keys}) reached. "
                    "Please revoke unused keys before creating new ones.",
                    code="MAX_KEYS_EXCEEDED"
                )

            # Verify organization membership if scoped
            if organization_id:
                member_result = await session.execute(
                    select(OrganizationMember).where(
                        and_(
                            OrganizationMember.user_id == UUID(user_id),
                            OrganizationMember.organization_id == UUID(organization_id),
                            OrganizationMember.is_active == True
                        )
                    )
                )
                if not member_result.scalar_one_or_none():
                    raise ApiKeyServiceError(
                        "Cannot scope key to organization you're not a member of.",
                        code="NOT_ORG_MEMBER"
                    )

            # Generate cryptographically secure key
            full_key, key_hash, key_hint = generate_api_key()

            # Create database record
            api_key = UserApiKey(
                user_id=UUID(user_id),
                organization_id=UUID(organization_id) if organization_id else None,
                name=name,
                key_hint=key_hint,
                key_hash=key_hash,
                expires_at=expires_at,
                rate_limit_per_minute=rate_limit,
                key_metadata=key_metadata or {},
                is_active=True
            )

            session.add(api_key)
            await session.commit()
            await session.refresh(api_key)

            logger.info(
                f"[api_key] Created key for user {user_id[:8]}...: "
                f"hint={key_hint}, org_scope={organization_id is not None}"
            )

            return {
                "id": str(api_key.id),
                "name": api_key.name,
                "key": full_key,  # ONLY returned on creation!
                "key_hint": api_key.key_hint,
                "masked_key": mask_api_key(full_key),
                "organization_id": str(api_key.organization_id) if api_key.organization_id else None,
                "expires_at": api_key.expires_at.isoformat() if api_key.expires_at else None,
                "rate_limit_per_minute": api_key.rate_limit_per_minute,
                "is_active": api_key.is_active,
                "created_at": api_key.created_at.isoformat()
            }

        try:
            if db:
                return await _create(db)
            else:
                async with AsyncSessionLocal() as session:
                    return await _create(session)

        except ApiKeyServiceError:
            raise
        except Exception as e:
            logger.error(f"[api_key] Failed to create key: {e}")
            raise ApiKeyServiceError(f"Failed to create API key: {str(e)}")

    @staticmethod
    async def list_user_keys(
        user_id: str,
        include_revoked: bool = False,
        db: Optional[AsyncSession] = None
    ) -> List[Dict[str, Any]]:
        """
        List all API keys for a user.

        Note: Full keys are NEVER returned - only hints and masked versions.

        Args:
            user_id: User UUID string
            include_revoked: Whether to include revoked keys

        Returns:
            List of key details (without secrets)
        """
        async def _list(session: AsyncSession) -> List[Dict[str, Any]]:
            conditions = [UserApiKey.user_id == UUID(user_id)]
            if not include_revoked:
                conditions.append(UserApiKey.is_active == True)

            result = await session.execute(
                select(UserApiKey)
                .where(and_(*conditions))
                .order_by(UserApiKey.created_at.desc())
            )
            keys = result.scalars().all()

            return [
                {
                    "id": str(key.id),
                    "name": key.name,
                    "key_hint": key.key_hint,
                    "masked_key": f"mx_live_{key.key_hint}{'*' * 8}",
                    "organization_id": str(key.organization_id) if key.organization_id else None,
                    "expires_at": key.expires_at.isoformat() if key.expires_at else None,
                    "is_expired": key.is_expired,
                    "is_active": key.is_active,
                    "rate_limit_per_minute": key.rate_limit_per_minute,
                    "last_used_at": key.last_used_at.isoformat() if key.last_used_at else None,
                    "created_at": key.created_at.isoformat(),
                    "revoked_at": key.revoked_at.isoformat() if key.revoked_at else None
                }
                for key in keys
            ]

        if db:
            return await _list(db)
        else:
            async with AsyncSessionLocal() as session:
                return await _list(session)

    @staticmethod
    async def revoke_key(
        key_id: str,
        user_id: str,
        db: Optional[AsyncSession] = None
    ) -> bool:
        """
        Revoke an API key.

        This action is permanent - revoked keys cannot be restored.
        The key remains in database for audit purposes.

        Args:
            key_id: API key UUID string
            user_id: User UUID string (for ownership verification)

        Returns:
            True if revoked, False if not found

        Raises:
            ApiKeyServiceError: If revocation fails
        """
        async def _revoke(session: AsyncSession) -> bool:
            result = await session.execute(
                select(UserApiKey).where(
                    and_(
                        UserApiKey.id == UUID(key_id),
                        UserApiKey.user_id == UUID(user_id),
                        UserApiKey.is_active == True
                    )
                )
            )
            api_key = result.scalar_one_or_none()

            if not api_key:
                return False

            api_key.is_active = False
            api_key.revoked_at = datetime.now(timezone.utc)

            await session.commit()

            logger.info(
                f"[api_key] Revoked key {key_id[:8]}... for user {user_id[:8]}..."
            )

            # Clear rate limit counters for revoked key
            try:
                from ..core.redis_client import redis_client
                from .rate_limit_service import RateLimitService
                rate_limiter = RateLimitService(redis_client)
                await rate_limiter.clear_key_limits(key_id)
            except Exception as e:
                logger.warning(f"[api_key] Failed to clear rate limits: {e}")

            return True

        try:
            if db:
                return await _revoke(db)
            else:
                async with AsyncSessionLocal() as session:
                    return await _revoke(session)

        except Exception as e:
            logger.error(f"[api_key] Failed to revoke key: {e}")
            raise ApiKeyServiceError(f"Failed to revoke API key: {str(e)}")

    @staticmethod
    async def get_key_details(
        key_id: str,
        user_id: str,
        db: Optional[AsyncSession] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Get details of a specific API key.

        Note: Full key is NEVER returned.

        Args:
            key_id: API key UUID string
            user_id: User UUID string (for ownership verification)

        Returns:
            Key details dict or None if not found
        """
        async def _get(session: AsyncSession) -> Optional[Dict[str, Any]]:
            result = await session.execute(
                select(UserApiKey).where(
                    and_(
                        UserApiKey.id == UUID(key_id),
                        UserApiKey.user_id == UUID(user_id)
                    )
                )
            )
            key = result.scalar_one_or_none()

            if not key:
                return None

            return {
                "id": str(key.id),
                "name": key.name,
                "key_hint": key.key_hint,
                "masked_key": f"mx_live_{key.key_hint}{'*' * 8}",
                "organization_id": str(key.organization_id) if key.organization_id else None,
                "expires_at": key.expires_at.isoformat() if key.expires_at else None,
                "is_expired": key.is_expired,
                "is_active": key.is_active,
                "rate_limit_per_minute": key.rate_limit_per_minute,
                "last_used_at": key.last_used_at.isoformat() if key.last_used_at else None,
                "last_used_ip": key.last_used_ip,
                "key_metadata": key.key_metadata,
                "created_at": key.created_at.isoformat(),
                "revoked_at": key.revoked_at.isoformat() if key.revoked_at else None
            }

        if db:
            return await _get(db)
        else:
            async with AsyncSessionLocal() as session:
                return await _get(session)

    @staticmethod
    async def update_last_used(
        key_id: str,
        ip_address: Optional[str] = None,
        db: Optional[AsyncSession] = None
    ) -> bool:
        """
        Update last used timestamp and IP for an API key.

        Called automatically during authentication.

        Args:
            key_id: API key UUID string
            ip_address: Client IP address

        Returns:
            True if updated, False on error
        """
        async def _update(session: AsyncSession) -> bool:
            result = await session.execute(
                select(UserApiKey).where(UserApiKey.id == UUID(key_id))
            )
            api_key = result.scalar_one_or_none()

            if not api_key:
                return False

            api_key.last_used_at = datetime.now(timezone.utc)
            if ip_address:
                api_key.last_used_ip = ip_address

            await session.commit()
            return True

        try:
            if db:
                return await _update(db)
            else:
                async with AsyncSessionLocal() as session:
                    return await _update(session)
        except Exception as e:
            logger.error(f"[api_key] Failed to update last_used: {e}")
            return False

    @staticmethod
    async def get_key_by_hash(
        key_hash: str,
        db: Optional[AsyncSession] = None
    ) -> Optional[UserApiKey]:
        """
        Get API key record by hash.

        Used during authentication to find the key.

        Args:
            key_hash: SHA-256 hash of the key

        Returns:
            UserApiKey model or None if not found
        """
        async def _get(session: AsyncSession) -> Optional[UserApiKey]:
            result = await session.execute(
                select(UserApiKey).where(
                    and_(
                        UserApiKey.key_hash == key_hash,
                        UserApiKey.is_active == True
                    )
                )
            )
            return result.scalar_one_or_none()

        if db:
            return await _get(db)
        else:
            async with AsyncSessionLocal() as session:
                return await _get(session)

    @staticmethod
    async def count_user_keys(
        user_id: str,
        active_only: bool = True,
        db: Optional[AsyncSession] = None
    ) -> int:
        """
        Count API keys for a user.

        Args:
            user_id: User UUID string
            active_only: Only count active keys

        Returns:
            Number of keys
        """
        async def _count(session: AsyncSession) -> int:
            conditions = [UserApiKey.user_id == UUID(user_id)]
            if active_only:
                conditions.append(UserApiKey.is_active == True)

            result = await session.execute(
                select(func.count()).select_from(UserApiKey).where(and_(*conditions))
            )
            return result.scalar() or 0

        if db:
            return await _count(db)
        else:
            async with AsyncSessionLocal() as session:
                return await _count(session)
