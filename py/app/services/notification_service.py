"""
Notification Service for System and Organization Notifications
"""
import asyncio
import logging
import uuid
from typing import Dict, Any, Optional, List
from sqlalchemy import select, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime

from ..core.database import AsyncSessionLocal
from ..models.notification import SystemNotification, OrganizationNotification
from ..models.organization import OrganizationInvitation, OrganizationMember
from ..models.user import User

logger = logging.getLogger(__name__)


class NotificationService:
    """Service for managing system and organization notifications"""

    @staticmethod
    async def get_user_notifications(
        user_id: str,
        user_email: str,
        organization_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Get all notifications for a user.

        Returns:
        - invitation notifications (from organization_invitations)
        - system notifications (from system_notifications)
        - organization notifications (from organization_notifications) if organization_id is provided

        Filters:
        - System: expires_at not passed, notified_by != user_id
        - Organization: expires_at not passed, notified_by != user_id, org matches
        - Invitations: pending, not expired, user is target

        Args:
            user_id: User's UUID
            user_email: User's email
            organization_id: Optional organization ID to filter organization notifications

        Returns:
            Dict with success status and notifications list
        """
        # The three notification sources (invitations, system, organization) are
        # INDEPENDENT — different tables, no shared data — but were queried serially.
        # Run them CONCURRENTLY, each in its own session, so wall-time becomes the MAX of
        # the three round-trips instead of their SUM. Payload is unchanged: the same rows
        # are concatenated in the same (invitation, system, org) order and given the same
        # stable sort below, so the response is byte-identical to the serial version.
        now = datetime.utcnow()

        async def _invitation_notifications() -> List[Dict[str, Any]]:
            from ..services.organization_service import OrganizationService
            out: List[Dict[str, Any]] = []
            invitation_result = await OrganizationService.get_user_all_pending_invitations_optimized(
                user_id=user_id,
                user_email=user_email
            )
            if invitation_result.get("success"):
                for inv in invitation_result.get("invitations", []):
                    org = inv.get("organization", {})
                    invited_by = inv.get("invited_by", {})
                    org_name = org.get("name", "Unknown Organization")
                    org_id = org.get("id")
                    out.append({
                        "notification_type": "invitation",
                        "id": inv["id"],
                        "organization_id": org_id,
                        "organization_name": org_name,
                        "message": f"You have been invited to join {org_name} as {inv['role']}",
                        "created_at": inv["created_at"],
                        "expires_at": inv["expires_at"],
                        "role": inv["role"],
                        "invited_by_email": invited_by.get("email"),
                        "invitation_message": inv.get("invitation_message"),
                    })
            return out

        async def _system_notifications() -> List[Dict[str, Any]]:
            # Filter: expires_at not passed AND notified_by != user_id
            out: List[Dict[str, Any]] = []
            async with AsyncSessionLocal() as db:
                system_query = select(SystemNotification).where(
                    and_(
                        SystemNotification.notified_by != uuid.UUID(user_id),
                        or_(
                            SystemNotification.expires_at.is_(None),
                            SystemNotification.expires_at > now
                        )
                    )
                ).order_by(SystemNotification.notified_at.desc())
                system_result = await db.execute(system_query)
                for notif in system_result.scalars().all():
                    out.append({
                        "notification_type": "system",
                        "id": str(notif.id),
                        "notification_topic": notif.notification_topic,
                        "message": notif.message,
                        "notification_url": notif.notification_url,
                        "created_at": notif.created_at.isoformat() if notif.created_at else None,
                        "notified_at": notif.notified_at.isoformat() if notif.notified_at else None,
                        "expires_at": notif.expires_at.isoformat() if notif.expires_at else None,
                    })
            return out

        async def _organization_notifications() -> List[Dict[str, Any]]:
            # Filter: org matches, expires_at not passed, notified_by != user_id,
            # AND (notified_to IS NULL [broadcast] OR notified_to = user_id [targeted])
            if not organization_id:
                return []
            out: List[Dict[str, Any]] = []
            async with AsyncSessionLocal() as db:
                org_query = select(OrganizationNotification).where(
                    and_(
                        OrganizationNotification.organization_id == uuid.UUID(organization_id),
                        OrganizationNotification.notified_by != uuid.UUID(user_id),
                        or_(
                            OrganizationNotification.expires_at.is_(None),
                            OrganizationNotification.expires_at > now
                        ),
                        or_(
                            OrganizationNotification.notified_to.is_(None),  # Broadcast to all
                            OrganizationNotification.notified_to == uuid.UUID(user_id)  # Targeted to user
                        )
                    )
                ).order_by(OrganizationNotification.notified_at.desc())
                org_result = await db.execute(org_query)
                for notif in org_result.scalars().all():
                    out.append({
                        "notification_type": "organization",
                        "id": str(notif.id),
                        "organization_id": str(notif.organization_id),
                        "notification_topic": notif.notification_topic,
                        "message": notif.message,
                        "notification_url": notif.notification_url,
                        "created_at": notif.created_at.isoformat() if notif.created_at else None,
                        "notified_at": notif.notified_at.isoformat() if notif.notified_at else None,
                        "expires_at": notif.expires_at.isoformat() if notif.expires_at else None,
                        "is_broadcast": notif.notified_to is None,
                    })
            return out

        try:
            inv_list, sys_list, org_list = await asyncio.gather(
                _invitation_notifications(),
                _system_notifications(),
                _organization_notifications(),
            )
            # Preserve the original pre-sort order (invitation, system, org) so the stable
            # sort produces a result byte-identical to the previous serial version.
            notifications = inv_list + sys_list + org_list
            notifications.sort(key=lambda x: x.get("notified_at") or x.get("created_at") or "", reverse=True)

            return {
                "success": True,
                "notifications": notifications,
                "total": len(notifications)
            }

        except Exception as e:
            logger.error(f"Error getting user notifications: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e)
            }

    @staticmethod
    async def create_system_notification(
        notification_topic: str,
        message: str,
        notified_by: str,
        notification_url: Optional[str] = None,
        expires_at: Optional[datetime] = None
    ) -> Dict[str, Any]:
        """
        Create a system notification.

        Args:
            notification_topic: One of 'notice', 'incident', 'changelog'
            message: Notification message
            notified_by: User ID who created the notification
            notification_url: Optional URL for the notification
            expires_at: Optional expiration date

        Returns:
            Dict with success status and notification data
        """
        try:
            # Validate topic
            valid_topics = ['notice', 'incident', 'changelog']
            if notification_topic not in valid_topics:
                return {
                    "success": False,
                    "error": f"Invalid notification_topic. Must be one of: {', '.join(valid_topics)}"
                }

            async with AsyncSessionLocal() as db:
                notification = SystemNotification(
                    notification_topic=notification_topic,
                    message=message,
                    notified_by=uuid.UUID(notified_by),
                    notification_url=notification_url,
                    expires_at=expires_at
                )

                db.add(notification)
                await db.commit()
                await db.refresh(notification)

                return {
                    "success": True,
                    "notification": {
                        "id": str(notification.id),
                        "notification_topic": notification.notification_topic,
                        "message": notification.message,
                        "notification_url": notification.notification_url,
                        "created_at": notification.created_at.isoformat(),
                        "notified_at": notification.notified_at.isoformat(),
                        "expires_at": notification.expires_at.isoformat() if notification.expires_at else None,
                    }
                }

        except Exception as e:
            logger.error(f"Error creating system notification: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e)
            }

    @staticmethod
    async def create_organization_notification(
        organization_id: str,
        notification_topic: str,
        message: str,
        notified_by: str,
        notified_to: Optional[str] = None,
        notification_url: Optional[str] = None,
        expires_at: Optional[datetime] = None
    ) -> Dict[str, Any]:
        """
        Create an organization notification.

        Args:
            organization_id: Organization UUID
            notification_topic: One of 'integration', 'attention'
            message: Notification message
            notified_by: User ID who created the notification
            notified_to: Optional target user ID (NULL = broadcast to all org members)
            notification_url: Optional URL for the notification
            expires_at: Optional expiration date

        Returns:
            Dict with success status and notification data
        """
        try:
            # Validate topic
            valid_topics = ['integration', 'attention']
            if notification_topic not in valid_topics:
                return {
                    "success": False,
                    "error": f"Invalid notification_topic. Must be one of: {', '.join(valid_topics)}"
                }

            async with AsyncSessionLocal() as db:
                # Verify notified_by is a member of the organization
                from ..services.organization_service import OrganizationService
                user_role = await OrganizationService.get_user_organization_role(
                    notified_by,
                    organization_id
                )

                if not user_role:
                    return {
                        "success": False,
                        "error": "User is not a member of this organization"
                    }

                # If notified_to is provided, verify they are a member
                if notified_to:
                    target_role = await OrganizationService.get_user_organization_role(
                        notified_to,
                        organization_id
                    )

                    if not target_role:
                        return {
                            "success": False,
                            "error": "Target user is not a member of this organization"
                        }

                notification = OrganizationNotification(
                    organization_id=uuid.UUID(organization_id),
                    notification_topic=notification_topic,
                    message=message,
                    notified_by=uuid.UUID(notified_by),
                    notified_to=uuid.UUID(notified_to) if notified_to else None,
                    notification_url=notification_url,
                    expires_at=expires_at
                )

                db.add(notification)
                await db.commit()
                await db.refresh(notification)

                return {
                    "success": True,
                    "notification": {
                        "id": str(notification.id),
                        "organization_id": str(notification.organization_id),
                        "notification_topic": notification.notification_topic,
                        "message": notification.message,
                        "notification_url": notification.notification_url,
                        "created_at": notification.created_at.isoformat(),
                        "notified_at": notification.notified_at.isoformat(),
                        "expires_at": notification.expires_at.isoformat() if notification.expires_at else None,
                        "is_broadcast": notification.notified_to is None,
                        "notified_to": str(notification.notified_to) if notification.notified_to else None,
                    }
                }

        except Exception as e:
            logger.error(f"Error creating organization notification: {e}", exc_info=True)
            return {
                "success": False,
                "error": str(e)
            }
