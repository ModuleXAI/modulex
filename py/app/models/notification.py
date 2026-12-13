"""
Notification Models for System and Organization Notifications
"""
from sqlalchemy import (
    Column, String, DateTime, Text, ForeignKey, CheckConstraint, Index
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from datetime import datetime
import uuid

from ..core.database import Base


class SystemNotification(Base):
    """System notification model for system-wide notifications"""
    __tablename__ = "system_notifications"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    created_at = Column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False
    )
    expires_at = Column(
        DateTime(timezone=True),
        nullable=True
    )  # NULL = never expires
    notified_at = Column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False,
        index=True
    )
    notification_topic = Column(
        String(50),
        nullable=False
    )  # 'notice', 'incident', 'changelog'
    message = Column(
        Text,
        nullable=False
    )
    notification_url = Column(
        String(500),
        nullable=True
    )
    notified_by = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    # Relationships
    notifier = relationship("User", foreign_keys=[notified_by])

    # Table constraints
    __table_args__ = (
        CheckConstraint(
            "notification_topic IN ('notice', 'incident', 'changelog')",
            name='check_system_notification_topic'
        ),
        # Composite index for notifications query (without partial where clause)
        Index(
            'idx_system_notifications_expires_notified',
            'expires_at', 'notified_at'
        ),
        # Index for topic filtering
        Index(
            'idx_system_notifications_topic',
            'notification_topic', 'notified_at'
        ),
    )

    def __repr__(self):
        return (f"<SystemNotification(id={self.id}, "
                f"topic='{self.notification_topic}', "
                f"message='{self.message[:50]}...')>")


class OrganizationNotification(Base):
    """Organization notification model for organization-specific notifications"""
    __tablename__ = "organization_notifications"

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        index=True
    )
    organization_id = Column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    created_at = Column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False
    )
    notified_at = Column(
        DateTime(timezone=True),
        default=datetime.utcnow,
        nullable=False,
        index=True
    )
    expires_at = Column(
        DateTime(timezone=True),
        nullable=True
    )  # NULL = never expires
    notification_topic = Column(
        String(50),
        nullable=False
    )  # 'integration', 'attention'
    message = Column(
        Text,
        nullable=False
    )
    notification_url = Column(
        String(500),
        nullable=True
    )
    notified_by = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )
    notified_to = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True
    )  # NULL = broadcast to all org members

    # Relationships
    organization = relationship("Organization")
    notifier = relationship("User", foreign_keys=[notified_by])
    target_user = relationship("User", foreign_keys=[notified_to])

    # Table constraints
    __table_args__ = (
        CheckConstraint(
            "notification_topic IN ('integration', 'attention')",
            name='check_org_notification_topic'
        ),
        # Composite index for organization notification queries
        Index(
            'idx_org_notifications_org_expires_notified',
            'organization_id', 'expires_at', 'notified_at'
        ),
        # Partial index for targeted notifications
        Index(
            'idx_org_notifications_notified_to',
            'notified_to', 'notified_at',
            postgresql_where="notified_to IS NOT NULL"
        ),
        # Index for topic filtering within organization
        Index(
            'idx_org_notifications_org_topic',
            'organization_id', 'notification_topic', 'notified_at'
        ),
    )

    def __repr__(self):
        target = f"user={self.notified_to}" if self.notified_to else "all members"
        return (f"<OrganizationNotification(id={self.id}, "
                f"org={self.organization_id}, "
                f"topic='{self.notification_topic}', "
                f"target={target})>")
