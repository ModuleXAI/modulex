"""
Simplified User Models for ModuleX
"""
from sqlalchemy import (
    Column, String, DateTime, Boolean, Index, func, ForeignKey
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from datetime import datetime
import uuid

from ..core.database import Base


class User(Base):
    """User model"""
    __tablename__ = "users"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )

    password_hash = Column(String, nullable=False)
    # Optional explicit binding for an operator-configured MCP OAuth issuer.
    oauth_subject = Column(String(255), unique=True, nullable=True)
    username = Column(String, nullable=True, index=True)
    email = Column(
        String,
        unique=True,
        index=True,
        nullable=False
    )  # Email required for login
    role = Column(
        String,
        nullable=False,
        default="USER"
    )  # Only INSTANCE_ADMIN can manage users and workspaces.
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(
        DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow
    )

    # Relationships
    organizations = relationship(
        "OrganizationMember",
        back_populates="user",
        foreign_keys="OrganizationMember.user_id",
        cascade="all, delete-orphan"
    )
    chats = relationship(
        "Chat",
        back_populates="creator"
    )

    # Performance Indexes (P0: Critical Priority)
    __table_args__ = (
        Index(
            'idx_users_email_lower',
            func.lower(email),
            info={
                'priority': 'P0',
                'impact': '100x faster user search',
                'location': 'organization.py:858-863'
            }
        ),
        Index(
            'idx_users_username_lower',
            func.lower(username),
            info={
                'priority': 'P0',
                'impact': '100x faster user search',
                'location': 'organization.py:858-863'
            }
        ),
    )


class LocalSession(Base):
    """Only a one-way digest of the browser cookie is kept in the database."""
    __tablename__ = "local_sessions"
    digest = Column(String(64), primary_key=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"),
                     nullable=False, index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
