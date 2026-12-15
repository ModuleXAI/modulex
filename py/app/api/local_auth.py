"""Local sign-in and administrator-issued invitation redemption."""
import asyncio
from datetime import datetime, timedelta, timezone
from uuid import UUID
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
import jwt
from pydantic import BaseModel, EmailStr, Field, SecretStr
from sqlalchemy import delete, func, select, text

from ..core.auth import _enforce_auth_ip_rate_limit, _get_user_from_jwt, session_digest
from ..core.config import settings
from ..core.database import AsyncSessionLocal
from ..models.organization import Organization, OrganizationInvitation, OrganizationMember
from ..models.user import LocalSession, User
from ..services.organization_service import OrganizationService

COOKIE = "mx_session"
LIFETIME = timedelta(days=7)
HASHER = PasswordHasher()
DUMMY_HASH = HASHER.hash(secrets.token_urlsafe(32))
HASH_SLOTS = asyncio.Semaphore(2)


async def same_origin(request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    if request.method != "GET" and request.headers.get("origin") != settings.FRONTEND_URL.rstrip("/"):
        raise HTTPException(403, "Use the configured application origin")


router = APIRouter(prefix="/local", dependencies=[Depends(same_origin)])


class Login(BaseModel):
    email: EmailStr
    password: SecretStr = Field(min_length=1, max_length=512)


class Signup(Login):
    password: SecretStr = Field(min_length=12, max_length=512)
    code: SecretStr = Field(min_length=1, max_length=256)


@router.get("/status")
async def status():
    async with AsyncSessionLocal() as db:
        admin = await db.scalar(select(User.id).where(User.role == "INSTANCE_ADMIN", User.is_active.is_(True)))
        return {"needsSetup": admin is None}


async def new_session(db, user: User, response: Response):
    now = datetime.now(timezone.utc)
    token = "mx_session_" + secrets.token_urlsafe(32)
    await db.execute(delete(LocalSession).where(LocalSession.expires_at <= now))
    db.add(LocalSession(digest=session_digest(token), user_id=user.id, expires_at=now + LIFETIME))
    await db.commit()
    response.set_cookie(COOKIE, token, max_age=int(LIFETIME.total_seconds()), path="/",
                        secure=settings.FRONTEND_URL.startswith("https://"), httponly=True,
                        samesite="lax")
    return {"success": True}


@router.post("/register")
async def register(body: Signup, request: Request, response: Response):
    await _enforce_auth_ip_rate_limit(request, "local_registration", 12)
    email = str(body.email).lower()
    if not body.password.get_secret_value().strip():
        raise HTTPException(422, "Enter a password")
    code = body.code.get_secret_value().strip()
    denied = HTTPException(403, "Invalid or expired invitation")
    async with AsyncSessionLocal() as db:
        # Only a live invitation from the installation administrator can create a user.
        await db.execute(text("SELECT pg_advisory_xact_lock(991003)"))
        invite = await db.scalar(select(OrganizationInvitation).join(
            User, User.id == OrganizationInvitation.invited_by_user_id
        ).where(
            User.role == "INSTANCE_ADMIN", User.is_active.is_(True),
            OrganizationInvitation.invitation_token == session_digest(code),
            func.lower(OrganizationInvitation.invited_email) == email,
            OrganizationInvitation.status == "pending",
            OrganizationInvitation.expires_at > func.now(),
        ).with_for_update(of=OrganizationInvitation))
        if not invite or await db.scalar(select(User.id).where(func.lower(User.email) == email)):
            raise denied
        targets = {UUID(w) for w in (invite.invitation_metadata or {}).get("workspaces", [str(invite.organization_id)])}
        active = set(await db.scalars(select(Organization.id).where(
            Organization.id.in_(targets), Organization.is_active.is_(True))))
        if not targets or targets != active:
            raise denied
        for oid in sorted(targets):
            if not await OrganizationService.member_slot_available(db, oid):
                raise HTTPException(403, "Workspace member limit reached")
        async with HASH_SLOTS:
            encoded = await asyncio.to_thread(HASHER.hash, body.password.get_secret_value())
        user = User(email=email, username=email.split("@")[0], password_hash=encoded)
        db.add(user)
        await db.flush()
        now = datetime.now(timezone.utc)
        for oid in targets:
            db.add(OrganizationMember(
                organization_id=oid, user_id=user.id, role="admin",
                invited_by=invite.invited_by_user_id, invited_at=invite.created_at, joined_at=now,
                is_active=True,
            ))
        invite.invited_user_id = user.id
        invite.status = "accepted"
        invite.accepted_at = now
        return await new_session(db, user, response)


@router.post("/login")
async def login(body: Login, request: Request, response: Response):
    await _enforce_auth_ip_rate_limit(request, "local_login", 20)
    async with AsyncSessionLocal() as db:
        admin_ready = await db.scalar(select(User.id).where(User.role == "INSTANCE_ADMIN", User.is_active.is_(True)))
        user = await db.scalar(select(User).where(User.email == str(body.email).lower())) if admin_ready else None
        async with HASH_SLOTS:
            try:
                await asyncio.to_thread(HASHER.verify, user.password_hash if user else DUMMY_HASH,
                                        body.password.get_secret_value())
            except VerificationError:
                raise HTTPException(401, "Invalid email or password") from None
        if not user or not user.is_active:
            raise HTTPException(401, "Invalid email or password")
        # Serialize session creation with disabling an account or removing its last assignment.
        verified_hash = user.password_hash
        await db.refresh(user, with_for_update=True)
        if user.password_hash != verified_hash or not user.is_active or (user.role != "INSTANCE_ADMIN" and not await db.scalar(
            select(OrganizationMember.id).join(Organization).where(
                OrganizationMember.user_id == user.id, OrganizationMember.is_active.is_(True),
                Organization.is_active.is_(True)).limit(1))):
            raise HTTPException(401, "Invalid email or password")
        return await new_session(db, user, response)


@router.post("/token")
async def access_token(request: Request):
    cookie = request.cookies.get(COOKIE, "")
    if not cookie.startswith("mx_session_"):
        raise HTTPException(401, "Sign in to continue")
    user = await _get_user_from_jwt(cookie)
    token = jwt.encode(
        {"sid": session_digest(cookie), "sub": user.user_id, "aud": "modulex-local",
         "exp": datetime.now(timezone.utc) + timedelta(minutes=5)},
        settings.JWT_SIGNING_KEY, algorithm="HS256",
    )
    return {"token": token}


@router.post("/logout")
async def logout(request: Request, response: Response):
    digest = session_digest(request.cookies.get(COOKIE, ""))
    async with AsyncSessionLocal() as db:
        await db.execute(delete(LocalSession).where(LocalSession.digest == digest))
        await db.commit()
    response.delete_cookie(COOKIE, path="/", secure=settings.FRONTEND_URL.startswith("https://"),
                           httponly=True, samesite="lax")
    return {"success": True}
