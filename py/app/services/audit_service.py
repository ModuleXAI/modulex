"""
Audit Service

Provides helper functions for logging audit events across the application.

Usage:
    from app.services.audit_service import AuditService

    audit = AuditService(db)
    await audit.log_credential_created(
        organization_id=org_id,
        actor_id=user_id,
        credential_id=cred_id,
        integration_name="github",
        display_name="My GitHub Token"
    )

Author: ModuleX Team
Date: 2025-01-25
"""

import uuid
from datetime import datetime, timezone
from typing import Optional, Dict, Any
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_log import AuditLog, AuditCategory, AuditOperation


class AuditService:
    """Service for logging audit events"""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def log_mcp_event(
        self,
        *,
        organization_id: uuid.UUID,
        operation: str,
        message: str,
        actor_id: Optional[uuid.UUID] = None,
        target_id: Optional[uuid.UUID] = None,
        metadata: Optional[Dict[str, Any]] = None,
        mcp_invocation_id: Optional[uuid.UUID] = None,
        mcp_server_id: Optional[uuid.UUID] = None,
        mcp_service_principal_id: Optional[uuid.UUID] = None,
        mcp_tool_id: Optional[uuid.UUID] = None,
        mcp_key_id: Optional[uuid.UUID] = None,
        mcp_oauth_grant_id: Optional[uuid.UUID] = None,
        correlation_id: Optional[uuid.UUID] = None,
    ):
        """Log bounded MCP lifecycle or invocation attribution without secrets."""
        allowed = {
            value
            for name, value in vars(AuditOperation).items()
            if name.startswith("MCP_") and isinstance(value, str)
        }
        if operation not in allowed:
            raise ValueError("Unsupported MCP audit operation")
        await self._log(
            organization_id=organization_id,
            category=AuditCategory.MCP,
            operation=operation,
            actor_id=actor_id,
            target_id=target_id,
            message=message[:1000],
            metadata=metadata or {},
            mcp_identity={
                "mcp_invocation_id": mcp_invocation_id,
                "mcp_server_id": mcp_server_id,
                "mcp_service_principal_id": mcp_service_principal_id,
                "mcp_tool_id": mcp_tool_id,
                "mcp_key_id": mcp_key_id,
                "mcp_oauth_grant_id": mcp_oauth_grant_id,
                "correlation_id": correlation_id,
            },
        )

    async def _log(
        self,
        organization_id: uuid.UUID,
        category: str,
        operation: str,
        message: str,
        actor_id: Optional[uuid.UUID] = None,
        target_id: Optional[uuid.UUID] = None,
        metadata: Optional[Dict[str, Any]] = None,
        mcp_identity: Optional[Dict[str, Any]] = None,
    ):
        """Internal method to create an audit log entry"""
        # Preserve attribution using foreign keys. Untrusted labels, email addresses,
        # provider responses and free-form messages do not belong in the audit trail.
        operations = {value for key, value in vars(AuditOperation).items()
                      if key.isupper() and isinstance(value, str)}
        operations.update({"CREDENTIAL_UPDATED", "CREDENTIAL_TOKEN_REFRESH",
                           "CREDENTIAL_ROTATED", "CREDENTIAL_REVOKED",
                           "CREDENTIAL_ACTIVATED", "CREDENTIAL_DEACTIVATED"})
        operation = operation if operation in operations else "WORKSPACE_EVENT"
        audit_log = AuditLog(
            organization_id=organization_id,
            category=category,
            operation=operation,
            actor_id=actor_id,
            target_id=target_id,
            message=operation.replace("_", " ").capitalize(),
            audit_metadata={},
            audit_time=datetime.now(timezone.utc),
            **(mcp_identity or {}),
        )
        self.db.add(audit_log)
        # Note: Caller should commit the transaction

    # ==================== Credential Operations ====================

    async def log_credential_created(
        self,
        organization_id: uuid.UUID,
        actor_id: uuid.UUID,
        actor_email: str,
        credential_id: uuid.UUID,
        integration_name: str,
        display_name: str,
        auth_type: str
    ):
        """Log credential creation"""
        message = f"{actor_email} added credential '{display_name}' for {integration_name}"
        await self._log(
            organization_id=organization_id,
            category=AuditCategory.CREDENTIALS,
            operation=AuditOperation.CREDENTIAL_CREATED,
            actor_id=actor_id,
            target_id=credential_id,
            message=message,
            metadata={
                "integration_name": integration_name,
                "display_name": display_name,
                "auth_type": auth_type,
                "credential_id": str(credential_id)
            }
        )

    async def log_credential_deleted(
        self,
        organization_id: uuid.UUID,
        actor_id: uuid.UUID,
        actor_email: str,
        credential_id: uuid.UUID,
        integration_name: str,
        display_name: str
    ):
        """Log credential deletion"""
        message = f"{actor_email} removed credential '{display_name}' for {integration_name}"
        await self._log(
            organization_id=organization_id,
            category=AuditCategory.CREDENTIALS,
            operation=AuditOperation.CREDENTIAL_DELETED,
            actor_id=actor_id,
            target_id=credential_id,
            message=message,
            metadata={
                "integration_name": integration_name,
                "display_name": display_name,
                "credential_id": str(credential_id)
            }
        )

    async def log_credential_updated(
        self,
        organization_id: uuid.UUID,
        actor_id: uuid.UUID,
        actor_email: str,
        credential_id: uuid.UUID,
        integration_name: str,
        display_name: str
    ):
        """Log credential update"""
        message = f"{actor_email} updated credential '{display_name}' for {integration_name}"
        await self._log(
            organization_id=organization_id,
            category=AuditCategory.CREDENTIALS,
            operation=AuditOperation.CREDENTIAL_UPDATED,
            actor_id=actor_id,
            target_id=credential_id,
            message=message,
            metadata={
                "integration_name": integration_name,
                "display_name": display_name,
                "credential_id": str(credential_id)
            }
        )

    async def log_default_credential_changed(
        self,
        organization_id: uuid.UUID,
        actor_id: uuid.UUID,
        actor_email: str,
        credential_id: uuid.UUID,
        integration_name: str,
        display_name: str
    ):
        """Log default credential change"""
        message = f"{actor_email} set '{display_name}' as default credential for {integration_name}"
        await self._log(
            organization_id=organization_id,
            category=AuditCategory.CREDENTIALS,
            operation=AuditOperation.DEFAULT_CREDENTIAL_CHANGED,
            actor_id=actor_id,
            target_id=credential_id,
            message=message,
            metadata={
                "integration_name": integration_name,
                "display_name": display_name,
                "credential_id": str(credential_id)
            }
        )

    # ==================== Membership Operations ====================

    async def log_member_invited(
        self,
        organization_id: uuid.UUID,
        actor_id: uuid.UUID,
        actor_email: str,
        invitee_email: str,
        role: str,
        invite_id: Optional[uuid.UUID] = None
    ):
        """Log member invitation"""
        message = f"{actor_email} invited {invitee_email} as {role}"
        await self._log(
            organization_id=organization_id,
            category=AuditCategory.MEMBERSHIP,
            operation=AuditOperation.MEMBER_INVITED,
            actor_id=actor_id,
            message=message,
            metadata={
                "invitee_email": invitee_email,
                "role": role,
                "invite_id": str(invite_id) if invite_id else None
            }
        )

    async def log_invite_cancelled(
        self,
        organization_id: uuid.UUID,
        actor_id: uuid.UUID,
        actor_email: str,
        invitee_email: str
    ):
        """Log invitation cancellation"""
        message = f"{actor_email} cancelled invitation for {invitee_email}"
        await self._log(
            organization_id=organization_id,
            category=AuditCategory.MEMBERSHIP,
            operation=AuditOperation.INVITE_CANCELLED,
            actor_id=actor_id,
            message=message,
            metadata={"invitee_email": invitee_email}
        )

    async def log_invite_resent(
        self,
        organization_id: uuid.UUID,
        actor_id: uuid.UUID,
        actor_email: str,
        invitee_email: str
    ):
        """Log invitation resent"""
        message = f"{actor_email} resent invitation to {invitee_email}"
        await self._log(
            organization_id=organization_id,
            category=AuditCategory.MEMBERSHIP,
            operation=AuditOperation.INVITE_RESENT,
            actor_id=actor_id,
            message=message,
            metadata={"invitee_email": invitee_email}
        )

    async def log_invite_accepted(
        self,
        organization_id: uuid.UUID,
        user_id: uuid.UUID,
        user_email: str
    ):
        """Log invitation acceptance"""
        message = f"{user_email} accepted organization invitation"
        await self._log(
            organization_id=organization_id,
            category=AuditCategory.MEMBERSHIP,
            operation=AuditOperation.INVITE_ACCEPTED,
            actor_id=user_id,
            target_id=user_id,
            message=message,
            metadata={"user_email": user_email}
        )

    async def log_invite_rejected(
        self,
        organization_id: uuid.UUID,
        user_id: uuid.UUID,
        user_email: str
    ):
        """Log invitation rejection"""
        message = f"{user_email} rejected organization invitation"
        await self._log(
            organization_id=organization_id,
            category=AuditCategory.MEMBERSHIP,
            operation=AuditOperation.INVITE_REJECTED,
            actor_id=user_id,
            target_id=user_id,
            message=message,
            metadata={"user_email": user_email}
        )

    async def log_member_promoted(
        self,
        organization_id: uuid.UUID,
        actor_id: uuid.UUID,
        actor_email: str,
        target_user_id: uuid.UUID,
        target_user_email: str
    ):
        """Log member promotion to admin"""
        message = f"{actor_email} promoted {target_user_email} to Admin"
        await self._log(
            organization_id=organization_id,
            category=AuditCategory.MEMBERSHIP,
            operation=AuditOperation.MEMBER_PROMOTED,
            actor_id=actor_id,
            target_id=target_user_id,
            message=message,
            metadata={
                "target_user_email": target_user_email,
                "new_role": "admin"
            }
        )

    async def log_member_demoted(
        self,
        organization_id: uuid.UUID,
        actor_id: uuid.UUID,
        actor_email: str,
        target_user_id: uuid.UUID,
        target_user_email: str
    ):
        """Log member demotion to regular member"""
        message = f"{actor_email} changed {target_user_email} role to Member"
        await self._log(
            organization_id=organization_id,
            category=AuditCategory.MEMBERSHIP,
            operation=AuditOperation.MEMBER_DEMOTED,
            actor_id=actor_id,
            target_id=target_user_id,
            message=message,
            metadata={
                "target_user_email": target_user_email,
                "new_role": "member"
            }
        )

    async def log_member_removed(
        self,
        organization_id: uuid.UUID,
        actor_id: uuid.UUID,
        actor_email: str,
        target_user_id: uuid.UUID,
        target_user_email: str
    ):
        """Log member removal from organization"""
        message = f"{actor_email} removed {target_user_email} from organization"
        await self._log(
            organization_id=organization_id,
            category=AuditCategory.MEMBERSHIP,
            operation=AuditOperation.MEMBER_REMOVED,
            actor_id=actor_id,
            target_id=target_user_id,
            message=message,
            metadata={"target_user_email": target_user_email}
        )

    # ==================== Organization Operations ====================

    async def log_org_name_changed(
        self,
        organization_id: uuid.UUID,
        actor_id: uuid.UUID,
        actor_email: str,
        old_name: str,
        new_name: str
    ):
        """Log organization name change"""
        message = f"{actor_email} changed organization name from '{old_name}' to '{new_name}'"
        await self._log(
            organization_id=organization_id,
            category=AuditCategory.ORGANIZATION,
            operation=AuditOperation.ORG_NAME_CHANGED,
            actor_id=actor_id,
            message=message,
            metadata={
                "old_name": old_name,
                "new_name": new_name
            }
        )
