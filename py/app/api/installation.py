"""Installation-wide user management, independent of the currently selected workspace."""
from datetime import datetime, timedelta, timezone
import secrets
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import func, select, text, update

from ..core.auth import AuthResult, instance_admin_required, session_digest
from ..core.database import AsyncSessionLocal
from ..models.organization import Organization, OrganizationInvitation, OrganizationMember
from ..models.user import User
from ..services.organization_service import OrganizationService
from .local_auth import same_origin

router = APIRouter(prefix="/local", dependencies=[Depends(same_origin), Depends(instance_admin_required)])


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workspaces: set[UUID]


class Invitation(Assignment):
    email: EmailStr
    workspaces: set[UUID] = Field(min_length=1)


class Changes(Assignment):
    active: bool


async def check_spaces(db, selected, added):
    if not selected:
        return
    valid = set(await db.scalars(select(Organization.id).where(
        Organization.id.in_(selected), Organization.is_active.is_(True))))
    if valid != selected:
        raise HTTPException(409, "Refresh the list of workspaces.")
    for space in sorted(added):
        if not await OrganizationService.member_slot_available(db, space):
            raise HTTPException(409, "A selected workspace is full.")


@router.get("/users")
async def directory():
    async with AsyncSessionLocal() as db:
        spaces = await db.execute(select(Organization.id, Organization.name).where(
            Organization.is_active.is_(True)).order_by(Organization.name))
        memberships = {}
        for uid, oid in await db.execute(select(OrganizationMember.user_id, OrganizationMember.organization_id)
                                         .where(OrganizationMember.is_active.is_(True))):
            memberships.setdefault(uid, []).append(oid)
        users = await db.execute(select(User.id, User.email, User.role, User.is_active).order_by(User.email))
        pending = await db.scalars(select(OrganizationInvitation).where(
            OrganizationInvitation.status == "pending", OrganizationInvitation.expires_at > func.now()
        ).order_by(OrganizationInvitation.created_at.desc()))
        return {
            "workspaces": [{"id": oid, "name": name} for oid, name in spaces],
            "users": [{"id": uid, "email": email, "admin": role == "INSTANCE_ADMIN",
                       "active": active, "workspaces": memberships.get(uid, [])}
                      for uid, email, role, active in users],
            "pending": [{"id": inv.id, "email": inv.invited_email, "expires": inv.expires_at,
                         "workspaces": (inv.invitation_metadata or {}).get("workspaces", [inv.organization_id])}
                        for inv in pending],
        }


@router.post("/invitations")
async def invite(body: Invitation, admin: AuthResult = Depends(instance_admin_required)):
    email = str(body.email).lower()
    async with AsyncSessionLocal() as db, db.begin():
        await db.execute(text("SELECT pg_advisory_xact_lock(991003)"))
        if await db.scalar(select(User.id).where(func.lower(User.email) == email)):
            raise HTTPException(409, "This person has an account. Edit their access instead.")
        await check_spaces(db, body.workspaces, body.workspaces)
        await db.execute(update(OrganizationInvitation).where(
            OrganizationInvitation.invited_email == email, OrganizationInvitation.status == "pending"
        ).values(status="canceled", canceled_at=func.now()))
        code = secrets.token_urlsafe(32)
        expires = datetime.now(timezone.utc) + timedelta(hours=24)
        db.add(OrganizationInvitation(
            organization_id=min(body.workspaces), invited_by_user_id=UUID(admin.user_id),
            invited_email=email, role="admin", status="pending", expires_at=expires,
            invitation_token=session_digest(code),
            invitation_metadata={"workspaces": sorted(map(str, body.workspaces))},
        ))
    return {"token": code, "expires": expires}


@router.delete("/invitations/{invitation_id}")
async def cancel(invitation_id: UUID):
    async with AsyncSessionLocal() as db, db.begin():
        canceled = await db.scalar(update(OrganizationInvitation).where(
            OrganizationInvitation.id == invitation_id, OrganizationInvitation.status == "pending"
        ).values(status="canceled", canceled_at=func.now()).returning(OrganizationInvitation.id))
        if not canceled:
            raise HTTPException(409, "Invitation already closed.")
    return {"success": True}


@router.put("/users/{user_id}")
async def set_access(user_id: UUID, body: Changes):
    async with AsyncSessionLocal() as db, db.begin():
        await db.execute(text("SELECT pg_advisory_xact_lock(991003)"))
        user = await db.scalar(select(User).where(User.id == user_id).with_for_update())
        if not user:
            raise HTTPException(404, "Account not found.")
        if user.role == "INSTANCE_ADMIN":
            raise HTTPException(403, "Administrator access cannot be changed here.")
        memberships = list(await db.scalars(select(OrganizationMember).where(
            OrganizationMember.user_id == user_id).with_for_update()))
        current = {m.organization_id for m in memberships if m.is_active}
        added, removed = body.workspaces - current, current - body.workspaces
        await check_spaces(db, body.workspaces, added)
        for m in memberships:
            if m.organization_id not in body.workspaces or not m.is_active:
                await db.delete(m)
        await db.flush()
        # Workspace "admin" is the legacy editable membership. Installation rights
        # are never derived from this field.
        for oid in added:
            db.add(OrganizationMember(organization_id=oid, user_id=user_id, role="admin", is_active=True))
        user.is_active = body.active
        await db.execute(update(OrganizationInvitation).where(
            OrganizationInvitation.invited_email == user.email, OrganizationInvitation.status == "pending"
        ).values(status="canceled", canceled_at=func.now()))
        await OrganizationService.revoke_access(
            db, user_id, removed, revoke_all=not body.active or not body.workspaces
        )
    return {"success": True}
