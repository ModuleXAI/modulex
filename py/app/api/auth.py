"""
Authentication API Endpoints
"""
import asyncio
import hashlib
import json
import logging
import time
from typing import Any, Optional

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Path,
    Query,
    Request,
    Response,
)
from fastapi.responses import JSONResponse

from ..core.auth import AuthResult, organization_membership_required, user_auth_required
from ..core.database import AsyncSessionLocal

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["Authentication"])

@router.get("/me")
async def get_current_user_info(
    current_user: AuthResult = Depends(user_auth_required)
):
    """Get current user information from JWT token.

    Includes the per-user first-run `onboarding` object so the FE decides
    onboarding eligibility from this initial authenticated bootstrap — before
    the app shell paints — without a separate client-side status fetch (which
    would reintroduce the app-before-onboarding flash). `get_bootstrap` is
    fail-open: any error resolves to `should_show: False`, so onboarding
    eligibility can never break the session bootstrap.
    """
    from ..services.onboarding_service import OnboardingService

    return {
        "id": current_user.user_id,
        "email": current_user.email,
        "username": current_user.username,
        "role": current_user.role,
        "is_active": current_user.is_active,
        "organization_ids": current_user.organization_ids,
        "primary_organization_id": current_user.primary_organization_id,
        "onboarding": await OnboardingService.get_bootstrap(current_user.user_id),
    }


@router.get("/me/organizations")
async def get_current_user_organizations(
    current_user: AuthResult = Depends(user_auth_required),
    role: Optional[str] = Query(
        None,
        description="Filter by role: member, admin, owner. "
                   "If not provided, returns admin and owner roles."
    )
):
    """Get current user's organizations with detailed information.

    Also carries the per-user first-run `onboarding` object (identical to the
    one on `GET /auth/me` and `GET /onboarding/state`). This is the endpoint the
    FE server-side bootstrap (`getOrEnsureOrganization()`) reads, so embedding
    onboarding here lets the FE decide eligibility before the app shell paints —
    no separate client fetch, no app-before-onboarding flash. `get_bootstrap`
    is fail-open (any error → `should_show: False`), so it can never break org
    resolution.
    """
    try:
        from ..services.organization_service import OrganizationService
        from ..services.onboarding_service import OnboardingService

        organizations = await OrganizationService.get_user_organizations(
            current_user.user_id,
            role_filter=role
        )

        return {
            "success": True,
            "user_id": current_user.user_id,
            "organizations": organizations,
            "total": len(organizations),
            "onboarding": await OnboardingService.get_bootstrap(current_user.user_id),
        }

    except Exception as e:
        logger.error(f"Error getting user organizations: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to get user organizations: {str(e)}"
        )


def _bootstrap_etag(body: dict[str, Any]) -> str:
    """Strong content-hash ETag over the canonical JSON of the response body.

    Content-based rather than timestamp-based on purpose:
    ``organization_members`` has no ``updated_at`` column, so a
    max-updated_at validator would need a migration — while a content hash
    needs no schema change and can never miss a change (org rename, role
    change, onboarding step: any of them alters the bytes).
    """
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)
    return f'"{hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]}"'


def _if_none_match_matches(header_value: str | None, etag: str) -> bool:
    """RFC 9110 §13.1.2 If-None-Match check against our strong ETag.

    Handles the ``*`` wildcard, comma-separated candidate lists, and tolerates
    ``W/`` weak prefixes (If-None-Match uses weak comparison, so a ``W/``-
    prefixed copy of our validator still matches).
    """
    if not header_value:
        return False
    if header_value.strip() == "*":
        return True
    for candidate in header_value.split(","):
        candidate = candidate.strip()
        if candidate.startswith("W/"):
            candidate = candidate[2:]
        if candidate == etag:
            return True
    return False


async def _ensure_default_org_fallback(current_user: AuthResult) -> list[dict[str, Any]]:
    """Create a workspace under a user row lock when all memberships have ended."""
    import uuid as uuid_module

    from sqlalchemy import select

    from ..core.redis_client import redis_client
    from ..models.user import User
    from ..services.organization_service import OrganizationService

    try:
        async with AsyncSessionLocal() as db:
            locked = await db.execute(
                select(User)
                .where(User.id == uuid_module.UUID(current_user.user_id))
                .with_for_update()
            )
            user = locked.scalar_one_or_none()
            if user is None:
                return []
            created = await OrganizationService.ensure_default_org_for_user(
                db, user=user
            )
            await db.commit()

        if created is not None:
            logger.info(
                f"✅ Bootstrap auto-created default org '{created.name}' "
                f"({created.id}) for user {current_user.user_id}"
            )
        # Drop the user-orgs cache AFTER commit (add_user_to_organization already
        # dropped it pre-commit, but a concurrent reader could have refilled it
        # with the stale empty list in between), then rebuild from the DB so the
        # returned items are byte-identical to the normal read path.
        await redis_client.delete_user_organizations_cache(current_user.user_id)
        return await OrganizationService.get_user_organizations(current_user.user_id)
    except Exception as exc:
        logger.error(
            f"[bootstrap] default-org fallback failed for user "
            f"{current_user.user_id}: {exc}",
            exc_info=True,
        )
        return []


@router.get("/bootstrap")
async def get_auth_bootstrap(
    request: Request,
    current_user: AuthResult = Depends(user_auth_required),
):
    """Single-roundtrip authenticated cold-load bootstrap (2026-07-18 FE brief).

    Returns ``{user, organizations, onboarding}`` in one response so the FE's
    SSR critical path makes exactly one backend call:

    - ``organizations``: same items + same default role filter as
      ``GET /auth/me/organizations`` (which stays untouched — this endpoint is
      additive); rides the Redis-cached org-list path.
    - ``onboarding``: identical object to ``GET /auth/me`` (fail-open).
    - Zero-org users get their default workspace auto-created (rare: JIT
      provisioning already does this for every user created since it shipped).
    - Concurrency: org list + onboarding are fetched with ``asyncio.gather``
      (separate sessions — an AsyncSession must never be shared across tasks).
    - Caching: strong content-hash ``ETag`` + ``If-None-Match`` → ``304`` so
      the FE can revalidate instead of refetching; ``Cache-Control: private,
      no-cache`` (cache, but always revalidate).
    - ``Server-Timing: bootstrap;dur=<ms>`` carries the server-side latency
      (budget: <150ms warm) so the number stays observable in every env.
    """
    started = time.perf_counter()
    try:
        from ..services.onboarding_service import OnboardingService
        from ..services.organization_service import OrganizationService

        organizations, onboarding = await asyncio.gather(
            OrganizationService.get_user_organizations(current_user.user_id),
            OnboardingService.get_bootstrap(current_user.user_id),
        )

        if not organizations:
            organizations = await _ensure_default_org_fallback(current_user)

        body = {
            "user": {
                "id": current_user.user_id,
                "email": current_user.email,
                "username": current_user.username,
                "role": current_user.role,
            },
            "organizations": organizations,
            "onboarding": onboarding,
        }

        etag = _bootstrap_etag(body)
        duration_ms = (time.perf_counter() - started) * 1000.0
        headers = {
            "ETag": etag,
            "Cache-Control": "private, no-cache",
            "Server-Timing": f"bootstrap;dur={duration_ms:.1f}",
        }

        if _if_none_match_matches(request.headers.get("if-none-match"), etag):
            return Response(status_code=304, headers=headers)
        return JSONResponse(content=body, headers=headers)

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error building auth bootstrap: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to build auth bootstrap: {str(e)}"
        ) from e


# User Invitation Endpoints (Organization-Independent)

@router.get("/invitations/my")
async def get_my_invitations(
    current_user: AuthResult = Depends(user_auth_required)
):
    """
    Get current user's pending invitations across ALL organizations

    Returns only pending (non-expired) invitations with the following rules:
    - Only pending status invitations
    - One invitation per organization (latest pending)
    - Excludes organizations where user is already a member
    - Organization-independent query (not bound to X-Organization-ID header)

    Returns:
        - List of pending invitations with organization details
        - Total count of invitations
    """
    try:
        from ..services.organization_service import OrganizationService

        result = await OrganizationService.get_user_all_pending_invitations_optimized(
            user_id=current_user.user_id,
            user_email=current_user.email
        )

        if not result.get("success", False):
            raise HTTPException(
                status_code=500,
                detail=result.get("error", "Failed to get invitations")
            )

        return result

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting user invitations: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to get user invitations: {str(e)}"
        )


@router.post("/invitations/{invitation_id}/accept")
async def accept_invitation(
    invitation_id: str = Path(..., description="Invitation ID"),
    current_user: AuthResult = Depends(user_auth_required)
):
    """
    Accept an organization invitation

    Security:
    - Only the invited user (email match) can accept
    - Validates invitation is still pending and not expired
    - Checks if user is already a member
    - Enforces the operator's workspace membership limit

    Returns:
        - Success status
        - Organization details if accepted
        - Error message if failed
    """
    try:
        from ..services.organization_service import OrganizationService
        from ..models.organization import OrganizationInvitation
        from sqlalchemy import select
        import uuid as uuid_module

        result = await OrganizationService.accept_invitation(
            invitation_id=invitation_id,
            user_email=current_user.email
        )

        if not result.get("success", False):
            error_msg = result.get("error", "Failed to accept invitation")
            error_code = result.get("code")

            # Pass any service-provided error code through as a structured detail
            # so the FE can branch on a stable code (e.g. TEAMMATES_NOT_ALLOWED,
            # MAX_SEATS_*) instead of matching English copy. Errors without a code
            # stay a plain string.
            if error_code:
                raise HTTPException(status_code=400, detail={"message": error_msg, "code": error_code})

            raise HTTPException(status_code=400, detail=error_msg)

        # Audit log for invitation acceptance
        try:
            async with AsyncSessionLocal() as db:
                from ..services.audit_service import AuditService

                # Get invitation details for audit
                inv_result = await db.execute(
                    select(OrganizationInvitation).where(
                        OrganizationInvitation.id == uuid_module.UUID(invitation_id)
                    )
                )
                invitation = inv_result.scalar_one_or_none()

                if invitation:
                    audit = AuditService(db)
                    await audit.log_invite_accepted(
                        organization_id=invitation.organization_id,
                        actor_id=uuid_module.UUID(current_user.user_id),
                        actor_email=current_user.email,
                        invitee_email=current_user.email
                    )
                    await db.commit()
        except Exception as audit_error:
            logger.warning(f"Failed to log audit event for invitation acceptance: {audit_error}")

        return result

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error accepting invitation {invitation_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to accept invitation: {str(e)}"
        )


@router.post("/invitations/{invitation_id}/reject")
async def reject_invitation(
    invitation_id: str = Path(..., description="Invitation ID"),
    current_user: AuthResult = Depends(user_auth_required)
):
    """
    Reject an organization invitation

    Security:
    - Only the invited user (email match) can reject
    - Validates invitation is still pending

    Returns:
        - Success status
        - Organization name if rejected
        - Error message if failed
    """
    try:
        from ..services.organization_service import OrganizationService
        from ..models.organization import OrganizationInvitation
        from sqlalchemy import select
        import uuid as uuid_module

        result = await OrganizationService.reject_invitation(
            invitation_id=invitation_id,
            user_email=current_user.email
        )

        if not result.get("success", False):
            raise HTTPException(
                status_code=400,
                detail=result.get("error", "Failed to reject invitation")
            )

        # Audit log for invitation rejection
        try:
            async with AsyncSessionLocal() as db:
                from ..services.audit_service import AuditService

                # Get invitation details for audit
                inv_result = await db.execute(
                    select(OrganizationInvitation).where(
                        OrganizationInvitation.id == uuid_module.UUID(invitation_id)
                    )
                )
                invitation = inv_result.scalar_one_or_none()

                if invitation:
                    audit = AuditService(db)
                    await audit.log_invite_rejected(
                        organization_id=invitation.organization_id,
                        actor_id=uuid_module.UUID(current_user.user_id),
                        actor_email=current_user.email,
                        invitee_email=current_user.email
                    )
                    await db.commit()
        except Exception as audit_error:
            logger.warning(f"Failed to log audit event for invitation rejection: {audit_error}")

        return result

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error rejecting invitation {invitation_id}: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to reject invitation: {str(e)}"
        )


@router.post("/organizations/leave")
async def leave_organization(
    current_user: AuthResult = Depends(organization_membership_required)
):
    """
    Leave the current organization (user removes themselves)

    Requirements:
    - User must be a member of the organization (verified by organization_membership_required)
    - User cannot be an owner (owners cannot leave their own organization)
    - Requires X-Organization-ID header

    Headers Required:
    - Authorization: Bearer <session token>
    - X-Organization-ID: {organization_id}

    Returns:
        - Success status
        - Message confirming removal
        - Remaining organizations list
    """
    try:
        from ..services.organization_service import OrganizationService
        from ..services.audit_service import AuditService
        import uuid as uuid_module

        organization_id = current_user.current_organization_id
        user_id = current_user.user_id
        user_role = current_user.current_organization_role

        if not organization_id:
            raise HTTPException(
                status_code=400,
                detail="No organization specified. Please provide X-Organization-ID header."
            )

        # Prevent owners from leaving their own organization
        if user_role == "owner":
            raise HTTPException(
                status_code=400,
                detail="Organization owners cannot leave their own organization. Please transfer ownership first or delete the organization."
            )

        # Get organization details for logging
        org = await OrganizationService.get_organization_by_id(organization_id)
        if not org:
            raise HTTPException(
                status_code=404,
                detail=f"Organization with ID {organization_id} not found"
            )

        # Remove user from organization
        remove_success = await OrganizationService.remove_user_from_organization(
            user_id=user_id,
            organization_id=organization_id
        )

        if not remove_success:
            raise HTTPException(
                status_code=400,
                detail="Failed to leave organization. You may not be a member of this organization."
            )

        logger.info(f"✅ User {current_user.email} ({user_id}) left organization {org.name} ({organization_id})")

        # Audit log for self-removal
        try:
            async with AsyncSessionLocal() as db:
                audit = AuditService(db)
                await audit.log_member_removed(
                    organization_id=uuid_module.UUID(organization_id),
                    actor_id=uuid_module.UUID(user_id),
                    actor_email=current_user.email,
                    target_user_id=uuid_module.UUID(user_id),
                    target_email=current_user.email,
                    metadata={"self_removal": True, "role": user_role}
                )
                await db.commit()
        except Exception as audit_error:
            logger.warning(f"Failed to log audit event for self-removal: {audit_error}")

        # Get remaining organizations
        remaining_organizations = await OrganizationService.get_user_organizations(user_id)

        return {
            "success": True,
            "message": f"You have successfully left organization '{org.name}'",
            "left_organization": {
                "id": str(org.id),
                "name": org.name,
                "slug": org.slug
            },
            "remaining_organizations": remaining_organizations,
            "total_remaining": len(remaining_organizations)
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error leaving organization: {e}", exc_info=True)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to leave organization: {str(e)}"
        )
