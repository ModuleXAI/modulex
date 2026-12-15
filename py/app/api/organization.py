"""
Organization Management API Endpoints
"""
from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Path,
    Request,
)
from pydantic import EmailStr, BaseModel, Field
from typing import Optional, Dict, Any
import logging
from datetime import datetime

from ..core.auth import (
    organization_admin_required,
    organization_member_management_required,
    instance_admin_required,
    AuthResult
)
from ..services.organization_service import (
    OrganizationService,
)
# SystemEventType, LogLevel removed - deprecated logging system
from ..core.database import AsyncSessionLocal
from ..models.organization import OrganizationInvitation

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/organizations", tags=["Organization Management"])


# Request/Response Models
class InviteUserToOrganizationRequest(BaseModel):
    """Request model for inviting a user to an organization"""
    invited_email: EmailStr
    # Reject 'member' at the schema edge (mirrors UpdateUserRoleRequest); invites
    # are admin-only now that the 'member' role is retired.
    role: Optional[str] = Field(default="admin", pattern="^admin$")
    invitation_message: Optional[str] = None


class UpdateUserRoleRequest(BaseModel):
    """Request model for updating a user's role in an organization"""
    role: str = Field(
        ...,
        pattern="^admin$",
        description="Role must be 'admin'. Owner cannot be assigned here; the 'member' role is retired."
    )


class CreateOrganizationRequest(BaseModel):
    """Request model for creating a new organization"""
    name: str = Field(
        ...,
        min_length=2,
        max_length=40,
        description="Organization display name"
    )
    slug: Optional[str] = Field(
        None,
        min_length=2,
        max_length=50,
        pattern="^[a-z0-9]+(-[a-z0-9]+)*$",
        description="URL-friendly identifier. If not provided, will be generated from name."
    )


class CreateOrganizationResponse(BaseModel):
    """Response model for organization creation"""
    success: bool
    message: str
    organization: Optional[Dict[str, Any]] = None


@router.post("", response_model=CreateOrganizationResponse)
async def create_organization(
    request: CreateOrganizationRequest,
    user: AuthResult = Depends(instance_admin_required)
):
    """Create a new organization.

    The authenticated user will become the owner of the new organization.

    Headers:
        Authorization: Bearer token (required)

    Returns:
        Organization details including id, name, slug, and domain.
    """
    try:
        # Generate slug from name if not provided
        if request.slug:
            slug = request.slug
        else:
            slug = OrganizationService._slugify_name(request.name)

        # Ensure slug is unique
        slug = await OrganizationService._ensure_unique_slug(slug)

        from ..models.user import User
        from sqlalchemy import select
        import uuid as uuid_module
        from ..services.organization_seeding_service import (
            seed_new_organization_defaults,
        )

        # Create the org, owner membership, and default-asset seeding in ONE
        # atomic transaction on a single connection. (Previously two
        # self-committing calls — a crash between them left an ownerless org.)
        async with AsyncSessionLocal() as db:
            user_result = await db.execute(
                select(User.email).where(User.id == uuid_module.UUID(user.user_id))
            )
            user_row = user_result.first()
            user_email = user_row.email if user_row else None

            new_org = await OrganizationService.create_organization(
                slug=slug,
                name=request.name,
                # domain intentionally left NULL at creation. The custom-domain
                # feature (users registering their own domain to route API
                # requests through it) isn't built yet; a domain is never
                # auto-generated. It will be set later via update_organization.
                is_default=False,
                org_settings={},
                owner_user_id=user.user_id,
                owner_email=user_email,
                db=db,
            )

            await OrganizationService.add_user_to_organization(
                user_id=user.user_id,
                organization_id=str(new_org.id),
                role="owner",
                skip_limit_check=True,  # Owner always allowed
                db=db,
            )

            # Seed default workflow (best-effort,
            # savepoint-isolated — never aborts org creation).
            await seed_new_organization_defaults(
                db,
                organization_id=str(new_org.id),
                owner_user_id=user.user_id,
                owner_email=user_email,
            )

            # Snapshot response fields while the instance is live (seeding already
            # flushed, so created_at is populated) before committing.
            org_payload = {
                "id": str(new_org.id),
                "name": new_org.name,
                "slug": new_org.slug,
                "domain": new_org.domain,
                "is_active": new_org.is_active,
                "created_at": new_org.created_at.isoformat() if new_org.created_at else None,
            }

            await db.commit()

        logger.info(f"Organization '{org_payload['name']}' created by user {user.user_id}")

        return CreateOrganizationResponse(
            success=True,
            message=f"Organization '{org_payload['name']}' created successfully",
            organization=org_payload,
        )

    except HTTPException:
        raise
    except ValueError as e:
        # Handle duplicate slug or other validation errors
        raise HTTPException(
            status_code=400,
            detail=str(e)
        )
    except Exception as e:
        logger.error(f"Error creating organization: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to create organization: {str(e)}"
        )


@router.get("/llms")
async def list_llms_catalog(
    request: Request,
    user: AuthResult = Depends(organization_admin_required),
):
    """Return LLMs from integration_catalog table with credential status for the organization.

    Returns active LLMs (with default credentials) and inactive LLMs (without credentials).
    Requires user to be a member of the organization.

    Headers:
        X-Organization-ID: Organization ID (required)
        Authorization: Bearer token (required)

    Caching:
        - LLM catalog (providers): Redis cache with 10 min TTL
        - Organization credentials: Redis cache with 5 min TTL
    """
    try:
        from ..core.database import AsyncSessionLocal
        from ..models.integration import IntegrationCatalog
        from ..models.credential import OrganizationIntegrationCredential as OrganizationToolCredential
        from ..core.redis_client import redis_client
        from sqlalchemy import select, and_

        # Get organization_id from header (auth middleware already verified membership)
        organization_id = request.headers.get("X-Organization-ID")

        if not organization_id:
            raise HTTPException(
                status_code=400,
                detail="X-Organization-ID header is required"
            )

        # Step 1: Get LLM providers (try cache first)
        cached_providers = await redis_client.get_llm_catalog_cache()

        if cached_providers is not None:
            # Use cached providers
            providers_data = cached_providers
        else:
            # Fetch from DB and cache
            async with AsyncSessionLocal() as db:
                providers_result = await db.execute(
                    select(IntegrationCatalog).where(
                        and_(
                            IntegrationCatalog.integration_type == 'llm_provider',
                            IntegrationCatalog.status == 'active'
                        )
                    )
                )
                providers = providers_result.scalars().all()

                # Convert to cacheable format
                providers_data = [
                    {
                        "name": p.name,
                        "display_name": p.display_name,
                        "models": p.models or []
                    }
                    for p in providers
                ]

                # Cache (uses default TTL from redis_client)
                await redis_client.set_llm_catalog_cache(providers_data)

        if not providers_data:
            return {
                "success": True,
                "total": 0,
                "active_llm_total": 0,
                "inactive_llm_total": 0,
                "active_llms": [],
                "inactive_llms": []
            }

        # Step 2: Get organization credentials (try cache first)
        cached_credentials = await redis_client.get_org_credentials_cache(organization_id)

        if cached_credentials is not None:
            credential_map = cached_credentials
        else:
            # Fetch from DB and cache
            async with AsyncSessionLocal() as db:
                credentials_result = await db.execute(
                    select(
                        OrganizationToolCredential.integration_name,
                        OrganizationToolCredential.display_name
                    ).where(
                        and_(
                            OrganizationToolCredential.organization_id == organization_id,
                            OrganizationToolCredential.is_default == True,
                            OrganizationToolCredential.is_valid == True
                        )
                    )
                )

                credential_map = {}
                for integration_name, display_name in credentials_result.fetchall():
                    credential_map[integration_name] = display_name

                # Cache (uses default TTL, actively invalidated on credential changes)
                await redis_client.set_org_credentials_cache(organization_id, credential_map)

        # Step 3: Process providers and categorize models
        active_llms = []
        inactive_llms = []

        for provider in providers_data:
            provider_name = provider["name"]
            provider_display_name = provider["display_name"]
            models = provider["models"]

            has_credential = provider_name in credential_map

            if has_credential:
                credential_display_name = credential_map[provider_name]
                for model in models:
                    if isinstance(model, dict):
                        enhanced_model = {**model}
                        enhanced_model['integration_name'] = provider_name
                        enhanced_model['integration_display_name'] = provider_display_name
                        enhanced_model['default_credential_display_name'] = credential_display_name
                        active_llms.append(enhanced_model)
            else:
                for model in models:
                    if isinstance(model, dict):
                        enhanced_model = {**model}
                        enhanced_model['integration_name'] = provider_name
                        enhanced_model['integration_display_name'] = provider_display_name
                        inactive_llms.append(enhanced_model)

        total = len(active_llms) + len(inactive_llms)

        return {
            "success": True,
            "total": total,
            "active_llm_total": len(active_llms),
            "inactive_llm_total": len(inactive_llms),
            "active_llms": active_llms,
            "inactive_llms": inactive_llms
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error loading llms catalog: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to load llms catalog")



@router.delete("/{organization_id}/users/{user_id}")
async def remove_user_from_organization(
    request: Request,
    organization_id: str = Path(..., description="Organization ID"),
    user_id: str = Path(..., description="User ID"),
    user: AuthResult = Depends(organization_member_management_required)
):
    """Remove a user from an organization - OWNER ONLY (member management)"""
    try:
        # Verify path organization_id matches the one from header (already validated by auth)
        if organization_id != user.current_organization_id:
            raise HTTPException(
                status_code=400,
                detail="Organization ID in path must match X-Organization-ID header"
            )

        # Verify organization exists
        org = await OrganizationService.get_organization_by_id(organization_id)
        if not org:
            raise HTTPException(
                status_code=404,
                detail=f"Organization with ID {organization_id} not found"
            )

        # Check if target user is a member of this organization
        target_role = await OrganizationService.get_user_organization_role(
            user_id, organization_id
        )

        if not target_role:
            raise HTTPException(
                status_code=400,
                detail="User is not a member of this organization"
            )

        # Prevent removing owners
        if target_role == "owner":
            raise HTTPException(
                status_code=400,
                detail="Owners cannot be removed from the organization"
            )

        # Remove user from organization
        remove_success = await OrganizationService.remove_user_from_organization(
            user_id=user_id,
            organization_id=organization_id
        )

        if not remove_success:
            raise HTTPException(
                status_code=400,
                detail="Failed to remove user from organization"
            )

        # Audit log for member removal
        try:
            async with AsyncSessionLocal() as db:
                from ..services.audit_service import AuditService
                from ..models.user import User
                from sqlalchemy import select
                import uuid as uuid_module

                # Get actor email
                actor_result = await db.execute(
                    select(User.email).where(User.id == uuid_module.UUID(user.user_id))
                )
                actor_row = actor_result.first()
                actor_email = actor_row.email if actor_row else "Unknown"

                # Get target user email
                target_result = await db.execute(
                    select(User.email).where(User.id == uuid_module.UUID(user_id))
                )
                target_row = target_result.first()
                target_email = target_row.email if target_row else "Unknown"

                audit = AuditService(db)
                await audit.log_member_removed(
                    organization_id=uuid_module.UUID(organization_id),
                    actor_id=uuid_module.UUID(user.user_id),
                    actor_email=actor_email,
                    target_user_id=uuid_module.UUID(user_id),
                    target_user_email=target_email
                )
                await db.commit()
        except Exception as audit_error:
            logger.warning(f"Failed to log audit event for member removal: {audit_error}")

        return {
            "success": True,
            "message": f"User removed from organization '{org.name}' successfully"
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error removing user from organization {organization_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to remove user from organization: {str(e)}")


# Organization Invitation Endpoints

@router.post("/invite")
async def invite_user_to_organization(
    request: InviteUserToOrganizationRequest,
    user: AuthResult = Depends(organization_member_management_required)
):
    """Invite a user to an organization - OWNER ONLY (member management)"""
    try:
        # Organization ID comes from X-Organization-ID header (validated by auth)
        organization_id = user.current_organization_id
        result = await OrganizationService.invite_user_to_organization(
            organization_id=str(organization_id),
            invited_email=str(request.invited_email).lower(),
            invited_by_user_id=user.user_id,
            role=request.role,
            invitation_message=request.invitation_message,
        )

        if not result.get("success", False):
            raise HTTPException(
                status_code=400,
                detail=result.get("error", "Failed to invite user")
            )

        # Audit log for member invitation
        try:
            from ..core.database import AsyncSessionLocal
            from ..services.audit_service import AuditService
            from ..models.user import User
            from sqlalchemy import select
            import uuid as uuid_module

            async with AsyncSessionLocal() as db:
                # Get inviter email
                user_result = await db.execute(
                    select(User.email).where(User.id == uuid_module.UUID(user.user_id))
                )
                user_row = user_result.first()
                user_email = user_row.email if user_row else "Unknown"

                audit = AuditService(db)
                await audit.log_member_invited(
                    organization_id=uuid_module.UUID(organization_id),
                    actor_id=uuid_module.UUID(user.user_id),
                    actor_email=user_email,
                    invitee_email=request.invited_email,
                    role=request.role,
                    invite_id=result.get("invitation", {}).get("id")
                )
                await db.commit()
        except Exception as audit_error:
            # Don't fail the main operation if audit logging fails
            logger.warning(f"Failed to log audit event for invitation: {audit_error}")

        return result

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error inviting user to organization {organization_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to invite user: {str(e)}")


# User Invitation Endpoints

@router.post("/invitations/{invitation_id}/cancel")
async def cancel_invitation(
    request: Request,
    invitation_id: str = Path(..., description="Invitation ID"),
    user: AuthResult = Depends(organization_member_management_required),
):
    """Cancel a pending organization invitation - OWNER ONLY (member management)."""
    try:
        # Organization ID comes from X-Organization-ID header (validated by auth)
        organization_id = user.current_organization_id
        invitee_email = None
        async with AsyncSessionLocal() as db:
            from sqlalchemy import select
            result = await db.execute(
                select(OrganizationInvitation).where(
                    OrganizationInvitation.id == invitation_id
                )
            )
            invitation = result.scalar_one_or_none()
            if not invitation:
                raise HTTPException(status_code=404, detail="Invitation not found")
            if str(invitation.organization_id) != str(organization_id):
                raise HTTPException(status_code=403, detail="Organization mismatch")
            if invitation.status == "canceled":
                return {
                    "success": True,
                    "message": "Invitation already canceled",
                }
            if invitation.status != "pending":
                raise HTTPException(
                    status_code=400,
                    detail=f"Only pending invitations can be canceled (status: {invitation.status})",
                )

            # Store invitee email before canceling
            invitee_email = invitation.invited_email

            invitation.status = "canceled"
            invitation.canceled_at = datetime.utcnow()
            await db.commit()

        # Audit log for invitation cancellation
        try:
            async with AsyncSessionLocal() as db:
                from ..services.audit_service import AuditService
                from ..models.user import User
                from sqlalchemy import select

                # Get actor email
                user_result = await db.execute(
                    select(User.email).where(User.id == uuid_module.UUID(user.user_id))
                )
                user_row = user_result.first()
                user_email = user_row.email if user_row else "Unknown"

                audit = AuditService(db)
                await audit.log_invite_cancelled(
                    organization_id=uuid_module.UUID(organization_id),
                    actor_id=uuid_module.UUID(user.user_id),
                    actor_email=user_email,
                    invitee_email=invitee_email
                )
                await db.commit()
        except Exception as audit_error:
            logger.warning(f"Failed to log audit event for invitation cancellation: {audit_error}")

        return {"success": True, "message": "Invitation canceled successfully"}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error canceling invitation {invitation_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to cancel invitation: {str(e)}")


@router.post("/invitations/{invitation_id}/reinvite")
async def reinvite_invitation(
    invitation_id: str = Path(..., description="Invitation ID"),
    user: AuthResult = Depends(organization_member_management_required),
):
    """Cancel an invitation and create a new one - OWNER ONLY (member management)."""
    try:
        # Organization ID comes from X-Organization-ID header (validated by auth)
        organization_id = user.current_organization_id
        # Load original invitation
        async with AsyncSessionLocal() as db:
            from sqlalchemy import select
            result = await db.execute(
                select(OrganizationInvitation).where(
                    OrganizationInvitation.id == invitation_id
                )
            )
            invitation = result.scalar_one_or_none()
            if not invitation:
                raise HTTPException(status_code=404, detail="Invitation not found")
            if str(invitation.organization_id) != str(organization_id):
                raise HTTPException(status_code=403, detail="Organization mismatch")

            # Cancel if still pending
            if invitation.status == "pending":
                invitation.status = "canceled"
                invitation.canceled_at = datetime.utcnow()
                await db.commit()

            original_email = invitation.invited_email
            original_role = invitation.role
            original_message = invitation.invitation_message

        # Create a new invitation with same details
        result = await OrganizationService.invite_user_to_organization(
            organization_id=str(organization_id),
            invited_email=original_email,
            invited_by_user_id=user.user_id,
            role=original_role,
            invitation_message=original_message,
        )

        if not result.get("success", False):
            raise HTTPException(status_code=400, detail=result.get("error", "Failed to re-invite user"))

        # Audit log for invitation resent
        try:
            async with AsyncSessionLocal() as db:
                from ..services.audit_service import AuditService
                from ..models.user import User
                from sqlalchemy import select

                # Get actor email
                user_result = await db.execute(
                    select(User.email).where(User.id == uuid_module.UUID(user.user_id))
                )
                user_row = user_result.first()
                user_email = user_row.email if user_row else "Unknown"

                audit = AuditService(db)
                await audit.log_invite_resent(
                    organization_id=uuid_module.UUID(organization_id),
                    actor_id=uuid_module.UUID(user.user_id),
                    actor_email=user_email,
                    invitee_email=original_email
                )
                await db.commit()
        except Exception as audit_error:
            logger.warning(f"Failed to log audit event for invitation resent: {audit_error}")

        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error re-inviting for invitation {invitation_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to re-invite: {str(e)}")


@router.put("/{organization_id}/users/{user_id}/role", dependencies=[Depends(instance_admin_required)])
async def update_user_organization_role(
    req: Request,
    request: UpdateUserRoleRequest,
    organization_id: str = Path(..., description="Organization ID"),
    user_id: str = Path(..., description="User ID to update"),
    user: AuthResult = Depends(organization_admin_required)
):
    """Update a user's role in an organization (member/admin only) - requires admin or owner role"""
    try:
        # Verify path organization_id matches the one from header (already validated by auth)
        if organization_id != user.current_organization_id:
            raise HTTPException(
                status_code=400,
                detail="Organization ID in path must match X-Organization-ID header"
            )

        # Role is already verified by organization_admin_required (admin or owner)
        # For non-SUPER_ADMIN users, check organization membership and role
        if user.role != "SUPER_ADMIN":
            user_org_role = await OrganizationService.get_user_organization_role(
                user.user_id, organization_id
            )

            if not user_org_role or user_org_role not in ["owner", "admin"]:
                raise HTTPException(
                    status_code=403,
                    detail="Access denied. You must be an owner or admin of this organization."
                )

        # Prevent anyone from getting owner role through this endpoint
        if request.role == "owner":
            raise HTTPException(
                status_code=400,
                detail="Owner role cannot be assigned through this endpoint. Owner role is only assigned during organization creation."
            )

        # Prevent users from changing their own role
        if user_id == user.user_id:
            raise HTTPException(
                status_code=400,
                detail="You cannot change your own role."
            )

        # Get current user's role to check hierarchy
        current_member_role = await OrganizationService.get_user_organization_role(
            user_id, organization_id
        )

        if not current_member_role:
            raise HTTPException(
                status_code=404,
                detail="User is not a member of this organization."
            )

        # Prevent changing owner role - owners cannot be demoted through this endpoint
        if current_member_role == "owner":
            raise HTTPException(
                status_code=400,
                detail="Owner role cannot be changed through this endpoint. Owners cannot be demoted."
            )

        # Role hierarchy validation: owners can change any role, admins can only change member roles
        if user.role != "SUPER_ADMIN":
            user_org_role = await OrganizationService.get_user_organization_role(
                user.user_id, organization_id
            )

            if user_org_role == "admin":
                if current_member_role == "admin":
                    raise HTTPException(
                        status_code=403,
                        detail="Admin users can only change member roles, not other admin roles."
                    )

        # Verify organization exists
        org = await OrganizationService.get_organization_by_id(organization_id)
        if not org:
            raise HTTPException(
                status_code=404,
                detail=f"Organization with ID {organization_id} not found"
            )

        # Update the user's role
        success = await OrganizationService.update_user_organization_role(
            user_id=user_id,
            organization_id=organization_id,
            new_role=request.role,
            updated_by=user.user_id
        )

        if not success:
            raise HTTPException(
                status_code=400,
                detail="Failed to update user role."
            )

        # Audit log for role change (promoted or demoted)
        try:
            async with AsyncSessionLocal() as db:
                from ..services.audit_service import AuditService
                from ..models.user import User
                from sqlalchemy import select

                # Get actor email
                actor_result = await db.execute(
                    select(User.email).where(User.id == uuid_module.UUID(user.user_id))
                )
                actor_row = actor_result.first()
                actor_email = actor_row.email if actor_row else "Unknown"

                # Get target user email
                target_result = await db.execute(
                    select(User.email).where(User.id == uuid_module.UUID(user_id))
                )
                target_row = target_result.first()
                target_email = target_row.email if target_row else "Unknown"

                audit = AuditService(db)

                # Determine if it's a promotion or demotion
                if request.role == "admin":
                    await audit.log_member_promoted(
                        organization_id=uuid_module.UUID(organization_id),
                        actor_id=uuid_module.UUID(user.user_id),
                        actor_email=actor_email,
                        target_user_id=uuid_module.UUID(user_id),
                        target_user_email=target_email
                    )
                # 'member' demote removed — UpdateUserRoleRequest only accepts 'admin'.

                await db.commit()
        except Exception as audit_error:
            logger.warning(f"Failed to log audit event for role change: {audit_error}")

        return {
            "success": True,
            "message": f"User role updated to '{request.role}' successfully",
            "user_id": user_id,
            "organization_id": organization_id,
            "new_role": request.role
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating user organization role: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to update user role: {str(e)}")


# ==================== Organization Settings (org.settings JSONB) ====================
# Per-org preferences stored in organizations.settings:
#   - llm_model_visibility[integration_name]: [{id, display_name?}] — which models
#     show in the dropdown for that integration. Absent => FE falls back to the
#     catalog default. Empty list on PUT => reset to default (key removed).
#   - composer_llm: {integration_name, provider_id, model_id, credential_id?} — the
#     org's default LLM for composer (replaces the old FE cookie).
from typing import List  # noqa: E402  (local import to keep the diff self-contained)


class LLMModelEntry(BaseModel):
    """A single visible model in an integration's dropdown."""
    id: str = Field(..., description="Model id / OpenRouter slug used at runtime")
    display_name: Optional[str] = Field(None, description="Label shown in the dropdown")


class SetModelVisibilityRequest(BaseModel):
    """Full desired visible set for one integration. Empty `models` resets to default."""
    integration_name: str = Field(..., description="e.g. 'openrouter', 'openai'")
    models: List[LLMModelEntry] = Field(default_factory=list)


class ComposerLLMRequest(BaseModel):
    """The org's default composer LLM selection."""
    integration_name: str
    provider_id: str
    model_id: str
    credential_id: Optional[str] = None


@router.get("/settings")
async def get_organization_settings(
    user: AuthResult = Depends(organization_admin_required),
):
    """Return the per-org preference settings any member needs to render UI."""
    settings = await OrganizationService.get_organization_settings(user.organization_id)
    return {
        "llm_model_visibility": settings.get("llm_model_visibility", {}),
        "composer_llm": settings.get("composer_llm"),
    }


@router.put("/settings/llm-model-visibility")
async def set_llm_model_visibility(
    request: SetModelVisibilityRequest,
    user: AuthResult = Depends(organization_admin_required),
):
    """Set which models are visible in the dropdown for one integration (admin/owner).

    The FE sends the FULL desired visible list (it starts from the effective list —
    default or stored — and applies the user's add/remove), so the first write
    naturally materializes `default + selection`. An empty list resets to default.
    """
    org_id = user.organization_id
    settings = await OrganizationService.get_organization_settings(org_id)
    visibility = dict(settings.get("llm_model_visibility") or {})

    if request.models:
        visibility[request.integration_name] = [
            m.model_dump(exclude_none=True) for m in request.models
        ]
    else:
        visibility.pop(request.integration_name, None)  # reset to catalog default

    new_settings = await OrganizationService.update_organization_settings(
        org_id, {"llm_model_visibility": visibility}
    )
    if new_settings is None:
        raise HTTPException(status_code=404, detail="Organization not found")
    return {"llm_model_visibility": new_settings.get("llm_model_visibility", {})}


@router.put("/settings/composer-llm")
async def set_composer_llm(
    request: ComposerLLMRequest,
    user: AuthResult = Depends(organization_admin_required),
):
    """Persist the org's default composer LLM (replaces the old FE cookie). Composer
    requests that omit `llm` fall back to this value."""
    new_settings = await OrganizationService.update_organization_settings(
        user.organization_id, {"composer_llm": request.model_dump(exclude_none=True)}
    )
    if new_settings is None:
        raise HTTPException(status_code=404, detail="Organization not found")
    return {"composer_llm": new_settings.get("composer_llm")}
