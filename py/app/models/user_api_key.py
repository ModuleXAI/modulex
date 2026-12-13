"""
User API Key Model

Stores hashed API keys tied to user accounts with optional organization scope.
API keys can be used instead of JWT tokens for programmatic access.
"""
from sqlalchemy import (
    Column, String, DateTime, Boolean, ForeignKey, Integer, Index
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
from datetime import datetime, timezone
import uuid

from ..core.database import Base


class UserApiKey(Base):
    """
    User-owned API keys for programmatic access.

    Features:
    - Optional organization scope (null = all user's orgs)
    - Optional expiration (null = never expires)
    - Per-key rate limiting
    - Usage tracking (last_used_at, last_used_ip)
    """
    __tablename__ = "user_api_keys"

    # Primary Key
    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )

    # Owner - User who created the key
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    # Optional organization scope
    # null = key works for all organizations user is member of
    # set = key only works for this specific organization
    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
        index=True
    )

    # Key identification
    name = Column(
        String(255),
        nullable=False
    )  # User-friendly name like "Production Server"

    key_hint = Column(
        String(12),
        nullable=False,
        index=True
    )  # First 8 chars of random part for identification (e.g., "2J9vK4xM")

    # Security - SHA-256 hash of pepper + key
    key_hash = Column(
        String(64),
        nullable=False,
        unique=True,
        index=True
    )  # 64 hex chars

    # Expiration
    expires_at = Column(
        DateTime(timezone=True),
        nullable=True
    )  # null = never expires

    # Rate limiting
    rate_limit_per_minute = Column(
        Integer,
        nullable=False,
        default=60
    )  # Per-key rate limit

    # Status
    is_active = Column(
        Boolean,
        default=True,
        nullable=False,
        index=True
    )

    # Usage tracking
    last_used_at = Column(
        DateTime(timezone=True),
        nullable=True
    )

    last_used_ip = Column(
        String(45),  # IPv6 max length
        nullable=True
    )

    # Additional info (named key_metadata to avoid SQLAlchemy reserved name conflict)
    key_metadata = Column(
        JSONB,
        nullable=False,
        default=dict
    )

    # Timestamps
    created_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    revoked_at = Column(
        DateTime(timezone=True),
        nullable=True
    )  # When the key was revoked

    # Relationships
    user = relationship(
        "User",
        backref="api_keys"
    )
    organization = relationship(
        "Organization"
    )

    # Performance Indexes
    __table_args__ = (
        # P0: Most critical - API key verification lookup
        Index(
            'idx_user_api_keys_hash_active',
            'key_hash', 'is_active',
            info={
                'priority': 'P0',
                'impact': 'Fast API key verification (auth critical path)',
                'location': 'auth.py'
            }
        ),
        # P0: List user's API keys
        Index(
            'idx_user_api_keys_user_active',
            'user_id', 'is_active',
            info={
                'priority': 'P0',
                'impact': 'Fast key listing for user',
                'location': 'api_key_service.py'
            }
        ),
        # P1: Organization-scoped keys lookup
        Index(
            'idx_user_api_keys_org_active',
            'organization_id', 'is_active',
            info={
                'priority': 'P1',
                'impact': 'Org-scoped key queries',
                'location': 'api_key_service.py'
            }
        ),
    )

    @property
    def is_expired(self) -> bool:
        """Check if key is expired"""
        if not self.expires_at:
            return False
        now = datetime.now(timezone.utc)
        # Handle both timezone-aware and naive datetimes
        expires = self.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        return now >= expires

    @property
    def is_valid(self) -> bool:
        """Check if key is valid (active and not expired)"""
        return self.is_active and not self.is_expired

    def __repr__(self) -> str:
        return (
            f"<UserApiKey(id={self.id}, "
            f"user_id={self.user_id}, "
            f"name='{self.name}', "
            f"hint='{self.key_hint}...', "
            f"active={self.is_active})>"
        )
