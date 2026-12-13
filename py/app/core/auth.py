"""Authentication and organization access for local sessions and scoped API keys."""
import hashlib
import jwt
from jwt import InvalidTokenError as JWTError
import ipaddress
import logging
from datetime import datetime, timezone
from fastapi import Depends, HTTPException, status, Request, Query, Header
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import select, and_
from typing import Optional

from ..core.config import settings
from ..core.database import AsyncSessionLocal
from ..models.user import LocalSession
from ..models.user import User
from ..services.organization_service import OrganizationService

logger = logging.getLogger(__name__)

# Security scheme - auto_error=False allows us to handle missing auth ourselves
security = HTTPBearer(auto_error=False)

AUTH_FAILURE_RATE_LIMIT_PER_MIN = 60


def client_ip(request: Request) -> str:
    """Use the ASGI peer. Only the trusted loopback ingress can set proxy headers."""
    if request.client and request.client.host:
        try:
            return str(ipaddress.ip_address(request.client.host))
        except ValueError:
            pass
    return "unknown"


async def _enforce_auth_ip_rate_limit(request: Request, bucket: str, limit: int) -> None:
    """Per-IP sliding-window gate for UNAUTHENTICATED auth attempts.

    Deliberately placed BEFORE any credential validation so that a failed attempt still consumes
    budget — the whole point is that invalid credentials must cost the attacker something. Fails OPEN
    on Redis loss (consistent with every other limiter here) but logs at WARNING so 'the limiter is
    off' and 'nobody is attacking' remain distinguishable in prod.
    """
    from ..core.redis_client import redis_client
    from ..services.rate_limit_service import RateLimitService

    ip = client_ip(request)
    svc = RateLimitService(redis_client)
    allowed, result = await svc.check_and_consume_class(
        bucket,
        [(f"ratelimit:{bucket}:ip:{ip}", limit)],
    )
    if not allowed:
        logger.warning("[auth.ratelimit] %s bucket exhausted ip=%s", bucket, ip)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many authentication attempts. Please slow down.",
            headers={"Retry-After": str(result.retry_after or RateLimitService.WINDOW_SIZE)},
        )


class AuthResult:
    """Authentication result containing user context and auth metadata"""

    def __init__(
        self,
        user_id: str,
        email: str,
        username: str,
        role: str,
        is_active: bool,
        organization_ids: list = None,
        primary_organization_id: str = None,
        current_organization_id: str = None,
        current_organization_role: str = None
    ):
        self.user_id = user_id
        self.email = email
        self.username = username
        self.role = role
        self.is_active = is_active
        self.organization_ids = organization_ids or []
        self.primary_organization_id = primary_organization_id
        self.current_organization_id = current_organization_id
        self.current_organization_role = current_organization_role

        self.auth_method = "jwt"

        # API key specific fields (set when auth_method="api_key")
        self.api_key_id: Optional[str] = None
        self.api_key_org_scope: Optional[str] = None  # If key is scoped to specific org

        # Backward compatibility
        self.organization_id = current_organization_id or primary_organization_id


async def _get_user_from_api_key(
    api_key: str,
    request: Request
) -> Optional[AuthResult]:
    """
    Validate API key and return AuthResult.

    Performs the following checks:
    1. Key exists and is active in database
    2. Key not expired
    3. Rate limits not exceeded (per-key and per-user)
    4. User is active

    Args:
        api_key: The API key (mx_live_...)
        request: FastAPI request for IP address

    Returns:
        AuthResult if valid, None if invalid key
    """
    from ..core.api_key_utils import hash_api_key, extract_key_hint
    from ..core.redis_client import redis_client
    from ..models.user_api_key import UserApiKey
    from ..services.rate_limit_service import RateLimitService

    # Hash the provided key for lookup
    key_hash = hash_api_key(api_key)

    async with AsyncSessionLocal() as db:
        # Look up key by hash
        result = await db.execute(
            select(UserApiKey).where(
                and_(
                    UserApiKey.key_hash == key_hash,
                    UserApiKey.is_active == True
                )
            )
        )
        api_key_record = result.scalar_one_or_none()

        if not api_key_record:
            # Record failure for security monitoring, keyed on the REAL client IP (not the ingress
            rate_limiter = RateLimitService(redis_client)
            ip = client_ip(request)
            key_hint = extract_key_hint(api_key) or "invalid"
            await rate_limiter.record_auth_failure(key_hint, ip)
            logger.warning(f"[auth.api_key] Invalid key attempt: hint={key_hint[:4]}... ip={ip}")
            # Throttle repeated invalid attempts from the same IP. Placed on the INVALID path ONLY,
            # so legitimate api-key traffic (which never reaches this branch) is never affected —
            # unlike a pre-lookup limiter, which would also cap valid multi-key server callers.
            await _enforce_auth_ip_rate_limit(request, "auth_failure", AUTH_FAILURE_RATE_LIMIT_PER_MIN)
            return None

        # Check expiration
        if api_key_record.is_expired:
            logger.warning(
                f"[auth.api_key] Expired key used: {api_key_record.key_hint}..."
            )
            return None

        # Rate limit check
        rate_limiter = RateLimitService(redis_client)
        key_result, user_result = await rate_limiter.check_and_consume(
            str(api_key_record.id),
            str(api_key_record.user_id),
            api_key_record.rate_limit_per_minute
        )

        if not key_result.allowed or not user_result.allowed:
            logger.warning(
                f"[auth.api_key] Rate limit exceeded: key={api_key_record.key_hint}, "
                f"key_remaining={key_result.remaining}, user_remaining={user_result.remaining}"
            )
            # Determine which limit was hit for the error message
            if not key_result.allowed:
                detail = "API key rate limit exceeded"
                retry_after = key_result.retry_after
            else:
                detail = "User rate limit exceeded (across all API keys)"
                retry_after = user_result.retry_after

            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=detail,
                headers={
                    "X-RateLimit-Limit": str(key_result.limit),
                    "X-RateLimit-Remaining": str(key_result.remaining),
                    "X-RateLimit-Reset": str(key_result.reset_at),
                    "Retry-After": str(retry_after or 60)
                }
            )

        # Get user
        user_result = await db.execute(
            select(User).where(User.id == api_key_record.user_id)
        )
        user = user_result.scalar_one_or_none()

        if not user or not user.is_active:
            logger.warning(
                f"[auth.api_key] User inactive or not found for key: {api_key_record.key_hint}"
            )
            return None

        last_ip = client_ip(request)
        api_key_record.last_used_at = datetime.now(timezone.utc)
        if last_ip and last_ip != "unknown":
            api_key_record.last_used_ip = last_ip
        await db.commit()

        # Get user organizations
        # Reuse the session this function already holds (avoids an extra pool
        # checkout in the auth spine; the org list is Redis-cached, so the DB
        # query only runs on a cache miss).
        user_organizations = await OrganizationService.get_user_organizations(str(user.id), db=db)

        organization_ids = [org["id"] for org in user_organizations]
        primary_org_id = None

        if user_organizations:
            # Same logic as JWT auth for primary org selection
            personal_orgs = [
                o for o in user_organizations
                if (
                    not o.get("is_default")
                    and o.get("role") == "owner"
                    and (o.get("name") or "").endswith("'s workspace")
                )
            ]
            if personal_orgs:
                primary_org_id = personal_orgs[0]["id"]
            else:
                default_orgs = [org for org in user_organizations if org.get("is_default")]
                if default_orgs:
                    primary_org_id = default_orgs[0]["id"]
                elif user_organizations:
                    primary_org_id = user_organizations[0]["id"]

        auth_result = AuthResult(
            user_id=str(user.id),
            email=user.email,
            username=user.username,
            role=user.role,
            is_active=user.is_active,
            organization_ids=organization_ids,
            primary_organization_id=primary_org_id,
        )
        auth_result.auth_method = "api_key"
        auth_result.api_key_id = str(api_key_record.id)
        auth_result.api_key_org_scope = (
            str(api_key_record.organization_id)
            if api_key_record.organization_id else None
        )

        logger.debug(
            f"[auth.api_key] Authenticated: user={user.id}, key={api_key_record.key_hint}..."
        )

        return auth_result


def session_digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


async def _get_user_from_jwt(token: str) -> AuthResult:
    """SSR passes the HttpOnly cookie. The browser only receives a short-lived signed token."""
    denied = HTTPException(status_code=401, detail="Sign in to continue")
    if token.startswith("mx_session_"):
        digest = session_digest(token)
    else:
        try:
            claims = jwt.decode(
                token, settings.JWT_SIGNING_KEY, algorithms=["HS256"], audience="modulex-local",
                options={"require": ["exp", "aud", "sid"]},
            )
            digest = claims["sid"]
            if not isinstance(digest, str) or len(digest) != 64:
                raise denied
        except (JWTError, KeyError, ValueError, TypeError):
            raise denied from None
    async with AsyncSessionLocal() as db:
        user = await db.scalar(
            select(User).join(LocalSession, User.id == LocalSession.user_id)
            .where(LocalSession.digest == digest,
                   LocalSession.expires_at > datetime.now(timezone.utc),
                   User.is_active.is_(True))
        )
        if user is None:
            raise denied
        organizations = await OrganizationService.get_user_organizations(str(user.id), db=db)
        ids = [str(org["id"]) for org in organizations]
        primary = next(
            (str(org["id"]) for org in organizations if org.get("role") == "owner"),
            ids[0] if ids else None,
        )
        return AuthResult(
            user_id=str(user.id), email=user.email, username=user.username,
            role=user.role, is_active=True, organization_ids=ids, primary_organization_id=primary,
        )


async def get_current_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security)
) -> AuthResult:
    """
    Get current user from JWT token OR API key.

    Authentication is checked in this order:
    1. Authorization: Bearer header (JWT or API key starting with mx_live_)
    2. X-API-KEY header (API key starting with mx_live_)

    API keys are distinguished from JWTs by the "mx_live_" prefix.

    Args:
        request: FastAPI request
        credentials: Optional Bearer credentials

    Returns:
        AuthResult with user context

    Raises:
        HTTPException: If authentication fails
    """
    try:
        # Priority 1: Check Bearer token
        if credentials and credentials.credentials:
            token = credentials.credentials

            # Check if it's an API key (starts with mx_live_)
            if token.startswith("mx_live_"):
                result = await _get_user_from_api_key(token, request)
                if result:
                    return result
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid API key",
                    headers={"WWW-Authenticate": "Bearer"},
                )

            # Otherwise treat as JWT
            try:
                return await _get_user_from_jwt(token)
            except HTTPException:
                # §1) cannot run unbounded. Valid tokens never reach here, so legitimate users are
                # unaffected; after the per-IP budget is spent the limiter raises 429.
                await _enforce_auth_ip_rate_limit(request, "auth_failure", AUTH_FAILURE_RATE_LIMIT_PER_MIN)
                raise

        # Priority 2: Check X-API-KEY header for user API keys
        api_key = request.headers.get("X-API-KEY")
        if api_key and api_key.startswith("mx_live_"):
            result = await _get_user_from_api_key(api_key, request)
            if result:
                return result
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid API key",
            )

        # No authentication provided
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Provide Authorization: Bearer token or X-API-KEY header.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Authentication error: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )


async def user_auth_required(
    current_user: AuthResult = Depends(get_current_user)
) -> AuthResult:
    """
    Require user authentication only (no organization required).

    Supports both JWT and API key authentication.

    Headers Required (one of):
    - Authorization: Bearer {local_token}
    - Authorization: Bearer {mx_live_api_key}
    - X-API-KEY: {mx_live_api_key}

    Used for endpoints that only need user verification.
    """
    if not current_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user"
        )
    return current_user


async def organization_membership_required(
    request: Request,
    current_user: AuthResult = Depends(get_current_user)
) -> AuthResult:
    """
    Require organization membership (any role: member, admin, owner).
    Gets organization_id from X-Organization-ID header.

    Supports both JWT and API key authentication.

    For API keys with organization scope:
    - Key can only be used for the scoped organization
    - X-Organization-ID must match the API key's scope

    Headers Required:
    - Authorization: Bearer {local_token} OR Bearer {mx_live_api_key}
    - X-Organization-ID: {organization_id}

    Returns:
        AuthResult with current_organization_id and current_organization_role set
    """
    # Get organization_id from header
    organization_id = request.headers.get("X-Organization-ID")

    if not organization_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="X-Organization-ID header is required"
        )

    if not current_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user"
        )

    # Check API key organization scope
    if current_user.auth_method == "api_key" and current_user.api_key_org_scope:
        # API key is scoped to a specific organization
        if current_user.api_key_org_scope != organization_id:
            logger.warning(
                f"[auth.org_member] API key org scope mismatch: "
                f"key_scope={current_user.api_key_org_scope}, "
                f"requested={organization_id}"
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"API key is scoped to a different organization"
            )

    try:
        # Verify membership and get role
        user_role = await OrganizationService.get_user_organization_role(
            current_user.user_id,
            organization_id
        )

        if not user_role:
            logger.warning(
                f"[auth.org_member] Access denied: user={current_user.user_id} "
                f"org={organization_id} - not member"
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"User is not a member of organization {organization_id}"
            )

        # Update current user with organization context
        current_user.current_organization_id = organization_id
        current_user.current_organization_role = user_role
        current_user.organization_id = organization_id  # For backward compatibility

        # traffic uniformly (the structural fix — JWT was previously unthrottled). Stacks org-class
        _ok, _res = True, None
        try:
            from ..services.workspace_policy import workspace_policy
            from ..services.rate_limit_service import RateLimitService
            from ..core.redis_client import redis_client as _rc
            _bundle = workspace_policy()
            _rl = RateLimitService(_rc)
            _checks = _rl.build_checks(
                "api", organization_id, current_user.user_id,
                api_key_id=getattr(current_user, "api_key_id", None),
                entitlements=_bundle,
            )
            _ok, _res = await _rl.check_and_consume_class("api", _checks)
        except Exception as _e:
            logger.debug(f"[auth.org_member] api rate-limit check skipped (fail-open): {_e}")
            _ok, _res = True, None
        if not _ok:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "code": "rate_limited", "layer": "rate", "key": "api",
                    "current": (_res.limit - _res.remaining) if _res else None,
                    "limit": _res.limit if _res else None,
                    "reason": "rate_limit_exceeded",
                },
                headers={
                    "X-RateLimit-Limit": str(_res.limit if _res else 0),
                    "X-RateLimit-Remaining": str(_res.remaining if _res else 0),
                    "X-RateLimit-Reset": str(_res.reset_at if _res else 0),
                    "Retry-After": str((_res.retry_after if _res and _res.retry_after else 60)),
                },
            )

        logger.debug(
            f"[auth.org_member] Access granted: user={current_user.user_id} "
            f"org={organization_id} role={user_role} method={current_user.auth_method}"
        )

        return current_user

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Organization membership verification error: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Organization authorization failed"
        )


async def organization_admin_required(
    request: Request,
    current_user: AuthResult = Depends(get_current_user)
) -> AuthResult:
    """
    Require organization admin or owner role.
    Gets organization_id from X-Organization-ID header.

    Headers Required:
    - Authorization: Bearer {local_token}
    - X-Organization-ID: {organization_id}

    Returns:
        AuthResult with current_organization_id and current_organization_role set
    """
    # First verify membership
    auth_user = await organization_membership_required(request, current_user)

    # Then verify admin/owner role
    if auth_user.current_organization_role not in ["owner", "admin"]:
        logger.warning(
            f"[auth.org_admin] Access denied: user={auth_user.user_id} "
            f"org={auth_user.current_organization_id} role={auth_user.current_organization_role}"
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Admin or owner role required in organization {auth_user.current_organization_id}"
        )

    logger.debug(
        f"[auth.org_admin] Access granted: user={auth_user.user_id} "
        f"org={auth_user.current_organization_id} role={auth_user.current_organization_role}"
    )

    return auth_user


async def organization_owner_required(
    request: Request,
    current_user: AuthResult = Depends(get_current_user)
) -> AuthResult:
    """
    Require organization owner role.
    Gets organization_id from X-Organization-ID header.

    Headers Required:
    - Authorization: Bearer {local_token}
    - X-Organization-ID: {organization_id}

    Returns:
        AuthResult with current_organization_id and current_organization_role set
    """
    # First verify membership
    auth_user = await organization_membership_required(request, current_user)

    # Check owner role
    if auth_user.current_organization_role != "owner":
        logger.warning(
            f"[auth.org_owner] Access denied: user={auth_user.user_id} "
            f"org={auth_user.current_organization_id} role={auth_user.current_organization_role}"
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Owner role required in organization {auth_user.current_organization_id}"
        )

    logger.debug(
        f"[auth.org_owner] Access granted: user={auth_user.user_id} "
        f"org={auth_user.current_organization_id} role={auth_user.current_organization_role}"
    )

    return auth_user


async def organization_member_management_required(
    request: Request,
    current_user: AuthResult = Depends(get_current_user)
) -> AuthResult:
    """Owner-only gate for member-management mutations (defense in depth).

    Invite / remove-member / cancel-invite / reinvite are OWNER-ONLY — admins are
    denied. This is deliberately distinct from `organization_owner_required` (used
    by billing/dashboard) so the 403 body is member-management specific, and from
    `organization_admin_required` (admin-or-owner, used by ~6 unrelated endpoints
    we must NOT tighten). All five member-management routes share THIS one guard,
    so there is no per-route drift.

    Role is resolved by `organization_membership_required` against the active org
    (X-Organization-ID). Each calling route additionally re-validates that the org
    in its path/body matches that active org, so the owner check always lands on
    the org the action actually targets — not merely an org the caller belongs to.

    Headers Required:
    - Authorization: Bearer {local_token}
    - X-Organization-ID: {organization_id}
    """
    # First verify membership (resolves current_organization_role for the target org)
    auth_user = await organization_membership_required(request, current_user)

    # Owner-only — compare case-insensitively; admins are explicitly denied here.
    if (auth_user.current_organization_role or "").lower() != "owner":
        logger.warning(
            f"[auth.org_member_mgmt] Access denied: user={auth_user.user_id} "
            f"org={auth_user.current_organization_id} role={auth_user.current_organization_role} "
            f"- member management is owner-only"
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the organization owner can manage members."
        )

    logger.debug(
        f"[auth.org_member_mgmt] Access granted: user={auth_user.user_id} "
        f"org={auth_user.current_organization_id} role={auth_user.current_organization_role}"
    )

    return auth_user
