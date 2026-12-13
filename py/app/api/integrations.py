"""
Integrations Router

Provides endpoints for browsing and discovering available integrations.
These endpoints use integration JSON schemas for display purposes only.

Endpoints:
- GET /integrations/browse - Browse all integrations with filters
- GET /integrations/tools - List tool integrations
- GET /integrations/llm-providers - List LLM provider integrations
- GET /integrations/{integration_name} - Get specific integration details
"""

from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Query, HTTPException, Depends, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.services.integration_loader import (
    get_integration_loader,
    IntegrationLoader,
    IntegrationNotFoundError
)
from app.core.database import get_db
from app.core.redis_client import redis_client
from app.models.credential import ModuleXOAuthProvider
from app.core.auth import organization_admin_required, AuthResult


router = APIRouter(prefix="/integrations", tags=["integrations"])


# ==================== Response Models ====================

class IntegrationMetadata(BaseModel):
    """Integration metadata for list responses"""
    name: str
    display_name: str
    description: str
    logo: Optional[str] = None
    app_url: Optional[str] = None
    docs_url: Optional[str] = None
    categories: List[str] = []
    integration_type: str
    version: Optional[str] = None
    status: str = "active"
    recommended: bool = False
    actions: Optional[List[Dict[str, Any]]] = None  # Tool actions with parameters
    models: Optional[List[Dict[str, Any]]] = None   # LLM provider models
    auth_schemas: Optional[List[Dict[str, Any]]] = None  # Auth requirements


class IntegrationDetail(BaseModel):
    """Detailed integration information"""
    name: str
    display_name: str
    description: str
    logo: Optional[str] = None
    app_url: Optional[str] = None
    docs_url: Optional[str] = None
    categories: List[str] = []
    integration_type: str
    version: Optional[str] = None
    auth_schemas: List[Dict[str, Any]] = []
    actions: Optional[List[Dict[str, Any]]] = None  # For tools
    models: Optional[List[Dict[str, Any]]] = None   # For LLM providers
    features: Optional[List[str]] = None
    metadata: Optional[Dict[str, Any]] = None


class BrowseResponse(BaseModel):
    """Response for browse endpoint"""
    integrations: List[IntegrationMetadata]
    total: int
    page: int
    page_size: int
    has_more: bool


# ==================== Dependencies ====================

def get_loader() -> IntegrationLoader:
    """Get integration loader instance"""
    return get_integration_loader()


# ==================== Helper Functions ====================

async def enrich_auth_schemas_with_oauth_support(
    auth_schemas: List[Dict[str, Any]],
    integration_name: str,
    db: AsyncSession
) -> List[Dict[str, Any]]:
    """
    Enrich auth schemas with OAuth support information from database.

    Checks if ModuleX OAuth provider exists for this tool in modulex_oauth_providers table.
    """
    if not auth_schemas:
        return auth_schemas

    enriched_schemas = []

    for schema in auth_schemas:
        enriched_schema = schema.copy()

        # Only check for oauth2 type
        if schema.get("auth_type") == "oauth2":
            # Check if ModuleX OAuth provider exists for this tool
            result = await db.execute(
                select(ModuleXOAuthProvider).where(
                    ModuleXOAuthProvider.provider_name == integration_name
                )
            )
            provider = result.scalar_one_or_none()

            # Add support flags based on database
            enriched_schema["supports_modulex_oauth"] = provider is not None
            enriched_schema["supports_custom_oauth"] = True  # Always true

        enriched_schemas.append(enriched_schema)

    return enriched_schemas


# ==================== Endpoints ====================

@router.get("/browse", response_model=BrowseResponse)
async def browse_integrations(
    request: Request,
    category: Optional[str] = Query(None, description="Filter by category"),
    type: Optional[str] = Query(None, description="Filter by type: tool or llm_provider"),
    auth_type: Optional[str] = Query(None, description="Filter by auth_type in auth_schemas (e.g., 'api_key', 'oauth2')"),
    search: Optional[str] = Query(None, description="Search in name/description"),
    include_details: bool = Query(True, description="Include actions, models and auth_schemas in response. Set to false for lighter responses."),
    paginate: bool = Query(True, description="Enable pagination. Set to false to return all results at once."),
    page: int = Query(1, ge=1, description="Page number (ignored if paginate=false)"),
    page_size: int = Query(50, ge=1, le=100, description="Items per page (ignored if paginate=false)"),
    current_user: AuthResult = Depends(organization_admin_required),
    loader: IntegrationLoader = Depends(get_loader)
):
    """
    Browse all available integrations with filtering and pagination.

    Requires:
    - Authorization: Bearer <session token>
    - X-Organization-ID: <organization_id>

    Query Parameters:
    - category: Filter by category (e.g., 'search', 'ai', 'vector-database')
    - type: Filter by integration type ('tool' or 'llm_provider')
    - auth_type: Filter by supported auth type ('api_key', 'oauth2', 'bearer_token')
    - search: Search in name/description
    - include_details: Include actions, models and auth_schemas (default: true). Set to false for lighter responses.
    - paginate: Enable pagination (default: true). Set to false to return all results at once.
    - page: Page number (default: 1, ignored if paginate=false)
    - page_size: Items per page (default: 50, max: 100, ignored if paginate=false)

    Returns integration metadata. When include_details=true, also includes actions, models and auth schemas.
    """
    # Try to get from cache first (global cache, not user-specific)
    cached_response = await redis_client.get_integration_browse_cache(
        category=category,
        integration_type=type,
        auth_type=auth_type,
        search=search,
        include_details=include_details,
        paginate=paginate,
        page=page,
        page_size=page_size
    )

    if cached_response:
        return cached_response

    # Cache miss - fetch from database.
    # auth_type filtering needs auth_schemas, so we must pull details whenever
    # the caller asked for them OR we need them to evaluate the filter.
    needs_details = include_details or auth_type is not None
    integrations_meta = await loader.list_integrations(
        category=category,
        include_details=needs_details,
    )

    # Filter by type if specified
    if type:
        integrations_meta = [
            i for i in integrations_meta
            if i["integration_type"] == type
        ]

    # Filter by auth_type if specified (uses auth_schemas already on each row)
    if auth_type:
        integrations_meta = [
            i for i in integrations_meta
            if any(
                isinstance(schema, dict) and schema.get("auth_type") == auth_type
                for schema in (i.get("auth_schemas") or [])
            )
        ]

    # Search if query provided
    if search:
        search_lower = search.lower()
        integrations_meta = [
            i for i in integrations_meta
            if search_lower in i["name"].lower()
            or search_lower in i["display_name"].lower()
            or search_lower in i["description"].lower()
        ]

    # Calculate pagination
    total = len(integrations_meta)

    # Store original values for cache key
    original_page = page
    original_page_size = page_size

    if paginate:
        start = (page - 1) * page_size
        end = start + page_size
        page_items = integrations_meta[start:end]
        has_more = end < total
    else:
        # Return all results without pagination
        page_items = integrations_meta
        page = 1
        page_size = total
        has_more = False

    # If details were only pulled to satisfy the auth_type filter (not requested
    # by the caller), strip them back out so the response stays lightweight.
    if not include_details and needs_details:
        page_items = [
            {k: v for k, v in item.items() if k not in ("actions", "models", "auth_schemas")}
            for item in page_items
        ]

    response = {
        "integrations": page_items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "has_more": has_more
    }

    # Cache the response (10 minutes TTL)
    await redis_client.set_integration_browse_cache(
        data=response,
        category=category,
        integration_type=type,
        auth_type=auth_type,
        search=search,
        include_details=include_details,
        paginate=paginate,
        page=original_page,
        page_size=original_page_size
    )

    return response


@router.get("/tools", response_model=List[IntegrationMetadata])
async def list_tools(
    request: Request,
    category: Optional[str] = Query(None, description="Filter by category"),
    current_user: AuthResult = Depends(organization_admin_required),
    loader: IntegrationLoader = Depends(get_loader)
):
    """
    List all tool integrations.

    Requires:
    - Authorization: Bearer <session token>
    - X-Organization-ID: <organization_id>

    Returns only integrations with type 'tool'.
    """
    integrations = await loader.list_integrations(category=category)

    # Filter to tools only
    tools = [
        i for i in integrations
        if i["integration_type"] == "tool"
    ]

    return tools


@router.get("/llm-providers", response_model=List[IntegrationMetadata])
async def list_llm_providers(
    request: Request,
    category: Optional[str] = Query(None, description="Filter by category"),
    current_user: AuthResult = Depends(organization_admin_required),
    loader: IntegrationLoader = Depends(get_loader)
):
    """
    List all LLM provider integrations.

    Requires:
    - Authorization: Bearer <session token>
    - X-Organization-ID: <organization_id>

    Returns only integrations with type 'llm_provider'.
    """
    integrations = await loader.list_integrations(category=category)

    # Filter to LLM providers only
    llm_providers = [
        i for i in integrations
        if i["integration_type"] == "llm_provider"
    ]

    return llm_providers


@router.get("/llm-providers/{provider_name}", response_model=IntegrationDetail)
async def get_llm_provider_detail(
    request: Request,
    provider_name: str,
    current_user: AuthResult = Depends(organization_admin_required),
    loader: IntegrationLoader = Depends(get_loader),
    db: AsyncSession = Depends(get_db)
):
    """
    Get detailed information about a specific LLM provider.

    Requires:
    - Authorization: Bearer <session token>
    - X-Organization-ID: <organization_id>

    Same as /{integration_name} but validates it's an LLM provider.
    Includes OAuth support information from database.
    """
    try:
        integration = await loader.get_integration(provider_name)

        if integration.get("integration_type") != "llm_provider":
            raise HTTPException(
                status_code=400,
                detail=f"{provider_name} is not an LLM provider"
            )

        # Enrich auth schemas with OAuth support from database
        auth_schemas = await enrich_auth_schemas_with_oauth_support(
            integration.get("auth_schemas", []),
            provider_name,
            db
        )

        return {
            "name": integration.get("name"),
            "display_name": integration.get("display_name"),
            "description": integration.get("description"),
            "logo": integration.get("logo"),
            "app_url": integration.get("app_url"),
            "docs_url": integration.get("docs_url"),
            "categories": integration.get("categories", []),
            "integration_type": integration.get("integration_type"),
            "version": integration.get("version"),
            "auth_schemas": auth_schemas,
            "models": integration.get("models"),
            "features": integration.get("features"),
            "metadata": integration.get("metadata")
        }

    except IntegrationNotFoundError:
        raise HTTPException(
            status_code=404,
            detail=f"LLM provider not found: {provider_name}"
        )


@router.get("/tools/{integration_name}", response_model=IntegrationDetail)
async def get_tool_detail(
    request: Request,
    integration_name: str,
    current_user: AuthResult = Depends(organization_admin_required),
    loader: IntegrationLoader = Depends(get_loader),
    db: AsyncSession = Depends(get_db)
):
    """
    Get detailed information about a specific tool integration.

    Requires:
    - Authorization: Bearer <session token>
    - X-Organization-ID: <organization_id>

    Same as /{integration_name} but validates it's a tool.
    """
    try:
        integration = await loader.get_integration(integration_name)

        if integration.get("integration_type") != "tool":
            raise HTTPException(
                status_code=400,
                detail=f"{integration_name} is not a tool integration"
            )

        # Enrich auth schemas with OAuth support from database
        auth_schemas = await enrich_auth_schemas_with_oauth_support(
            integration.get("auth_schemas", []),
            integration_name,
            db
        )

        return {
            "name": integration.get("name"),
            "display_name": integration.get("display_name"),
            "description": integration.get("description"),
            "logo": integration.get("logo"),
            "app_url": integration.get("app_url"),
            "docs_url": integration.get("docs_url"),
            "categories": integration.get("categories", []),
            "integration_type": integration.get("integration_type"),
            "version": integration.get("version"),
            "auth_schemas": auth_schemas,
            "actions": integration.get("actions"),
            "features": integration.get("features"),
            "metadata": integration.get("metadata")
        }

    except IntegrationNotFoundError:
        raise HTTPException(
            status_code=404,
            detail=f"Tool not found: {integration_name}"
        )


@router.get("/{integration_name}", response_model=IntegrationDetail)
async def get_integration_detail(
    request: Request,
    integration_name: str,
    current_user: AuthResult = Depends(organization_admin_required),
    loader: IntegrationLoader = Depends(get_loader)
):
    """
    Get detailed information about a specific integration.

    Requires:
    - Authorization: Bearer <session token>
    - X-Organization-ID: <organization_id>

    Includes auth schemas, actions/models, and features.

    NOTE: This is a generic endpoint. For better validation and OAuth support,
    use /tools/{integration_name} or /llm-providers/{provider_name} instead.
    """
    try:
        integration = await loader.get_integration(integration_name)

        return {
            "name": integration.get("name"),
            "display_name": integration.get("display_name"),
            "description": integration.get("description"),
            "logo": integration.get("logo"),
            "app_url": integration.get("app_url"),
            "docs_url": integration.get("docs_url"),
            "categories": integration.get("categories", []),
            "integration_type": integration.get("integration_type"),
            "version": integration.get("version"),
            "auth_schemas": integration.get("auth_schemas", []),
            "actions": integration.get("actions"),  # Tools only
            "models": integration.get("models"),    # LLM providers only
            "features": integration.get("features"),
            "metadata": integration.get("metadata")
        }

    except IntegrationNotFoundError:
        raise HTTPException(
            status_code=404,
            detail=f"Integration not found: {integration_name}"
        )
