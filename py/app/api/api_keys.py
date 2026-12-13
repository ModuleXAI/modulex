"""
API Keys Router

Endpoints for managing user API keys for programmatic access.

API keys can be used instead of JWT tokens for authentication.
Keys are user-owned and can optionally be scoped to specific organizations.
"""
from typing import Optional, List
from datetime import datetime
from fastapi import APIRouter, HTTPException, Depends, Query, Path
from pydantic import BaseModel, ConfigDict, Field

from ..core.auth import user_auth_required, AuthResult
from ..services.api_key_service import ApiKeyService, ApiKeyServiceError

router = APIRouter(prefix="/api-keys", tags=["API Keys"])


# ============================================
# Request Models
# ============================================

class CreateApiKeyRequest(BaseModel):
    """Request to create a new API key"""

    name: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Friendly name for the key (e.g., 'Production Server', 'CI/CD Pipeline')"
    )
    organization_id: Optional[str] = Field(
        None,
        description="Scope key to specific organization. If null, key works for all user's organizations."
    )
    expires_at: Optional[datetime] = Field(
        None,
        description="Expiration datetime (ISO 8601). If null, key never expires."
    )
    rate_limit_per_minute: int = Field(
        60,
        ge=1,
        le=1000,
        description="Maximum requests per minute for this key (1-1000)"
    )

    model_config = ConfigDict(json_schema_extra={
            "example": {
                "name": "Production API Key",
                "organization_id": None,
                "expires_at": None,
                "rate_limit_per_minute": 60
            }
        })


# ============================================
# Response Models
# ============================================

class ApiKeyResponse(BaseModel):
    """API key details (without the secret key)"""

    id: str
    name: str
    key_hint: str = Field(..., description="First 8 characters of the key for identification")
    masked_key: str = Field(..., description="Masked key for display (mx_live_XXXX****)")
    organization_id: Optional[str] = Field(None, description="Organization scope (null = all orgs)")
    expires_at: Optional[str] = Field(None, description="Expiration datetime (ISO 8601)")
    is_expired: bool = Field(..., description="Whether key is expired")
    is_active: bool = Field(..., description="Whether key is active (not revoked)")
    rate_limit_per_minute: int
    last_used_at: Optional[str] = Field(None, description="Last usage datetime")
    created_at: str
    revoked_at: Optional[str] = Field(None, description="Revocation datetime (if revoked)")

    model_config = ConfigDict(json_schema_extra={
            "example": {
                "id": "550e8400-e29b-41d4-a716-446655440000",
                "name": "Production API Key",
                "key_hint": "<HINT>",
                "masked_key": "mx_live_<HINT>********",
                "organization_id": None,
                "expires_at": None,
                "is_expired": False,
                "is_active": True,
                "rate_limit_per_minute": 60,
                "last_used_at": "2026-01-01T12:00:00Z",
                "created_at": "2026-01-01T10:00:00Z",
                "revoked_at": None
            }
        })


class CreateApiKeyResponse(ApiKeyResponse):
    """
    Response after creating an API key.

    IMPORTANT: The 'key' field contains the full API key and is ONLY
    returned in this response. Save it securely - it cannot be retrieved later.
    """

    key: str = Field(
        ...,
        description="Full API key (shown ONLY ONCE). Save this securely!"
    )

    model_config = ConfigDict(json_schema_extra={
            "example": {
                "id": "550e8400-e29b-41d4-a716-446655440000",
                "name": "Production API Key",
                "key": "mx_live_<YOUR_API_KEY>",
                "key_hint": "<HINT>",
                "masked_key": "mx_live_<HINT>********",
                "organization_id": None,
                "expires_at": None,
                "is_expired": False,
                "is_active": True,
                "rate_limit_per_minute": 60,
                "last_used_at": None,
                "created_at": "2026-01-01T10:00:00Z",
                "revoked_at": None
            }
        })


class ApiKeyListResponse(BaseModel):
    """Response for listing API keys"""

    keys: List[ApiKeyResponse]
    total: int
    max_keys: int = Field(..., description="Maximum keys allowed per user")


class RevokeApiKeyResponse(BaseModel):
    """Response after revoking an API key"""

    success: bool
    message: str


# ============================================
# Endpoints
# ============================================

@router.post("", response_model=CreateApiKeyResponse, status_code=201)
async def create_api_key(
    request: CreateApiKeyRequest,
    current_user: AuthResult = Depends(user_auth_required)
):
    """
    Create a new API key.

    **IMPORTANT**: The full API key is returned ONLY in this response.
    Save it securely - it cannot be retrieved later!

    ## Organization Scope
    - If `organization_id` is provided, the key only works for that organization
    - If `null`, the key works for all organizations the user is a member of

    ## Expiration
    - If `expires_at` is provided, the key expires at that time
    - If `null`, the key never expires

    ## Rate Limiting
    - Each key has its own rate limit (default: 60 requests/minute)
    - There's also a per-user aggregate limit across all keys

    ## Usage
    After creation, use the key in one of these ways:
    ```
    Authorization: Bearer mx_live_...
    ```
    or
    ```
    X-API-KEY: mx_live_...
    ```
    """
    try:
        result = await ApiKeyService.create_api_key(
            user_id=current_user.user_id,
            name=request.name,
            organization_id=request.organization_id,
            expires_at=request.expires_at,
            rate_limit_per_minute=request.rate_limit_per_minute
        )
        # Add is_expired field
        result["is_expired"] = False
        return result
    except ApiKeyServiceError as e:
        raise HTTPException(
            status_code=400,
            detail={"message": e.message, "code": e.code}
        )


@router.get("", response_model=ApiKeyListResponse)
async def list_api_keys(
    include_revoked: bool = Query(
        False,
        description="Include revoked keys in the response"
    ),
    current_user: AuthResult = Depends(user_auth_required)
):
    """
    List all API keys for the current user.

    Returns masked keys only - the full key is never shown after creation.
    """
    from ..core.config import settings

    keys = await ApiKeyService.list_user_keys(
        user_id=current_user.user_id,
        include_revoked=include_revoked
    )

    return {
        "keys": keys,
        "total": len(keys),
        "max_keys": settings.API_KEY_MAX_PER_USER
    }


@router.get("/{key_id}", response_model=ApiKeyResponse)
async def get_api_key(
    key_id: str = Path(..., description="API key UUID"),
    current_user: AuthResult = Depends(user_auth_required)
):
    """
    Get details of a specific API key.

    Note: The full key is never returned - only the masked version.
    """
    result = await ApiKeyService.get_key_details(
        key_id=key_id,
        user_id=current_user.user_id
    )

    if not result:
        raise HTTPException(
            status_code=404,
            detail="API key not found"
        )

    return result


@router.delete("/{key_id}", response_model=RevokeApiKeyResponse)
async def revoke_api_key(
    key_id: str = Path(..., description="API key UUID"),
    current_user: AuthResult = Depends(user_auth_required)
):
    """
    Revoke an API key.

    **This action is permanent** - revoked keys cannot be restored.
    The key will immediately stop working for authentication.

    The key record is kept for audit purposes.
    """
    try:
        success = await ApiKeyService.revoke_key(
            key_id=key_id,
            user_id=current_user.user_id
        )

        if not success:
            raise HTTPException(
                status_code=404,
                detail="API key not found or already revoked"
            )

        return {
            "success": True,
            "message": "API key has been revoked successfully"
        }
    except ApiKeyServiceError as e:
        raise HTTPException(
            status_code=400,
            detail={"message": e.message, "code": e.code}
        )
