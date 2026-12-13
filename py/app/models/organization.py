"""
Organization Model for Multi-Organization Support
"""
from sqlalchemy import (
    Column, String, DateTime, Boolean, Text, ForeignKey,
    UniqueConstraint, CheckConstraint, Index, text, BigInteger
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import relationship
from datetime import datetime
import uuid

from ..core.database import Base


class Organization(Base):
    """Organization model for multi-organization architecture"""
    __tablename__ = "organizations"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    slug = Column(
        String(50),
        unique=True,
        nullable=False,
        index=True
    )  # URL-friendly identifier like 'acme-corp'
    name = Column(
        String(255),
        nullable=False
    )  # Display name like 'ACME Corporation'
    domain = Column(
        String(255),
        nullable=True,
        index=True
    )  # Organization domain like 'acme.com'
    is_active = Column(
        Boolean,
        default=True
    )  # Whether organization is active
    is_default = Column(
        Boolean,
        default=False
    )  # Whether this is the default/system organization
    settings = Column(
        JSONB,
        nullable=False,
        default={}
    )  # Custom organization settings
    # Files-product storage counter (Phase 2): denormalized sum of live organization_files.size for
    # this org, enforced against the storage.storage_bytes plan entitlement. Maintained atomically by
    # the file accounting path; NOT touched by the knowledge-base storage accounting (which enforces
    # the same cap via a live SUM of kb_documents). Backfilled to 0 (Files start empty).
    storage_used_bytes = Column(BigInteger, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(
        DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow
    )

    __table_args__ = (
        # Admin ops-dashboard org list: default sort is created_at DESC over active orgs, and
        # filters scope to is_active — this composite serves both the ORDER BY and the WHERE.
        Index(
            "idx_organizations_active_created",
            "is_active", "created_at",
            info={
                "priority": "P1",
                "impact": "scalable admin org-list sort/paginate over tens of thousands of orgs",
                "location": "admin_service.py:list_organizations_with_credit",
            },
        ),
    )

    # Relationships
    members = relationship(
        "OrganizationMember",
        back_populates="organization"
    )
    invitations = relationship(
        "OrganizationInvitation",
        back_populates="organization"
    )
    chats = relationship(
        "Chat",
        back_populates="organization"
    )
    # available_tools = relationship("AvailableTool",
    #                               back_populates="organization")
    # installed_tools = relationship("InstalledTool",
    #                               back_populates="organization")


class OrganizationMember(Base):
    """Organization member model for user-organization relationships"""
    __tablename__ = "organization_members"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    role = Column(
        String(50),
        nullable=False,
        default="admin"
    )  # 'owner', 'admin' ('member' role retired 2026-06-20)
    invited_by = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=True
    )
    invited_at = Column(DateTime(timezone=True), nullable=True)
    joined_at = Column(DateTime(timezone=True), default=datetime.utcnow)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)

    # Relationships
    user = relationship(
        "User",
        foreign_keys=[user_id],
        back_populates="organizations"
    )
    organization = relationship("Organization", back_populates="members")
    inviter = relationship("User", foreign_keys=[invited_by])

    # Table constraints
    __table_args__ = (
        UniqueConstraint('user_id', 'organization_id',
                         name='unique_user_organization'),
        # Performance Indexes (P0: Critical Priority)
        Index(
            'idx_org_members_org_active',
            'organization_id', 'is_active',
            info={
                'priority': 'P0',
                'impact': '10-20x faster member counts',
                'location': 'auth_service.py:139-144, dashboard.py:211-222'
            }
        ),
        # Performance Indexes (P1: High Priority)
        Index(
            'idx_org_members_user_role_active',
            'user_id', 'role', 'is_active',
            info={
                'priority': 'P1',
                'impact': '10-20x faster personal org lookup',
                'location': 'organization_service.py:112-134'
            }
        ),
    )

    def __repr__(self):
        return (f"<OrganizationMember(user_id={self.user_id}, "
                f"organization_id={self.organization_id}, "
                f"role={self.role})>")


class OrganizationInvitation(Base):
    """Organization invitation model for user invitations"""
    __tablename__ = "organization_invitations"

    # Primary key
    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )

    # Core invitation fields
    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    invited_by_user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
        index=True
    )
    invited_email = Column(
        String(255),
        nullable=False,
        index=True
    )  # Davet edilen kişinin emaili
    invited_user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=True,
        index=True
    )  # Eğer sistemde kayıtlı kullanıcıysa

    # Role and permissions (sadece admin ve member olabilir)
    role = Column(
        String(50),
        nullable=False,
        default="admin"
    )  # 'admin' ('member' retired; owner olamaz)

    # Invitation status and lifecycle
    status = Column(
        String(20),
        nullable=False,
        default="pending",
        index=True
    )  # 'pending', 'accepted', 'rejected', 'expired', 'canceled'
    invitation_token = Column(
        String(255),
        unique=True,
        nullable=False,
        index=True
    )  # Güvenli unique token

    # Timestamps
    created_at = Column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        index=True
    )
    expires_at = Column(
        DateTime(timezone=True),
        nullable=False,
        index=True
    )  # Davet geçerlilik süresi
    accepted_at = Column(DateTime(timezone=True), nullable=True)
    rejected_at = Column(DateTime(timezone=True), nullable=True)
    canceled_at = Column(DateTime(timezone=True), nullable=True)

    # Optional fields
    invitation_message = Column(Text, nullable=True)  # Opsiyonel mesaj
    invitation_metadata = Column(
        JSONB,
        nullable=False,
        default={}
    )  # Ek bilgiler (IP, user agent vs.)

    # Relationships
    organization = relationship("Organization", back_populates="invitations")
    invited_by_user = relationship(
        "User",
        foreign_keys=[invited_by_user_id]
    )
    invited_user = relationship(
        "User",
        foreign_keys=[invited_user_id]
    )

    # Table constraints
    __table_args__ = (
        CheckConstraint(
            "role IN ('admin', 'member')",
            name='check_invitation_role'
        ),
        # Partial unique index: Only one pending invitation per org+email
        Index(
            'unique_pending_invitation',
            'organization_id', 'invited_email',
            unique=True,
            postgresql_where=text("status = 'pending'")
        ),
        Index('ix_invitations_email_status', 'invited_email', 'status'),
        Index('ix_invitations_token_status', 'invitation_token', 'status'),
        # Performance Indexes (P2: Medium Priority)
        Index(
            'idx_invitations_org_status_created',
            'organization_id', 'status', text('created_at DESC'),
            info={
                'priority': 'P2',
                'impact': '8-12x faster invitation sorting',
                'location': 'dashboard.py:1040-1045'
            }
        ),
        # Performance Indexes (P1: High Priority) - User invitation queries
        Index(
            'idx_invitations_email_status_expires_created',
            'invited_email', 'status', 'expires_at', text('created_at DESC'),
            info={
                'priority': 'P1',
                'impact': '15-25x faster user invitation lookups with filtering and sorting',
                'location': 'auth.py:get_user_pending_invitations, organization_service.py:get_user_pending_invitations_v2'
            }
        ),
    )

    def __repr__(self):
        return (f"<OrganizationInvitation(id={self.id}, "
                f"email='{self.invited_email}', "
                f"status='{self.status}', "
                f"role='{self.role}')>")