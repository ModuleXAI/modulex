"""
Notifications API Endpoints

This module provides endpoints for managing and retrieving notifications:
- System notifications (notice, incident, changelog)
- Organization notifications (integration, attention)
- Invitation notifications (from organization_invitations)

Notification Types:
1. invitation: User invitations to organizations
2. system: System-wide notifications (notice, incident, changelog)
3. organization: Organization-specific notifications (integration, attention)

Authentication:
- GET /notifications: user_auth_required (optional X-Organization-ID header)
- POST /notifications/system: DISABLED (was project_admin_required)
- POST /notifications/organization: organization_admin_required
"""
from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Request,
    Header,
)
from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime
import logging

from ..core.auth import (
    user_auth_required,
    organization_admin_required,
    AuthResult
)
from ..services.notification_service import NotificationService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/notifications", tags=["Notifications"])


# Request/Response Models
class CreateSystemNotificationRequest(BaseModel):
    """Request model for creating a system notification"""
    notification_topic: str = Field(
        ...,
        pattern="^(notice|incident|changelog)$",
        description="Notification topic: notice, incident, or changelog"
    )
    message: str = Field(..., min_length=1, max_length=5000)
    notification_url: Optional[str] = Field(None, max_length=500)
    expires_at: Optional[datetime] = None


class CreateOrganizationNotificationRequest(BaseModel):
    """Request model for creating an organization notification"""
    notification_topic: str = Field(
        ...,
        pattern="^(integration|attention)$",
        description="Notification topic: integration or attention"
    )
    message: str = Field(..., min_length=1, max_length=5000)
    notified_to: Optional[str] = Field(
        None,
        description="Target user ID (optional, NULL = broadcast to all org members)"
    )
    notification_url: Optional[str] = Field(None, max_length=500)
    expires_at: Optional[datetime] = None


# Endpoints

@router.get("")
async def get_notifications(
    request: Request,
    current_user: AuthResult = Depends(user_auth_required),
    x_organization_id: Optional[str] = Header(None, alias="X-Organization-ID")
):
    """
    Get all notifications for the current user.

    Returns:
    - Invitation notifications (pending invitations to organizations)
    - System notifications (if not created by the user and not expired)
    - Organization notifications (if X-Organization-ID is provided and valid)

    Headers:
    - Authorization: Bearer {token} (required)
    - X-Organization-ID: {organization_id} (optional)

    Response:
    - notifications: List of notifications sorted by date (newest first)
    - total: Total count of notifications

    Notification Types:
    - invitation: Organization invitations
    - system: System-wide notifications (notice, incident, changelog)
    - organization: Organization-specific notifications (integration, attention)

    Filters Applied:
    - System: expires_at not passed, notified_by != current_user
    - Organization: expires_at not passed, notified_by != current_user, org matches
    - Invitations: pending, not expired, user is target
    """
    try:
        # Get organization_id from header
        organization_id = x_organization_id

        # If organization_id is provided, verify user is a member
        if organization_id:
            from ..services.organization_service import OrganizationService
            user_role = await OrganizationService.get_user_organization_role(
                current_user.user_id,
                organization_id
            )

            if not user_role:
                logger.warning(
                    f"User {current_user.user_id} attempted to access notifications "
                    f"for organization {organization_id} but is not a member"
                )
                # Don't fail, just ignore organization notifications
                organization_id = None

        # Get notifications
        result = await NotificationService.get_user_notifications(
            user_id=current_user.user_id,
            user_email=current_user.email,
            organization_id=organization_id
        )

        if not result.get("success"):
            raise HTTPException(
                status_code=500,
                detail=result.get("error", "Failed to get notifications")
            )

        return {
            "success": True,
            "notifications": result.get("notifications", []),
            "total": result.get("total", 0),
            "organization_id": organization_id
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting notifications: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to get notifications: {str(e)}"
        )


# NOTE: System notification endpoint temporarily disabled
# Uncomment when proper admin authentication is implemented
#
# @router.post("/system")
# async def create_system_notification(
#     request: Request,
#     payload: CreateSystemNotificationRequest,
#     _: bool = Depends(project_admin_required)
# ):
#     """
#     Create a system notification (admin only).
#
#     System notifications are visible to all users across the platform.
#
#     Authentication:
#     - Requires X-API-KEY header (project admin)
#
#     Headers:
#     - X-API-KEY: {api_key} (required)
#
#     Body:
#     - notification_topic: notice, incident, or changelog
#     - message: Notification message (1-5000 chars)
#     - notification_url: Optional URL (max 500 chars)
#     - expires_at: Optional expiration date (ISO 8601)
#
#     System Notification Topics:
#     - notice: General informational notices
#     - incident: System incidents and outages
#     - changelog: Platform updates and changes
#
#     Note: The notification is created with notified_by set to the system admin user.
#     Users will NOT see notifications they created themselves.
#     """
#     try:
#         # For system notifications, we need a system user ID
#         # Since project_admin_required doesn't provide user context,
#         # we'll use a special system user or get the admin from the API key
#         # For now, let's get the first admin user or create a system user concept
#
#         # Get admin user ID (you might want to configure this differently)
#         from ..core.database import AsyncSessionLocal
#         from ..models.user import User
#         from sqlalchemy import select
#
#         async with AsyncSessionLocal() as db:
#             # Get a system admin user
#             result = await db.execute(
#                 select(User).where(User.role == "ADMIN").limit(1)
#             )
#             admin_user = result.scalar_one_or_none()
#
#             if not admin_user:
#                 raise HTTPException(
#                     status_code=500,
#                     detail="No admin user found in system"
#                 )
#
#             notified_by = str(admin_user.id)
#
#         # Create notification
#         result = await NotificationService.create_system_notification(
#             notification_topic=payload.notification_topic,
#             message=payload.message,
#             notified_by=notified_by,
#             notification_url=payload.notification_url,
#             expires_at=payload.expires_at
#         )
#
#         if not result.get("success"):
#             raise HTTPException(
#                 status_code=400,
#                 detail=result.get("error", "Failed to create system notification")
#             )
#
#         return {
#             "success": True,
#             "notification": result.get("notification")
#         }
#
#     except HTTPException:
#         raise
#     except Exception as e:
#         logger.error(f"Error creating system notification: {e}", exc_info=True)
#         raise HTTPException(
#             status_code=500,
#             detail=f"Failed to create system notification: {str(e)}"
#         )


@router.post("/organization")
async def create_organization_notification(
    request: Request,
    payload: CreateOrganizationNotificationRequest,
    current_user: AuthResult = Depends(organization_admin_required)
):
    """
    Create an organization notification.

    Organization notifications are visible to members of the specified organization.

    Authentication:
    - Requires user to be a member of the organization

    Headers:
    - Authorization: Bearer {token} (required)
    - X-Organization-ID: {organization_id} (required)

    Body:
    - notification_topic: integration or attention
    - message: Notification message (1-5000 chars)
    - notified_to: Optional target user ID (NULL = broadcast to all org members)
    - notification_url: Optional URL (max 500 chars)
    - expires_at: Optional expiration date (ISO 8601)

    Organization Notification Topics:
    - integration: Integration-related notifications
    - attention: Attention-required notifications

    Broadcasting vs. Targeted:
    - If notified_to is NULL: notification is broadcast to all org members
    - If notified_to is set: notification is only visible to that specific user

    Note: Users will NOT see notifications they created themselves.
    """
    try:
        # Get organization_id from the auth result
        organization_id = current_user.current_organization_id

        if not organization_id:
            raise HTTPException(
                status_code=400,
                detail="X-Organization-ID header is required"
            )

        # Create notification
        result = await NotificationService.create_organization_notification(
            organization_id=organization_id,
            notification_topic=payload.notification_topic,
            message=payload.message,
            notified_by=current_user.user_id,
            notified_to=payload.notified_to,
            notification_url=payload.notification_url,
            expires_at=payload.expires_at
        )

        if not result.get("success"):
            raise HTTPException(
                status_code=400,
                detail=result.get("error", "Failed to create organization notification")
            )

        return {
            "success": True,
            "notification": result.get("notification")
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error creating organization notification: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to create organization notification: {str(e)}"
        )
