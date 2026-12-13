"""
Organization Service for Multi-Organization Operations
"""
import asyncio
import logging
import secrets
import uuid
from contextlib import AsyncExitStack
from typing import Dict, Any, Optional, List
from sqlalchemy import select, func, and_, or_
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime, timedelta, timezone

from ..core.database import AsyncSessionLocal
from ..core.redis_client import redis_client
from ..models.organization import Organization, OrganizationMember, OrganizationInvitation
from ..models.user import User
# SystemEventType, LogLevel removed - deprecated logging system
from ..core.config import settings
import hashlib


logger = logging.getLogger(__name__)


class OrganizationService:
    """Service for organization management and multi-organization operations"""

    @staticmethod
    def _slugify_name(name: str) -> str:
        """Generate a URL-friendly slug from a display name.
        Keeps lowercase letters, digits and hyphens. Collapses separators.
        """
        import re
        # Replace apostrophes and similar punctuation
        cleaned = re.sub(r"[’'`]+", "", name)
        # Replace non-alphanumeric with hyphens
        cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", cleaned)
        # Lowercase and trim hyphens
        cleaned = cleaned.strip("- ").lower()
        # Collapse multiple hyphens
        cleaned = re.sub(r"-+", "-", cleaned)
        # Fallback
        return cleaned or "workspace"

    @staticmethod
    async def _ensure_unique_slug(base_slug: str) -> str:
        """Ensure slug is unique by appending a short token if needed."""
        slug_candidate = base_slug
        attempt = 0
        while True:
            existing = await OrganizationService.get_organization_by_slug(slug_candidate)
            if not existing:
                return slug_candidate
            # Append short token
            attempt += 1
            short = uuid.uuid4().hex[:6]
            slug_candidate = f"{base_slug}-{short}"

    @staticmethod
    def _compute_default_org_name(
        first_name: Optional[str],
        username: Optional[str],
        email: Optional[str],
    ) -> str:
        """Compute default organization display name for JIT-provisioned users.

        Priority matches the frontend's previous client-side computation so the
        user-visible name is identical regardless of which side creates the org:
        firstName → username → email-prefix → 'My Workspace'. Each candidate is
        trimmed; empty/whitespace-only values fall through. The result is
        clipped to 40 chars (the upper bound enforced by CreateOrganizationRequest).
        """
        candidates = [first_name, username]
        if email and "@" in email:
            candidates.append(email.split("@", 1)[0])
        for c in candidates:
            if c and c.strip():
                return c.strip()[:40]
        return "My Workspace"

    @staticmethod
    async def ensure_default_org_for_user(
        db: AsyncSession,
        *,
        user: User,
        first_name: str | None = None,
        username: str | None = None,
    ) -> Organization | None:
        """Create the user's default organization iff they have no active membership.

        Shared by BOTH default-org creation paths so they can never diverge:
          - signup JIT (auth_service.ensure_user_provisioned), and
          - the GET /auth/bootstrap zero-org fallback (grandfathered users).

        CONTRACT: the caller must already hold a ``SELECT ... FOR UPDATE`` lock on
        the ``users`` row in ``db``'s transaction — that row lock is the mutex that
        serializes concurrent creation attempts (JIT vs bootstrap vs double
        bootstrap). This method probes memberships UNDER that lock, creates the
        org + owner membership + seeded defaults into the caller's transaction
        (no commit here — the caller commits), and returns the new Organization,
        or None if a membership already exists (nothing created).
        """
        # Defense-in-depth: skip default-org creation if the user already has
        # any active membership (e.g. webhook or a racing request beat us).
        membership_probe = await db.execute(
            select(OrganizationMember.id)
            .where(
                and_(
                    OrganizationMember.user_id == user.id,
                    OrganizationMember.is_active.is_(True),
                )
            )
            .limit(1)
        )
        if membership_probe.scalar_one_or_none() is not None:
            return None

        org_name = OrganizationService._compute_default_org_name(
            first_name=first_name,
            username=username or user.username,
            email=user.email,
        )
        base_slug = OrganizationService._slugify_name(org_name)
        slug = await OrganizationService._ensure_unique_slug(base_slug)

        org = await OrganizationService.create_organization(
            slug=slug,
            name=org_name,
            # domain intentionally left NULL at creation — custom-domain
            # support isn't built yet (set later via update, never
            # auto-generated).
            is_default=False,
            org_settings={
                "personal": True,
                "owner_user_id": str(user.id),
            },
            owner_user_id=str(user.id),
            owner_email=user.email,
            db=db,
        )

        await OrganizationService.add_user_to_organization(
            user_id=str(user.id),
            organization_id=str(org.id),
            role="owner",
            skip_limit_check=True,
            db=db,
        )

        # Seed the new org's default workflow in the
        # caller's SAME atomic transaction. Best-effort (never raises) and
        # savepoint-isolated, so it can never break login/bootstrap.
        from ..services.organization_seeding_service import (
            seed_new_organization_defaults,
        )

        await seed_new_organization_defaults(
            db,
            organization_id=str(org.id),
            owner_user_id=str(user.id),
            owner_email=user.email,
        )

        return org

    @staticmethod
    async def create_personal_organization_for_user(
        *,
        user_id: str,
        email: str,
        username: Optional[str] = None,
        db: Optional[AsyncSession] = None,
    ) -> Organization:
        """Create a per-user personal organization and add the user as owner.

        Organization fields:
        - name: "<display>’s workspace" using username if available else email local-part
        - slug: slugified name (unique)
        - domain: NULL (custom-domain support not built yet; never auto-generated)
        - settings: { personal: true, owner_user_id: <user_id> }
        """
        # Build display name
        display_base = (username or (email.split("@")[0] if email else "user")).strip()
        # Guard against very long base
        if len(display_base) > 24:
            display_base = display_base[:24]
        org_name = f"{display_base}’s workspace"

        # Slug generation
        base_slug = OrganizationService._slugify_name(org_name)
        slug = await OrganizationService._ensure_unique_slug(base_slug)

        # Determine if we need to manage our own session
        should_close_session = db is None
        if db is None:
            db = AsyncSessionLocal()

        try:
            # Create org
            org = await OrganizationService.create_organization(
                slug=slug,
                name=org_name,
                # domain intentionally left NULL at creation — custom-domain
                # support isn't built yet (set later via update, never
                # auto-generated).
                is_default=False,
                org_settings={
                    "personal": True,
                    "owner_user_id": user_id,
                },
                owner_user_id=user_id,
                owner_email=email,
                db=db,
            )

            # Add membership as owner (skip limit check for personal org owner)
            logger.info(f"🔄 Adding user {user_id} as owner to organization {org.id}")
            success = await OrganizationService.add_user_to_organization(
                user_id=user_id,
                organization_id=str(org.id),
                role="owner",
                skip_limit_check=True,  # Always allow owner to join their personal org
                db=db,
            )
            if success:
                logger.info(f"✅ Successfully added user {user_id} as owner to organization {org.id}")
            else:
                logger.error(f"❌ Failed to add user {user_id} as owner to organization {org.id} - returned False")
                raise Exception(f"Failed to add user {user_id} as owner to organization {org.id}")

            # Only commit if we created the session
            if should_close_session:
                await db.commit()
                await db.refresh(org)

            return org
        except Exception as e:
            if should_close_session:
                await db.rollback()
            logger.error(f"❌ Exception while creating personal organization for user {user_id}: {e}", exc_info=True)
            raise
        finally:
            if should_close_session:
                await db.close()

    @staticmethod
    async def get_personal_organization_for_user(user_id: str) -> Optional[Organization]:
        """Return the personal organization for a given user if exists."""
        async with AsyncSessionLocal() as db:
            # Find organizations where user is owner
            result = await db.execute(
                select(Organization).join(
                    OrganizationMember,
                    OrganizationMember.organization_id == Organization.id,
                ).where(
                    and_(
                        OrganizationMember.user_id == user_id,
                        OrganizationMember.role == "owner",
                        OrganizationMember.is_active.is_(True),
                        Organization.is_active.is_(True),
                    )
                )
            )
            orgs = result.scalars().all()
            for org in orgs:
                try:
                    if isinstance(org.settings, dict) and org.settings.get("personal"):
                        owner_user_id = org.settings.get("owner_user_id")
                        if str(owner_user_id) == str(user_id):
                            return org
                except Exception:
                    continue
            return None

    @staticmethod
    async def create_organization(
        slug: str,
        name: str,
        # Retained as the future custom-domain seam. No current caller passes
        # this — every creation path writes NULL until that feature ships, at
        # which point a domain is assigned post-creation via update_organization.
        domain: Optional[str] = None,
        is_default: bool = False,
        org_settings: Optional[Dict[str, Any]] = None,
        owner_user_id: Optional[str] = None,
        owner_email: Optional[str] = None,
        db: Optional[AsyncSession] = None,
    ) -> Organization:
        """Create a new organization"""
        # Determine if we need to manage our own session
        should_close_session = db is None
        if db is None:
            db = AsyncSessionLocal()

        try:
            # Check if slug already exists
            result = await db.execute(
                select(Organization).where(Organization.slug == slug)
            )
            existing_org = result.scalar_one_or_none()

            if existing_org:
                raise ValueError(f"Organization with slug '{slug}' already exists")

            # Pre-generate organization ID
            new_org = Organization(
                slug=slug,
                name=name,
                domain=domain,
                is_default=is_default,
                is_active=True,
                settings=org_settings or {}
            )
            # Ensure an ID exists for metadata before insert
            if not getattr(new_org, "id", None):
                new_org.id = uuid.uuid4()

            db.add(new_org)

            # Only commit if we created the session
            if should_close_session:
                await db.commit()
                await db.refresh(new_org)

            logger.info(f"✅ Created new organization: {slug} ({name})")
            return new_org

        except Exception as e:
            if should_close_session:
                await db.rollback()
            logger.error(f"❌ Failed to create organization {slug}: {e}")
            raise
        finally:
            if should_close_session:
                await db.close()

    @staticmethod
    async def get_organization_by_slug(slug: str) -> Optional[Organization]:
        """Get organization by slug"""
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Organization).where(
                    Organization.slug == slug,
                    Organization.is_active.is_(True)
                )
            )
            return result.scalar_one_or_none()

    @staticmethod
    async def get_organization_by_id(organization_id: str) -> Optional[Organization]:
        """Get organization by ID"""
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Organization).where(
                    Organization.id == organization_id,
                    Organization.is_active.is_(True)
                )
            )
            return result.scalar_one_or_none()

    @staticmethod
    async def get_organization_by_domain(domain: str) -> Optional[Organization]:
        """Get organization by domain"""
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Organization).where(
                    Organization.domain == domain,
                    Organization.is_active.is_(True)
                )
            )
            return result.scalar_one_or_none()

    @staticmethod
    async def get_all_organizations() -> List[Dict[str, Any]]:
        """Get all active organizations"""
        async with AsyncSessionLocal() as db:
            # Optimized: Single query with LEFT JOIN and GROUP BY to avoid N+1 pattern
            # This improves performance from O(N) queries to O(1) query
            result = await db.execute(
                select(
                    Organization,
                    func.count(OrganizationMember.id).label('user_count')
                )
                .outerjoin(
                    OrganizationMember,
                    and_(
                        Organization.id == OrganizationMember.organization_id,
                        OrganizationMember.is_active.is_(True)
                    )
                )
                .where(Organization.is_active.is_(True))
                .group_by(Organization.id)
                .order_by(Organization.created_at)
            )
            organizations_with_counts = result.all()

            organizations_list = []
            for org, user_count in organizations_with_counts:
                org_data = {
                    "id": str(org.id),
                    "slug": org.slug,
                    "name": org.name,
                    "domain": org.domain,
                    "current_users": user_count or 0,
                    "is_default": org.is_default,
                    "is_active": org.is_active,
                    "settings": org.settings,
                    "created_at": org.created_at.isoformat() if org.created_at else None,
                    "updated_at": org.updated_at.isoformat() if org.updated_at else None
                }
                organizations_list.append(org_data)

            return organizations_list

    @staticmethod
    async def update_organization(
        organization_id: str,
        name: Optional[str] = None,
        domain: Optional[str] = None,
        is_active: Optional[bool] = None,
        settings: Optional[Dict[str, Any]] = None
    ) -> bool:
        """Update organization information"""
        async with AsyncSessionLocal() as db:
            try:
                result = await db.execute(
                    select(Organization).where(Organization.id == organization_id)
                )
                org = result.scalar_one_or_none()

                if not org:
                    return False

                # Update fields if provided
                if name is not None:
                    org.name = name
                if domain is not None:
                    org.domain = domain
                if is_active is not None:
                    org.is_active = is_active
                if settings is not None:
                    org.settings = settings

                org.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)

                await db.commit()
                return True

            except Exception as e:
                await db.rollback()
                logger.error(f"❌ Failed to update organization {organization_id}: {e}")
                raise

    @staticmethod
    async def get_organization_settings(organization_id: str) -> Dict[str, Any]:
        """Return organizations.settings (JSONB) as a plain dict, or {} if absent."""
        org = await OrganizationService.get_organization_by_id(organization_id)
        return dict(org.settings or {}) if org else {}

    @staticmethod
    async def update_organization_settings(
        organization_id: str, patch: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        """Shallow-merge ``patch`` into organizations.settings (top-level keys) and
        persist. Returns the new settings dict, or None if the org is missing.

        The JSONB column is REASSIGNED (not mutated in place) so SQLAlchemy detects
        the change — in-place dict mutation on a plain JSONB column is not tracked.
        Callers updating a nested key (e.g. llm_model_visibility[name]) should read
        settings first, build the full sub-dict, and pass it here.
        """
        async with AsyncSessionLocal() as db:
            try:
                result = await db.execute(
                    select(Organization).where(Organization.id == organization_id)
                )
                org = result.scalar_one_or_none()
                if not org:
                    return None
                new_settings = dict(org.settings or {})
                new_settings.update(patch)
                org.settings = new_settings
                org.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
                await db.commit()
                return new_settings
            except Exception as e:
                await db.rollback()
                logger.error(
                    f"❌ Failed to update settings for organization {organization_id}: {e}"
                )
                raise

    @staticmethod
    async def get_composer_llm_default(organization_id: str) -> Optional[Dict[str, Any]]:
        """Honor an explicit selection. With one connected provider, use its first active model."""
        settings = await OrganizationService.get_organization_settings(organization_id)
        configured = settings.get("composer_llm")
        if isinstance(configured, dict) and all(
            isinstance(configured.get(field), str) and configured[field]
            for field in ("integration_name", "provider_id", "model_id")
        ):
            return configured

        from app.models.credential import OrganizationIntegrationCredential as Credential
        from .model_resolution_service import get_model_resolution_service

        async with AsyncSessionLocal() as db:
            providers = (await db.scalars(
                select(Credential.integration_name).distinct().where(
                    Credential.organization_id == uuid.UUID(str(organization_id)),
                    Credential.integration_type == "llm_provider",
                    Credential.is_valid.is_(True),
                ).limit(2)
            )).all()
        if len(providers) != 1:
            return None
        return get_model_resolution_service().get_default_composer_llm(providers[0])

    @staticmethod
    async def rename_organization(
        organization_id: str,
        new_name: str,
        actor_id: Optional[str] = None,
        actor_email: Optional[str] = None
    ) -> Dict[str, Any]:
        """Rename organization and regenerate slug based on the new name.

        Keeps the current slug if the generated base slug equals the existing slug.
        Ensures uniqueness otherwise by appending a short token when needed.

        Args:
            organization_id: Organization ID
            new_name: New organization name
            actor_id: User ID who performed the rename (for audit log)
            actor_email: User email (for audit log)
        """
        async with AsyncSessionLocal() as db:
            try:
                result = await db.execute(
                    select(Organization).where(Organization.id == organization_id)
                )
                org = result.scalar_one_or_none()

                if not org:
                    return {
                        "success": False,
                        "error": "Organization not found"
                    }

                old_name = org.name

                base_slug = OrganizationService._slugify_name(new_name)
                if base_slug == org.slug:
                    new_slug = org.slug
                else:
                    new_slug = await OrganizationService._ensure_unique_slug(base_slug)

                org.name = new_name
                org.slug = new_slug
                org.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)

                # Add audit log BEFORE commit (same transaction)
                if actor_id and actor_email:
                    from ..services.audit_service import AuditService
                    import uuid

                    audit = AuditService(db)
                    await audit.log_org_name_changed(
                        organization_id=uuid.UUID(organization_id),
                        actor_id=uuid.UUID(actor_id),
                        actor_email=actor_email,
                        old_name=old_name,
                        new_name=new_name
                    )

                await db.commit()
                await db.refresh(org)
                return {
                    "success": True,
                    "organization": {
                        "id": str(org.id),
                        "name": org.name,
                        "slug": org.slug,
                        "domain": org.domain,
                    }
                }
            except Exception as e:
                await db.rollback()
                logger.error(f"❌ Failed to rename organization {organization_id}: {e}")
                raise

    @staticmethod
    async def check_organization_user_limit(organization_id: str) -> Dict[str, Any]:
        """Return the configured member limit and a count for display."""
        max_seats = OrganizationService.member_limit()
        # Count members
        current_users = await OrganizationService.count_active_members(
            str(organization_id)
        )
        # Load org basic info
        org = await OrganizationService.get_organization_by_id(organization_id)
        if not org:
            return {"error": "Organization not found"}

        can_add = max_seats is None or current_users < max_seats
        remaining = None if max_seats is None else max(0, max_seats - current_users)

        # Backward-compat keys kept (users_remaining); 'max_users' removed
        return {
            "organization_id": str(org.id),
            "organization_slug": org.slug,
            "current_users": int(current_users),
            "max_seats": int(max_seats) if max_seats is not None else None,
            "can_add_user": bool(can_add),
            "remaining_seats": remaining,
            "users_remaining": remaining,
        }

    @staticmethod
    def get_organization_context_filter(organization_id: str):
        """Get a filter condition for organization-aware queries"""
        # This can be used in other services to filter by organization
        return lambda model: model.organization_id == organization_id

    @staticmethod
    async def delete_organization(organization_id: str) -> bool:
        """Delete an organization by ID"""
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(Organization).where(
                    Organization.id == organization_id,
                    Organization.is_active.is_(True)
                )
            )
            org = result.scalar_one_or_none()

            if not org:
                logger.warning(f"Organization with ID '{organization_id}' not found for deletion.")
                return False

            # Check if it's the default organization
            if org.is_default:
                logger.warning(f"Cannot delete default organization '{organization_id}'.")
                return False

            # Prevent deletion of personal organizations
            try:
                if isinstance(org.settings, dict) and org.settings.get("personal"):
                    logger.warning(
                        f"Cannot delete personal organization '{organization_id}'."
                    )
                    return False
            except Exception:
                # If settings is malformed, be conservative and allow deletion to proceed
                pass

            await db.delete(org)
            await db.commit()
            logger.info(f"Organization '{org.name}' (ID: {organization_id}) deleted.")
            return True

    @staticmethod
    async def get_organization_comprehensive_stats(organization_id: str) -> Dict[str, Any]:
        """Get comprehensive statistics for an organization"""
        async with AsyncSessionLocal() as db:
            from ..models.credential import OrganizationIntegrationCredential as OrganizationToolCredential
            from ..models.audit_log import AuditLog

            # Get basic organization info
            org = await OrganizationService.get_organization_by_id(organization_id)
            if not org:
                return {}

            # Get user count from OrganizationMember table
            user_count_result = await db.execute(
                select(func.count()).select_from(OrganizationMember).where(
                    and_(
                        OrganizationMember.organization_id == organization_id,
                        OrganizationMember.is_active.is_(True)
                    )
                )
            )
            user_count = user_count_result.scalar() or 0

            # Get configured tool count (unique tools with credentials)
            tool_count_result = await db.execute(
                select(func.count(func.distinct(OrganizationToolCredential.integration_name))).where(
                    OrganizationToolCredential.organization_id == organization_id
                )
            )
            tool_count = tool_count_result.scalar() or 0

            # Get recent activity counts from audit logs (last 30 days)
            from datetime import datetime, timedelta
            thirty_days_ago = datetime.utcnow() - timedelta(days=30)

            # Total audit activity count
            audit_count_result = await db.execute(
                select(func.count()).where(
                    and_(
                        AuditLog.organization_id == organization_id,
                        AuditLog.audit_time >= thirty_days_ago
                    )
                )
            )
            audit_count = audit_count_result.scalar() or 0

            max_seats = OrganizationService.member_limit()
            users_remaining = (
                max(0, int(max_seats) - int(user_count)) if (max_seats is not None) else 0
            )

            return {
                "organization_info": {
                    "id": str(org.id),
                    "name": org.name,
                    "slug": org.slug,
                    "domain": org.domain,
                    "is_active": org.is_active,
                    "is_default": org.is_default,
                    "settings": org.settings
                },
                "limits": {
                    "max_seats": int(max_seats) if max_seats is not None else None
                },
                "current_usage": {
                    "users": int(user_count),
                    "tools": int(tool_count),
                    "users_remaining": int(users_remaining)
                },
                "activity_last_30_days": {
                    "total_audit_events": int(audit_count)
                },
                "utilization": {
                    "user_utilization_percent": (
                        round((user_count / max_seats) * 100, 2)
                        if (max_seats is not None and max_seats > 0)
                        else 0
                    )
                }
            }

    @staticmethod
    async def add_user_to_organization(
        user_id: str,
        organization_id: str,
        role: str = "admin",
        invited_by: Optional[str] = None,
        skip_limit_check: bool = False,
        db: Optional[AsyncSession] = None,
    ) -> bool:
        """Add a user to an organization

        Args:
            user_id: User ID
            organization_id: Organization ID
            role: User role (member, admin, owner)
            invited_by: User ID who invited this user
            skip_limit_check: Skip seat limit check (used for owner creation)
        """
        logger.info(f"📥 add_user_to_organization called: user_id={user_id}, org_id={organization_id}, role={role}, skip_limit_check={skip_limit_check}")

        # Determine if we need to manage our own session
        should_close_session = db is None
        if db is None:
            db = AsyncSessionLocal()

        try:
            # Check if user already exists in organization
            logger.info(f"🔍 Checking if user {user_id} already exists in organization {organization_id}")
            existing_result = await db.execute(
                select(OrganizationMember).where(
                    and_(
                        OrganizationMember.user_id == user_id,
                        OrganizationMember.organization_id == organization_id
                    )
                )
            )
            existing_member = existing_result.scalar_one_or_none()

            if existing_member:
                logger.warning(f"⚠️  User {user_id} already exists in organization {organization_id}")
                return False  # User already in organization

            logger.info(f"✅ User {user_id} does not exist in organization {organization_id}, proceeding...")

            if not skip_limit_check and role != "owner":
                if not await OrganizationService.member_slot_available(db, organization_id):
                    raise ValueError("Workspace member limit reached")

            # Convert string IDs to UUID if needed
            user_uuid = uuid.UUID(user_id) if isinstance(user_id, str) else user_id
            org_uuid = uuid.UUID(organization_id) if isinstance(organization_id, str) else organization_id
            invited_by_uuid = uuid.UUID(invited_by) if (invited_by and isinstance(invited_by, str)) else invited_by

            logger.info(f"🔄 UUID conversion - user_uuid={user_uuid}, org_uuid={org_uuid}")

            new_member = OrganizationMember(
                user_id=user_uuid,
                organization_id=org_uuid,
                role=role,
                invited_by=invited_by_uuid,
                invited_at=datetime.utcnow() if invited_by else None,
                joined_at=datetime.utcnow(),
                is_active=True
            )

            db.add(new_member)

            # Only commit if we created the session
            if should_close_session:
                logger.info(f"💾 Committing OrganizationMember to database...")
                await db.commit()
                logger.info(f"✅ Successfully committed OrganizationMember for user {user_id} in org {organization_id}")
            else:
                logger.info(f"💾 OrganizationMember added to session (will be committed by parent transaction)")

            # Invalidate membership cache to ensure fresh state
            await redis_client.delete_org_membership_cache(user_id, organization_id)
            await redis_client.delete_user_organizations_cache(user_id)

            return True

        except Exception as e:
            if should_close_session:
                await db.rollback()
            logger.error(f"❌ Error adding user to organization: {e}", exc_info=True)
            raise
        finally:
            if should_close_session:
                await db.close()

    @staticmethod
    async def remove_user_from_organization(user_id: str, organization_id: str) -> bool:
        """Remove a user from an organization"""
        async with AsyncSessionLocal() as db:
            try:
                result = await db.execute(
                    select(OrganizationMember).where(
                        and_(
                            OrganizationMember.user_id == user_id,
                            OrganizationMember.organization_id == organization_id
                        )
                    )
                )
                member = result.scalar_one_or_none()

                if not member:
                    return False

                await db.delete(member)
                await db.commit()

                # Invalidate membership and user organizations cache
                await redis_client.delete_org_membership_cache(user_id, organization_id)
                await redis_client.delete_user_organizations_cache(user_id)

                return True

            except Exception as e:
                await db.rollback()
                logger.error(f"Error removing user from organization: {e}")
                raise

    @staticmethod
    async def get_user_organizations(
        user_id: str,
        role_filter: Optional[str] = None,
        db: Optional[AsyncSession] = None,
    ) -> List[Dict[str, Any]]:
        """Get organizations a user belongs to, optionally filtered by role

        Uses Redis cache (5 minute TTL) when no role filter is specified.
        Cache is invalidated when user's organization memberships change.

        Args:
            user_id: The user ID to get organizations for
            role_filter: Filter by role ('member', 'admin', 'owner').
                        If None, returns admin and owner roles only.
            db: Optional caller-provided session. When supplied (e.g. from the
                auth spine, which already holds a session), it is REUSED to avoid
                an extra pool checkout and is NOT closed here (the caller owns its
                lifecycle). When None, a short-lived session is self-opened as
                before. Read-only path — no commit.
        """
        # Check cache first (only for unfiltered requests - most common in auth)
        if role_filter is None:
            cached = await redis_client.get_user_organizations_cache(user_id)
            if cached is not None:
                return cached

        # Single-flight the unfiltered DB refill (mirrors chat_service.py): collapse a
        # stampede of concurrent same-user cache-misses into ONE query. Only the
        # cacheable (role_filter is None) path is locked, and only when Redis is up.
        lock_key = f"lock:user_orgs:{user_id}"
        lock_acquired = False
        if role_filter is None and redis_client.is_enabled:
            lock_acquired = await redis_client.acquire_lock(lock_key, timeout_seconds=5)
            if not lock_acquired:
                # Another caller is refilling — wait briefly, then re-check the cache.
                await asyncio.sleep(0.3)
                cached = await redis_client.get_user_organizations_cache(user_id)
                if cached is not None:
                    return cached
                # Still missing — fall through to a lockless query (never block the request).

        # Reuse an injected session if given; otherwise self-open one that the
        # ExitStack closes on exit. An injected session is never entered into the
        # stack, so we never close a session we don't own. The lock (if held) is
        # released by the ExitStack on exit, after the query + cache write.
        async with AsyncExitStack() as _stack:
            if lock_acquired:
                _stack.push_async_callback(redis_client.release_lock, lock_key)
            if db is None:
                db = await _stack.enter_async_context(AsyncSessionLocal())
            try:
                # Holding the lock, a concurrent refill may have populated the cache
                # between our miss and acquiring the lock — double-check first.
                if lock_acquired:
                    cached = await redis_client.get_user_organizations_cache(user_id)
                    if cached is not None:
                        return cached
                # Build role filter conditions
                role_conditions = []
                if role_filter:
                    # If specific role is requested, filter by that role
                    role_conditions = [OrganizationMember.role == role_filter]
                else:
                    # If no role specified, return admin and owner roles
                    role_conditions = [
                        or_(
                            OrganizationMember.role == "admin",
                            OrganizationMember.role == "owner",
                            OrganizationMember.role == "member"
                        )
                    ]

                # Build the complete where clause
                where_conditions = [
                    OrganizationMember.user_id == user_id,
                    OrganizationMember.is_active.is_(True)
                ] + role_conditions

                result = await db.execute(
                    select(OrganizationMember, Organization).join(
                        Organization,
                        OrganizationMember.organization_id == Organization.id
                    ).where(and_(*where_conditions))
                )

                organizations = []
                for member, org in result.fetchall():
                    organizations.append({
                        "id": str(org.id),
                        "slug": org.slug,
                        "name": org.name,
                        "domain": org.domain,
                        "role": member.role,
                        "joined_at": (
                            member.joined_at.isoformat()
                            if member.joined_at else None
                        ),
                        "is_default": org.is_default
                    })

                # Cache result (only for unfiltered requests)
                if role_filter is None:
                    await redis_client.set_user_organizations_cache(user_id, organizations)

                return organizations

            except Exception as e:
                logger.error(f"Error getting user organizations: {e}")
                raise

    @staticmethod
    async def get_user_organization_role(
        user_id: str,
        organization_id: str,
        db: Optional[AsyncSession] = None,
    ) -> Optional[str]:
        """
        Get user's role in a specific organization.

        Uses Redis cache (5 minute TTL) to avoid repeated DB lookups.
        Cache is invalidated when membership changes (add/remove/role update).

        Args:
            db: Optional caller-provided session, REUSED when supplied (not closed
                here) and self-opened when None — see get_user_organizations.
        """
        # Check cache first
        cached_role = await redis_client.get_org_membership_cache(user_id, organization_id)
        if cached_role is not None:
            return cached_role

        # Single-flight the DB refill (mirrors chat_service.py) to collapse concurrent
        # same-(user, org) cache-misses into ONE query. Only when Redis is up.
        lock_key = f"lock:org_role:{user_id}:{organization_id}"
        lock_acquired = False
        if redis_client.is_enabled:
            lock_acquired = await redis_client.acquire_lock(lock_key, timeout_seconds=5)
            if not lock_acquired:
                await asyncio.sleep(0.3)
                cached_role = await redis_client.get_org_membership_cache(user_id, organization_id)
                if cached_role is not None:
                    return cached_role
                # Still missing — fall through to a lockless query (never block the request).

        # Cache miss - query database (reuse an injected session if given;
        # otherwise self-open one the ExitStack closes — never close a borrowed one).
        # The lock (if held) is released by the ExitStack on exit, after query + cache.
        async with AsyncExitStack() as _stack:
            if lock_acquired:
                _stack.push_async_callback(redis_client.release_lock, lock_key)
            if db is None:
                db = await _stack.enter_async_context(AsyncSessionLocal())
            try:
                # Double-check: a concurrent refill may have populated the cache.
                if lock_acquired:
                    cached_role = await redis_client.get_org_membership_cache(user_id, organization_id)
                    if cached_role is not None:
                        return cached_role
                result = await db.execute(
                    select(OrganizationMember.role).where(
                        and_(
                            OrganizationMember.user_id == user_id,
                            OrganizationMember.organization_id == organization_id,
                            OrganizationMember.is_active.is_(True)
                        )
                    )
                )
                role = result.scalar_one_or_none()

                # Cache the result (even if None - we cache "no membership" as empty string)
                if role:
                    await redis_client.set_org_membership_cache(user_id, organization_id, role)

                return role

            except Exception as e:
                logger.error(f"Error getting user organization role: {e}")
                return None

    @staticmethod
    def member_limit() -> int | None:
        """Optional operator limit, including the owner."""
        import os
        configured = os.getenv("MAX_WORKSPACE_MEMBERS")
        return max(1, int(configured)) if configured else None

    @staticmethod
    async def member_slot_available(db: AsyncSession, organization_id) -> bool:
        """Keep the workspace lock until the membership transaction commits."""
        from ..core.concurrency import org_advisory_lock

        limit = OrganizationService.member_limit()
        if limit is None:
            return True
        async with org_advisory_lock(db, organization_id):
            count = await db.scalar(
                select(func.count()).select_from(OrganizationMember).where(
                    OrganizationMember.organization_id == organization_id,
                    OrganizationMember.is_active.is_(True),
                )
            )
            return count < limit

    @staticmethod
    async def count_active_members(organization_id: str) -> int:
        """Count active workspace members, including the owner."""
        async with AsyncSessionLocal() as db:
            try:
                count_result = await db.execute(
                    select(func.count()).select_from(OrganizationMember).where(
                        and_(
                            OrganizationMember.organization_id == organization_id,
                            OrganizationMember.is_active.is_(True),
                        )
                    )
                )
                return int(count_result.scalar() or 0)
            except Exception as e:
                logger.error(f"Error counting active members: {e}")
                return 0


    @staticmethod
    async def invite_user_to_organization(
        organization_id: str,
        invited_email: str,
        invited_by_user_id: str,
        role: str = "admin",
        invitation_message: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Issue one invitation and return the secret to the workspace owner once."""
        async with AsyncSessionLocal() as db:
            try:
                # Validate role
                if role not in ['admin']:
                    return {
                        "success": False,
                        "error": "Invalid role. Role must be 'admin'"
                    }

                # Check if organization exists
                org_result = await db.execute(
                    select(Organization).where(Organization.id == organization_id)
                )
                org = org_result.scalar_one_or_none()
                if not org:
                    return {
                        "success": False,
                        "error": "Organization not found"
                    }

                if not org.is_active:
                    return {"success": False, "error": "Workspace unavailable"}
                user_result = await db.execute(
                    select(User).where(User.email == invited_email)
                )
                existing_user = user_result.scalar_one_or_none()
                invited_user_id = str(existing_user.id) if existing_user else None

                # Check if user is already a member of this organization
                if existing_user:
                    member_result = await db.execute(
                        select(OrganizationMember).where(
                            and_(
                                OrganizationMember.user_id == existing_user.id,
                                OrganizationMember.organization_id == organization_id,
                                OrganizationMember.is_active.is_(True)
                            )
                        )
                    )
                    if member_result.scalar_one_or_none():
                        return {
                            "success": False,
                            "error": "User is already a member of this organization"
                        }

                # Replace pending invitations atomically, including expired ones whose
                # status has not been updated yet. Only the digest is stored.
                now = datetime.now(timezone.utc)
                pending = await db.scalars(
                    select(OrganizationInvitation).where(
                        OrganizationInvitation.organization_id == organization_id,
                        OrganizationInvitation.invited_email == invited_email,
                        OrganizationInvitation.status == "pending",
                    ).with_for_update()
                )
                for old in pending:
                    old.status = "canceled"
                    old.canceled_at = now
                await db.flush()
                invitation_token = secrets.token_urlsafe(32)
                status = "pending"
                accepted_at = None
                expires_at = now + timedelta(days=7)

                # Create new invitation
                new_invitation = OrganizationInvitation(
                    organization_id=uuid.UUID(organization_id),
                    invited_by_user_id=uuid.UUID(invited_by_user_id),
                    invited_email=invited_email,
                    invited_user_id=uuid.UUID(invited_user_id) if invited_user_id else None,
                    role=role,
                    status=status,
                    invitation_token=hashlib.sha256(invitation_token.encode()).hexdigest(),
                    expires_at=expires_at,
                    accepted_at=accepted_at,
                    invitation_message=invitation_message,
                    invitation_metadata={}
                )

                db.add(new_invitation)

                await db.commit()

                result = {
                    "success": True,
                    "message": f"User {invited_email} has been invited to organization '{org.name}' as {role}",
                    "invitation": {
                        "id": str(new_invitation.id),
                        "email": invited_email,
                        "role": role,
                        "status": status,
                        "existing_user": existing_user is not None,
                        "token": invitation_token,
                        "expires_at": expires_at.isoformat(),
                        "requires_acceptance": status == "pending"
                    }
                }

                return result

            except Exception as e:
                await db.rollback()
                logger.error(f"Error inviting user to organization: {e}", exc_info=True)
                return {
                    "success": False,
                    "error": "Unable to issue this invitation"
                }

    @staticmethod
    async def update_user_invitations_on_registration(user_id: str, email: str) -> int:
        """
        Update pending invitations when a user registers

        Args:
            user_id: ID of the newly registered user
            email: Email of the user

        Returns:
            Number of invitations updated
        """
        async with AsyncSessionLocal() as db:
            try:
                # Find all invitations for this email where invited_user_id is null
                invites_to_update_result = await db.execute(
                    select(OrganizationInvitation).where(
                        and_(
                            OrganizationInvitation.invited_email == email,
                            OrganizationInvitation.invited_user_id.is_(None)
                        )
                    )
                )
                invites_to_update = invites_to_update_result.scalars().all()

                updated_count = 0

                # Update each invitation with the user ID (only update invited_user_id)
                for invitation in invites_to_update:
                    invitation.invited_user_id = uuid.UUID(user_id)
                    updated_count += 1

                await db.commit()

                if updated_count > 0:
                    logger.info(f"Updated {updated_count} pending invitations for user {email}")

                return updated_count

            except Exception as e:
                await db.rollback()
                logger.error(f"Error updating user invitations on registration: {e}", exc_info=True)
                return 0

    @staticmethod
    async def get_organization_invitations(
        organization_id: str,
        status: Optional[str] = None,
        page: int = 1,
        limit: int = 20
    ) -> Dict[str, Any]:
        """
        Get invitations for an organization

        Args:
            organization_id: Organization ID
            status: Filter by status (pending, accepted, rejected, expired, canceled)
            page: Page number
            limit: Items per page

        Returns:
            Dict with invitations and pagination info
        """
        async with AsyncSessionLocal() as db:
            try:
                # First, update any expired invitations
                await OrganizationService.update_expired_invitations()

                # Build query
                query = select(OrganizationInvitation).where(
                    OrganizationInvitation.organization_id == organization_id
                )

                if status:
                    query = query.where(OrganizationInvitation.status == status)

                # Add ordering
                query = query.order_by(OrganizationInvitation.created_at.desc())

                # Get total count
                count_query = select(func.count()).select_from(OrganizationInvitation).where(
                    OrganizationInvitation.organization_id == organization_id
                )
                if status:
                    count_query = count_query.where(OrganizationInvitation.status == status)

                total_result = await db.execute(count_query)
                total = total_result.scalar() or 0

                # Apply pagination
                offset = (page - 1) * limit
                query = query.offset(offset).limit(limit)

                # Execute query
                result = await db.execute(query)
                invitations = result.scalars().all()

                # Format response
                invitation_list = []
                for inv in invitations:
                    invitation_list.append({
                        "id": str(inv.id),
                        "invited_email": inv.invited_email,
                        "invited_user_id": str(inv.invited_user_id) if inv.invited_user_id else None,
                        "role": inv.role,
                        "status": inv.status,

                        "created_at": inv.created_at.isoformat() if inv.created_at else None,
                        "expires_at": inv.expires_at.isoformat() if inv.expires_at else None,
                        "accepted_at": inv.accepted_at.isoformat() if inv.accepted_at else None,
                        "rejected_at": inv.rejected_at.isoformat() if inv.rejected_at else None,
                        "canceled_at": inv.canceled_at.isoformat() if inv.canceled_at else None,
                        "invitation_message": inv.invitation_message,
                    })

                return {
                    "success": True,
                    "invitations": invitation_list,
                    "pagination": {
                        "page": page,
                        "limit": limit,
                        "total": total,
                        "pages": (total + limit - 1) // limit
                    }
                }

            except Exception as e:
                logger.error(f"Error getting organization invitations: {e}", exc_info=True)
                return {
                    "success": False,
                    "error": f"Failed to get invitations: {str(e)}"
                }

    @staticmethod
    async def get_user_pending_invitations(user_email: str) -> Dict[str, Any]:
        """
        Get user's pending (non-expired) invitations

        DEPRECATED: Use get_user_all_pending_invitations_optimized for better performance

        Args:
            user_email: User's email address

        Returns:
            Dict with user's pending invitations
        """
        async with AsyncSessionLocal() as db:
            try:
                current_time = datetime.now(timezone.utc)

                # Get pending, non-expired invitations for this user
                query = select(OrganizationInvitation).where(
                    and_(
                        OrganizationInvitation.invited_email == user_email,
                        OrganizationInvitation.status == "pending",
                        OrganizationInvitation.expires_at > current_time
                    )
                ).order_by(OrganizationInvitation.created_at.desc())

                result = await db.execute(query)
                invitations = result.scalars().all()

                # Format response with organization details
                invitation_list = []
                for inv in invitations:
                    # Get organization details
                    org_result = await db.execute(
                        select(Organization).where(Organization.id == inv.organization_id)
                    )
                    org = org_result.scalar_one_or_none()

                    # Get inviter details
                    inviter_result = await db.execute(
                        select(User).where(User.id == inv.invited_by_user_id)
                    )
                    inviter = inviter_result.scalar_one_or_none()

                    invitation_data = {
                        "id": str(inv.id),
                        "organization": {
                            "id": str(org.id) if org else None,
                            "name": org.name if org else "Unknown Organization",
                            "slug": org.slug if org else None,
                            "domain": org.domain if org else None
                        },
                        "invited_by": {
                            "email": inviter.email if inviter else "Unknown User",
                            "username": inviter.username if inviter else None
                        },
                        "role": inv.role,
                        "status": inv.status,

                        "created_at": inv.created_at.isoformat() if inv.created_at else None,
                        "expires_at": inv.expires_at.isoformat() if inv.expires_at else None,
                        "invitation_message": inv.invitation_message,
                        "days_until_expiry": (inv.expires_at.replace(tzinfo=None) - current_time.replace(tzinfo=None)).days if inv.expires_at else 0
                    }
                    invitation_list.append(invitation_data)

                return {
                    "success": True,
                    "invitations": invitation_list,
                    "total_count": len(invitation_list)
                }

            except Exception as e:
                logger.error(f"Error getting user pending invitations: {e}", exc_info=True)
                return {
                    "success": False,
                    "error": f"Failed to get user invitations: {str(e)}"
                }

    @staticmethod
    async def get_user_all_pending_invitations_optimized(user_id: str, user_email: str) -> Dict[str, Any]:
        """
        Get user's pending invitations across ALL organizations (optimized version)

        This method is organization-independent and returns only pending invitations
        with the following rules:
        1. Only show pending invitations (non-expired)
        2. Only one invitation per organization (latest pending)
        3. Exclude organizations where user is already a member
        4. Uses optimized JOINs to avoid N+1 queries

        Args:
            user_id: User's ID (to check membership)
            user_email: User's email address (to find invitations)

        Returns:
            Dict with user's pending invitations
        """
        async with AsyncSessionLocal() as db:
            try:
                from sqlalchemy.orm import joinedload

                current_time = datetime.now(timezone.utc)

                # Step 1: Get organizations where user is already a member
                member_orgs_result = await db.execute(
                    select(OrganizationMember.organization_id).where(
                        and_(
                            OrganizationMember.user_id == uuid.UUID(user_id),
                            OrganizationMember.is_active.is_(True)
                        )
                    )
                )
                member_org_ids = [row[0] for row in member_orgs_result.fetchall()]

                # Step 2: Get all pending, non-expired invitations for this user
                # Using the new composite index: idx_invitations_email_status_expires_created
                query = (
                    select(OrganizationInvitation)
                    .options(
                        joinedload(OrganizationInvitation.organization),
                        joinedload(OrganizationInvitation.invited_by_user)
                    )
                    .where(
                        and_(
                            OrganizationInvitation.invited_email == user_email,
                            OrganizationInvitation.status == "pending",
                            OrganizationInvitation.expires_at > current_time,
                            # Exclude organizations where user is already a member
                            OrganizationInvitation.organization_id.notin_(member_org_ids) if member_org_ids else True
                        )
                    )
                    .order_by(
                        OrganizationInvitation.organization_id,
                        OrganizationInvitation.created_at.desc()
                    )
                )

                result = await db.execute(query)
                all_invitations = result.scalars().all()

                # Step 3: Filter to keep only the latest invitation per organization
                org_invitation_map = {}
                for inv in all_invitations:
                    org_id = str(inv.organization_id)
                    if org_id not in org_invitation_map:
                        # First invitation for this org (already sorted by created_at desc)
                        org_invitation_map[org_id] = inv

                # Step 4: Format response
                invitation_list = []
                for inv in org_invitation_map.values():
                    org = inv.organization
                    inviter = inv.invited_by_user

                    invitation_data = {
                        "id": str(inv.id),
                        "organization": {
                            "id": str(org.id) if org else None,
                            "name": org.name if org else "Unknown Organization",
                            "slug": org.slug if org else None,
                            "domain": org.domain if org else None
                        },
                        "invited_by": {
                            "id": str(inviter.id) if inviter else None,
                            "email": inviter.email if inviter else "Unknown User",
                            "username": inviter.username if inviter else None
                        },
                        "role": inv.role,
                        "status": inv.status,
                        "created_at": inv.created_at.isoformat() if inv.created_at else None,
                        "expires_at": inv.expires_at.isoformat() if inv.expires_at else None,
                        "invitation_message": inv.invitation_message,
                        "days_until_expiry": (inv.expires_at.replace(tzinfo=None) - current_time.replace(tzinfo=None)).days if inv.expires_at else 0
                    }
                    invitation_list.append(invitation_data)

                # Sort by created_at descending for final output
                invitation_list.sort(key=lambda x: x['created_at'], reverse=True)

                return {
                    "success": True,
                    "invitations": invitation_list,
                    "total_count": len(invitation_list)
                }

            except Exception as e:
                logger.error(f"Error getting user pending invitations: {e}", exc_info=True)
                return {
                    "success": False,
                    "error": f"Failed to get user invitations: {str(e)}"
                }

    @staticmethod
    async def update_expired_invitations() -> int:
        """
        Update expired invitations status to 'expired'

        Returns:
            Number of invitations updated
        """
        async with AsyncSessionLocal() as db:
            try:
                current_time = datetime.now(timezone.utc)

                # Find all pending invitations that have expired
                expired_invites_result = await db.execute(
                    select(OrganizationInvitation).where(
                        and_(
                            OrganizationInvitation.status == "pending",
                            OrganizationInvitation.expires_at <= current_time
                        )
                    )
                )
                expired_invites = expired_invites_result.scalars().all()

                updated_count = 0
                for invitation in expired_invites:
                    invitation.status = "expired"
                    updated_count += 1

                if updated_count > 0:
                    await db.commit()
                    logger.info(f"Updated {updated_count} expired invitations")

                return updated_count

            except Exception as e:
                await db.rollback()
                logger.error(f"Error updating expired invitations: {e}", exc_info=True)
                return 0

    @staticmethod
    async def accept_invitation(invitation_id: str, user_email: str) -> Dict[str, Any]:
        """
        Accept an organization invitation

        Args:
            invitation_id: Invitation ID
            user_email: Current user's email (for security verification)

        Returns:
            Dict with operation result
        """
        async with AsyncSessionLocal() as db:
            try:
                # Validate and redeem under the same row lock as the signup path.
                invitation = await db.scalar(
                    select(OrganizationInvitation).where(
                        OrganizationInvitation.id == invitation_id,
                        func.lower(OrganizationInvitation.invited_email) == user_email.lower(),
                        OrganizationInvitation.status == "pending",
                        OrganizationInvitation.expires_at > func.now(),
                    ).with_for_update()
                )
                if invitation is None:
                    return {"success": False, "error": "Invalid or expired invitation"}
                current_time = datetime.now(timezone.utc)
                org = await db.scalar(
                    select(Organization).where(
                        Organization.id == invitation.organization_id,
                        Organization.is_active.is_(True),
                    )
                )
                if org is None:
                    return {"success": False, "error": "Workspace unavailable"}

                # Check if user exists in system
                user_result = await db.execute(
                    select(User).where(User.email == user_email)
                )
                user = user_result.scalar_one_or_none()

                if not user:
                    return {
                        "success": False,
                        "error": "You must be registered to accept invitations"
                    }

                # Check if user is already a member
                existing_member_result = await db.execute(
                    select(OrganizationMember).where(
                        and_(
                            OrganizationMember.user_id == user.id,
                            OrganizationMember.organization_id == invitation.organization_id,
                            OrganizationMember.is_active.is_(True)
                        )
                    )
                )
                existing_member = existing_member_result.scalar_one_or_none()

                if existing_member:
                    # Update invitation status anyway
                    invitation.status = "accepted"
                    invitation.accepted_at = current_time
                    await db.commit()

                    return {
                        "success": False,
                        "error": "You are already a member of this organization"
                    }

                if not await OrganizationService.member_slot_available(db, invitation.organization_id):
                    return {"success": False, "error": "Workspace member limit reached"}
                new_member = OrganizationMember(
                    user_id=user.id,
                    organization_id=invitation.organization_id,
                    role=invitation.role,
                    invited_by=invitation.invited_by_user_id,
                    invited_at=invitation.created_at,
                    joined_at=current_time,
                    is_active=True
                )
                db.add(new_member)

                # Update invitation status
                invitation.status = "accepted"
                invitation.accepted_at = current_time

                await db.commit()

                logger.info(f"✅ INVITATION ACCEPTED - User {user.email} successfully added to org {org.name} ({invitation.organization_id}) as {invitation.role}")

                await redis_client.delete_org_membership_cache(str(user.id), str(invitation.organization_id))
                await redis_client.delete_user_organizations_cache(str(user.id))
                # Log the acceptance
                return {
                    "success": True,
                    "message": f"Successfully joined organization '{org.name}' as {invitation.role}",
                    "organization": {
                        "id": str(org.id),
                        "name": org.name,
                        "slug": org.slug
                    },
                    "role": invitation.role
                }

            except Exception as e:
                await db.rollback()
                logger.error(f"Error accepting invitation: {e}", exc_info=True)
                return {
                    "success": False,
                    "error": "Unable to accept this invitation"
                }

    @staticmethod
    async def reject_invitation(invitation_id: str, user_email: str) -> Dict[str, Any]:
        """
        Reject an organization invitation

        Args:
            invitation_id: Invitation ID
            user_email: Current user's email (for security verification)

        Returns:
            Dict with operation result
        """
        async with AsyncSessionLocal() as db:
            try:
                # Get invitation
                invitation_result = await db.execute(
                    select(OrganizationInvitation).where(
                        OrganizationInvitation.id == invitation_id
                    )
                )
                invitation = invitation_result.scalar_one_or_none()

                if not invitation:
                    return {
                        "success": False,
                        "error": "Invitation not found"
                    }

                # SECURITY CHECK: Only the invited person can reject
                if invitation.invited_email.lower() != user_email.lower():
                    return {
                        "success": False,
                        "error": "You are not authorized to reject this invitation"
                    }

                # Check if invitation is still pending
                if invitation.status != "pending":
                    return {
                        "success": False,
                        "error": f"Invitation is no longer pending (status: {invitation.status})"
                    }

                # Get organization details for logging
                org_result = await db.execute(
                    select(Organization).where(Organization.id == invitation.organization_id)
                )
                org = org_result.scalar_one_or_none()

                # Update invitation status
                invitation.status = "rejected"
                invitation.rejected_at = datetime.utcnow()

                await db.commit()

                # Log the rejection
                return {
                    "success": True,
                    "message": f"Successfully rejected invitation to '{org.name if org else 'Unknown'}'"
                }

            except Exception as e:
                await db.rollback()
                logger.error(f"Error rejecting invitation: {e}", exc_info=True)
                return {
                    "success": False,
                    "error": f"Failed to reject invitation: {str(e)}"
                }

    @staticmethod
    async def update_user_organization_role(
        user_id: str,
        organization_id: str,
        new_role: str,
        updated_by: str
    ) -> bool:
        """Update a user's role in an organization (excluding owner role)"""
        valid_roles = ["admin"]

        # Prevent owner role assignment through this function
        if new_role == "owner":
            raise ValueError("Owner role cannot be assigned through this function. Owner role is only assigned during organization creation.")

        if new_role not in valid_roles:
            raise ValueError(f"Invalid role '{new_role}'. Valid roles are: {', '.join(valid_roles)}")

        async with AsyncSessionLocal() as db:
            try:
                # Check if user exists in organization
                member_result = await db.execute(
                    select(OrganizationMember).where(
                        and_(
                            OrganizationMember.user_id == user_id,
                            OrganizationMember.organization_id == organization_id,
                            OrganizationMember.is_active.is_(True)
                        )
                    )
                )
                member = member_result.scalar_one_or_none()

                if not member:
                    logger.warning(f"User {user_id} not found in organization {organization_id}")
                    return False

                # Prevent changing owner role - owners cannot be demoted
                if member.role == "owner":
                    raise ValueError("Owner role cannot be changed. Owners cannot be demoted through this function.")

                # Update the role
                member.role = new_role
                member.updated_at = datetime.utcnow()

                await db.commit()

                # Invalidate membership and user organizations cache so new role takes effect immediately
                await redis_client.delete_org_membership_cache(user_id, organization_id)
                await redis_client.delete_user_organizations_cache(user_id)

                logger.info(f"Updated user {user_id} role to {new_role} in organization {organization_id} by {updated_by}")
                return True

            except Exception as e:
                await db.rollback()
                logger.error(f"Error updating user organization role: {e}")
                raise
