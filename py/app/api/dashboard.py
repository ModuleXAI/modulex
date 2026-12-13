"""
Dashboard API Endpoints
"""
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import (
    select, func, desc, and_, or_, case, literal_column
)
from datetime import datetime, timedelta
import logging
from typing import Optional

from ..core.database import AsyncSessionLocal
from ..core.auth import (
    organization_admin_required,
    organization_owner_required,
    AuthResult
)
from ..models.user import User
from ..models.credential import OrganizationIntegrationCredential as OrganizationCredential
from ..models.organization import OrganizationMember, OrganizationInvitation
from ..core.entitlements import resolve_entitlement

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


# Removed: /stats endpoint (deprecated)


@router.get("/logs")
async def get_dashboard_logs(
    request: Request,
    user: AuthResult = Depends(organization_owner_required),
    limit: int = Query(50, ge=1, le=1000,
                       description="Number of audit logs to return"),
    offset: int = Query(0, ge=0, description="Number of logs to skip"),
    category: Optional[str] = Query(
        None,
        description="Filter by category: CREDENTIALS, MEMBERSHIP, ORGANIZATION"
    ),
    operation: Optional[str] = Query(
        None,
        description="Filter by operation type"
    ),
    start_date: Optional[datetime] = Query(
        None, description="Start date filter (ISO format)"
    ),
    end_date: Optional[datetime] = Query(
        None, description="End date filter (ISO format)"
    )
):
    """Get audit logs for organization - Admin required.

    Returns a list of all audit events for the organization including:
    - Credential operations (add, remove, update, set default)
    - Membership operations (invite, remove, role changes)
    - Organization operations (name changes, settings)

    All logs are sorted by audit_time (newest first) and support pagination.
    """

    try:
        async with AsyncSessionLocal() as db:
            org_id = user.current_organization_id

            # Import new AuditLog model
            from ..models.audit_log import AuditLog as NewAuditLog

            # Build base query
            query = (
                select(
                    NewAuditLog.id,
                    NewAuditLog.audit_time,
                    NewAuditLog.category,
                    NewAuditLog.operation,
                    NewAuditLog.actor_id,
                    NewAuditLog.target_id,
                    NewAuditLog.message,
                    NewAuditLog.audit_metadata
                )
                .where(NewAuditLog.organization_id == org_id)
            )

            # Apply filters
            if category:
                query = query.where(NewAuditLog.category == category.upper())

            if operation:
                query = query.where(NewAuditLog.operation == operation.upper())

            if start_date:
                query = query.where(NewAuditLog.audit_time >= start_date)

            if end_date:
                query = query.where(NewAuditLog.audit_time <= end_date)

            # Order by most recent first and apply pagination
            query = query.order_by(NewAuditLog.audit_time.desc())

            # Get total count before pagination
            count_query = select(func.count()).select_from(NewAuditLog).where(
                NewAuditLog.organization_id == org_id
            )
            if category:
                count_query = count_query.where(NewAuditLog.category == category.upper())
            if operation:
                count_query = count_query.where(NewAuditLog.operation == operation.upper())
            if start_date:
                count_query = count_query.where(NewAuditLog.audit_time >= start_date)
            if end_date:
                count_query = count_query.where(NewAuditLog.audit_time <= end_date)

            total_count_result = await db.execute(count_query)
            total_count = int(total_count_result.scalar() or 0)

            # Apply pagination
            query = query.offset(offset).limit(limit)

            # Execute query
            result = await db.execute(query)
            logs = result.fetchall()

            # Format response
            formatted_logs = []
            for log in logs:
                formatted_logs.append({
                    "id": str(log.id),
                    "audit_time": log.audit_time.isoformat() if log.audit_time else None,
                    "category": log.category,
                    "operation": log.operation,
                    "actor": f"Member {str(log.actor_id)[:8]}" if log.actor_id else "System",
                    "message": log.message,
                    "metadata": log.audit_metadata or {}
                })

            return {
                "success": True,
                "organization_id": org_id,
                "data": {
                    "logs": formatted_logs,
                    "total_count": total_count,
                    "limit": limit,
                    "offset": offset,
                    "has_next": (offset + limit) < total_count,
                    "has_previous": offset > 0
                },
                "filters": {
                    "category": category,
                    "operation": operation,
                    "start_date": start_date.isoformat() if start_date else None,
                    "end_date": end_date.isoformat() if end_date else None
                },
                "meta": {
                    "timestamp": datetime.utcnow().isoformat()
                }
            }

    except Exception as e:
        logging.error(f"Error retrieving audit logs: {e}", exc_info=True)
        return {
            "success": False,
            "error": {
                "code": "AUDIT_LOGS_ERROR",
                "message": "Failed to retrieve audit logs",
                "details": str(e)
            }
        }


# ============================================================================
# ANALYTICS ENDPOINTS
# ============================================================================

def _parse_period(period: str) -> timedelta:
    """Parse period string to timedelta"""
    period_map = {
        "24h": timedelta(days=1),
        "7d": timedelta(days=7),
        "30d": timedelta(days=30),
        "90d": timedelta(days=90)
    }
    return period_map.get(period, timedelta(days=7))


@router.get("/analytics/overview")
async def get_analytics_overview(
    request: Request,
    limit: int = Query(20, ge=1, le=1000, description="Number of credential usage logs"),
    offset: int = Query(0, ge=0, description="Offset for credential usage logs"),
    user: AuthResult = Depends(organization_admin_required)
):
    """Get analytics overview for organization - Admin required.

    Returns:
    - active_member_count: Number of active members in the organization
    - configured_integrations_count: Number of integrations with at least one credential
    - total_integrations_count: Total number of integrations available in the catalog
    - total_credentials_count: Total number of credentials across all integrations
    - credential_usage_logs: Paginated list of credential usage logs

    Note: limit/offset apply only to credential_usage_logs pagination.
    """
    try:
        async with AsyncSessionLocal() as db:
            org_id = user.current_organization_id
            from ..models.integration import IntegrationCatalog

            # Single query for all counts (4 queries -> 1 query)
            counts_query = select(
                select(func.count())
                .select_from(User)
                .join(OrganizationMember, User.id == OrganizationMember.user_id)
                .where(
                    and_(
                        OrganizationMember.organization_id == org_id,
                        OrganizationMember.is_active.is_(True)
                    )
                )
                .correlate(None)
                .scalar_subquery()
                .label("active_member_count"),

                select(func.count(func.distinct(OrganizationCredential.integration_name)))
                .where(OrganizationCredential.organization_id == org_id)
                .correlate(None)
                .scalar_subquery()
                .label("configured_integrations_count"),

                select(func.count())
                .select_from(IntegrationCatalog)
                .correlate(None)
                .scalar_subquery()
                .label("total_integrations_count"),

                select(func.count())
                .select_from(OrganizationCredential)
                .where(OrganizationCredential.organization_id == org_id)
                .correlate(None)
                .scalar_subquery()
                .label("total_credentials_count"),
            )
            counts_result = await db.execute(counts_query)
            counts_row = counts_result.first()

            active_member_count = counts_row.active_member_count or 0
            configured_integrations_count = counts_row.configured_integrations_count or 0
            total_integrations_count = counts_row.total_integrations_count or 0
            total_credentials_count = counts_row.total_credentials_count or 0

            # Import CredentialUsageLog model
            from ..models.credential import CredentialUsageLog

            # Credential usage logs - all integration types (tool + llm_provider), paginated, newest -> oldest
            logs_query = (
                select(
                    CredentialUsageLog.integration_name,
                    CredentialUsageLog.service_name,
                    CredentialUsageLog.auth_type,
                    CredentialUsageLog.success,
                    CredentialUsageLog.executed_at,
                    CredentialUsageLog.credential_display_name,
                    User.email.label("user_email"),
                )
                .join(User, User.id == CredentialUsageLog.user_id, isouter=True)
                .where(CredentialUsageLog.organization_id == org_id)
                .order_by(CredentialUsageLog.executed_at.desc())
                .offset(offset)
                .limit(limit)
            )
            logs_result = await db.execute(logs_query)
            credential_usage_logs = [
                {
                    "integration_name": row.integration_name,
                    "service_name": row.service_name,
                    "auth_type": row.auth_type,
                    "credential_display_name": row.credential_display_name,
                    "success": row.success,
                    "executed_at": (
                        row.executed_at.isoformat() if row.executed_at else None
                    ),
                    "user_email": row.user_email,
                }
                for row in logs_result.fetchall()
            ]

            return {
                "success": True,
                "organization_id": org_id,
                "data": {
                    "overview": {
                        "active_member_count": active_member_count,
                        "configured_integrations_count": configured_integrations_count,
                        "total_integrations_count": total_integrations_count,
                        "total_credentials_count": total_credentials_count,
                        "credential_usage_logs": credential_usage_logs,
                    }
                },
                "meta": {
                    "timestamp": datetime.utcnow().isoformat(),
                    "limit": limit,
                    "offset": offset,
                    "cached": False,
                },
            }

    except Exception as e:
        logging.error(
            f"Error retrieving analytics overview: {e}", exc_info=True
        )
        return {
            "success": False,
            "error": {
                "code": "ANALYTICS_ERROR",
                "message": "Failed to retrieve analytics overview",
                "details": str(e),
            },
        }


# Removed: /analytics/users endpoint (deprecated)


@router.get("/analytics/tools")
async def get_tool_analytics(
    request: Request,
    period: str = Query("7d", description="Time period: 24h, 7d, 30d, 90d"),
    limit: int = Query(20, ge=1, le=1000, description="Number of tool usage logs"),
    offset: int = Query(0, ge=0, description="Offset for tool usage logs"),
    user: AuthResult = Depends(organization_admin_required)
):
    """Get tool analytics for organization - Admin required.

    Returns:
    - total_tool_executions: Total tool executions in the specified period (24h, 7d, 30d, 90d)
    - current_month_total_tool_executions: Total tool executions in current month (month_offset based)
    - success_rate: Success rate for tool executions in the specified period
    - most_used_action: Most used action in the period with integration_name
    - configured_integrations_count: Number of unique tool integrations configured in organization
    - total_integrations_count: Total number of tool integrations available in catalog
    - tool_usages: Paginated list of tool usage logs (newest first)

    Note: All metrics are for integration_type='tool' only
    """

    try:
        async with AsyncSessionLocal() as db:
            org_id = user.current_organization_id

            # Import models
            from ..models.credential import CredentialUsageLog
            from ..models import OrganizationCredential
            from ..models.integration import IntegrationCatalog

            # Calculate time range for period filter
            end_time = datetime.utcnow()
            start_time = end_time - _parse_period(period)

            current_month_offset = end_time.year * 12 + end_time.month
            # Base filter: organization + integration_type='tool'
            base_filter = and_(
                CredentialUsageLog.organization_id == org_id,
                CredentialUsageLog.integration_type == 'tool'
            )

            period_filter = and_(
                base_filter,
                CredentialUsageLog.executed_at >= start_time,
                CredentialUsageLog.executed_at <= end_time
            )

            # QUERY 1: All metrics in single query (total, current_month, success_rate)
            metrics_result = await db.execute(
                select(
                    func.count().label("total_executions"),
                    func.sum(case((CredentialUsageLog.success.is_(True), 1), else_=0)).label("successes"),
                    func.sum(case(
                        (CredentialUsageLog.month_offset == current_month_offset, 1),
                        else_=0
                    )).label("current_month_executions")
                )
                .select_from(CredentialUsageLog)
                .where(period_filter)
            )
            metrics_row = metrics_result.first()
            total_tool_executions = int(metrics_row.total_executions or 0)
            successes = int(metrics_row.successes or 0)
            current_month_total_tool_executions = int(metrics_row.current_month_executions or 0)
            success_rate = round((successes / total_tool_executions) * 100.0, 1) if total_tool_executions > 0 else 0.0

            # QUERY 2: Most used action (needs GROUP BY, separate query)
            most_used_action_result = await db.execute(
                select(
                    CredentialUsageLog.service_name,
                    CredentialUsageLog.integration_name,
                    func.count().label("cnt")
                )
                .where(period_filter)
                .group_by(CredentialUsageLog.service_name, CredentialUsageLog.integration_name)
                .order_by(desc("cnt"))
                .limit(1)
            )
            most_used_row = most_used_action_result.first()
            most_used_action = None
            if most_used_row:
                most_used_action = {
                    "action_name": most_used_row.service_name,
                    "integration_name": most_used_row.integration_name
                }

            # QUERY 3: Integration counts in single query
            integration_counts_query = select(
                select(func.count(func.distinct(OrganizationCredential.integration_name)))
                .select_from(OrganizationCredential)
                .join(IntegrationCatalog, IntegrationCatalog.name == OrganizationCredential.integration_name)
                .where(
                    and_(
                        OrganizationCredential.organization_id == org_id,
                        IntegrationCatalog.integration_type == 'tool'
                    )
                )
                .correlate(None)
                .scalar_subquery()
                .label("configured_count"),

                select(func.count())
                .select_from(IntegrationCatalog)
                .where(IntegrationCatalog.integration_type == 'tool')
                .correlate(None)
                .scalar_subquery()
                .label("total_count"),
            )
            integration_counts_result = await db.execute(integration_counts_query)
            integration_counts_row = integration_counts_result.first()
            configured_integrations_count = int(integration_counts_row.configured_count or 0)
            total_integrations_count = int(integration_counts_row.total_count or 0)

            # QUERY 4: Tool usages list (paginated, newest first)
            tool_usages_query = (
                select(
                    CredentialUsageLog.integration_name,
                    CredentialUsageLog.service_name,
                    CredentialUsageLog.auth_type,
                    CredentialUsageLog.credential_display_name,
                    CredentialUsageLog.executed_at,
                    CredentialUsageLog.execution_duration_ms,
                    CredentialUsageLog.success,
                    User.email.label("user_email")
                )
                .join(User, User.id == CredentialUsageLog.user_id, isouter=True)
                .where(period_filter)
                .order_by(CredentialUsageLog.executed_at.desc())
                .offset(offset)
                .limit(limit)
            )
            tool_usages_result = await db.execute(tool_usages_query)
            tool_usages_rows = tool_usages_result.fetchall()

            # Build tool_usages list
            tool_usages = [
                {
                    "user_email": row.user_email,
                    "integration_name": row.integration_name,
                    "action_name": row.service_name,
                    "executed_at": row.executed_at.isoformat() if row.executed_at else None,
                    "execution_duration_ms": row.execution_duration_ms,
                    "status": "success" if row.success else "error",
                    "credential_display_name": row.credential_display_name,
                }
                for row in tool_usages_rows
            ]

            return {
                "success": True,
                "organization_id": org_id,
                "data": {
                    "total_tool_executions": total_tool_executions,
                    "current_month_total_tool_executions": current_month_total_tool_executions,
                    "success_rate": success_rate,
                    "most_used_action": most_used_action,
                    "configured_integrations_count": configured_integrations_count,
                    "total_integrations_count": total_integrations_count,
                    "tool_usages": tool_usages
                },
                "meta": {
                    "timestamp": datetime.utcnow().isoformat(),
                    "period": period,
                    "limit": limit,
                    "offset": offset,
                    "cached": False
                }
            }

    except Exception as e:
        logging.error("Error retrieving tool analytics: %s", e, exc_info=True)
        return {
            "success": False,
            "error": {
                "code": "ANALYTICS_ERROR",
                "message": "Failed to retrieve tool analytics",
                "details": str(e),
            },
        }


# Removed: /analytics/security endpoint (deprecated)


# ----------------------------------------------------------------------------
# LLM Usage Analytics
# ----------------------------------------------------------------------------

@router.get("/analytics/llm-usage")
async def get_llm_usage_analytics(
    request: Request,
    period: str = Query("7d", description="Time period: 24h, 7d, 30d, 90d"),
    limit: int = Query(20, ge=1, le=1000, description="Max records in llm_usages list"),
    offset: int = Query(0, ge=0, description="Offset in llm_usages list"),
    user: AuthResult = Depends(organization_admin_required)
):
    """Get LLM usage analytics for organization - Admin required.

    Returns:
    - total_llm_call: Total LLM calls in the specified period (24h, 7d, 30d, 90d)
    - current_month_total_llm_call: Total LLM calls in current month (month_offset based)
    - request_success_rate: Success rate for LLM requests in the specified period
    - total_completion_tokens: Total completion tokens in period
    - total_prompt_tokens: Total prompt tokens in period
    - llm_usages: Paginated list of LLM usage logs (newest first)

    Note: All metrics are for integration_type='llm_provider' only
    """
    try:
        async with AsyncSessionLocal() as db:
            org_id = user.current_organization_id

            # Import CredentialUsageLog model
            from ..models.credential import CredentialUsageLog

            # Calculate time range for period filter
            end_time = datetime.utcnow()
            start_time = end_time - _parse_period(period)

            current_month_offset = end_time.year * 12 + end_time.month
            # Base filter: organization + integration_type='llm_provider'
            base_filter = and_(
                CredentialUsageLog.organization_id == org_id,
                CredentialUsageLog.integration_type == 'llm_provider'
            )

            period_filter = and_(
                base_filter,
                CredentialUsageLog.executed_at >= start_time,
                CredentialUsageLog.executed_at <= end_time
            )

            # QUERY 1: All metrics in single query (total, current_month, success_rate, tokens)
            metrics_result = await db.execute(
                select(
                    func.count().label("total_calls"),
                    func.sum(case((CredentialUsageLog.success.is_(True), 1), else_=0)).label("successes"),
                    func.sum(case(
                        (CredentialUsageLog.month_offset == current_month_offset, 1),
                        else_=0
                    )).label("current_month_calls"),
                    func.coalesce(func.sum(CredentialUsageLog.completion_tokens), 0).label("total_completion_tokens"),
                    func.coalesce(func.sum(CredentialUsageLog.prompt_tokens), 0).label("total_prompt_tokens")
                )
                .select_from(CredentialUsageLog)
                .where(period_filter)
            )
            metrics_row = metrics_result.first()
            total_llm_call = int(metrics_row.total_calls or 0)
            successes = int(metrics_row.successes or 0)
            current_month_total_llm_call = int(metrics_row.current_month_calls or 0)
            total_completion_tokens = int(metrics_row.total_completion_tokens or 0)
            total_prompt_tokens = int(metrics_row.total_prompt_tokens or 0)
            request_success_rate = round((successes / total_llm_call) * 100.0, 1) if total_llm_call > 0 else 0.0

            # QUERY 2: LLM usages list (paginated, newest first)
            llm_usages_query = (
                select(
                    CredentialUsageLog.integration_name,
                    CredentialUsageLog.service_name,
                    CredentialUsageLog.auth_type,
                    CredentialUsageLog.credential_display_name,
                    CredentialUsageLog.prompt_tokens,
                    CredentialUsageLog.completion_tokens,
                    CredentialUsageLog.executed_at,
                    CredentialUsageLog.execution_duration_ms,
                    CredentialUsageLog.success,
                    User.email.label("user_email")
                )
                .join(User, User.id == CredentialUsageLog.user_id, isouter=True)
                .where(period_filter)
                .order_by(CredentialUsageLog.executed_at.desc())
                .offset(offset)
                .limit(limit)
            )
            llm_usages_result = await db.execute(llm_usages_query)
            llm_usages_rows = llm_usages_result.fetchall()

            # Build llm_usages list
            llm_usages = [
                {
                    "user_email": row.user_email,
                    "provider": row.integration_name,
                    "model": row.service_name,
                    "prompt_tokens": int(row.prompt_tokens or 0),
                    "completion_tokens": int(row.completion_tokens or 0),
                    "request_time": row.executed_at.isoformat() if row.executed_at else None,
                    "request_duration": row.execution_duration_ms,
                    "status": "success" if row.success else "error",
                    "credential_display_name": row.credential_display_name,
                }
                for row in llm_usages_rows
            ]

            return {
                "success": True,
                "organization_id": org_id,
                "data": {
                    "total_llm_call": total_llm_call,
                    "current_month_total_llm_call": current_month_total_llm_call,
                    "request_success_rate": request_success_rate,
                    "total_completion_tokens": total_completion_tokens,
                    "total_prompt_tokens": total_prompt_tokens,
                    "llm_usages": llm_usages
                },
                "meta": {
                    "timestamp": datetime.utcnow().isoformat(),
                    "period": period,
                    "limit": limit,
                    "offset": offset,
                    "cached": False
                }
            }

    except Exception as e:
        logging.error("Error retrieving LLM usage analytics: %s", e, exc_info=True)
        return {
            "success": False,
            "error": {
                "code": "ANALYTICS_ERROR",
                "message": "Failed to retrieve LLM usage analytics",
                "details": str(e),
            },
        }

# ============================================================================
# USER MANAGEMENT ENDPOINTS
# ============================================================================

@router.get("/users")
async def get_users(
    request: Request,
    search: Optional[str] = Query(None, description="Search by username or email"),
    status: Optional[str] = Query(None, description="Filter by status: active, inactive"),
    sort_by: str = Query("created_at", description="Sort by: name, email, created_at, last_active"),
    order: str = Query("desc", description="Sort order: asc, desc"),
    page: int = Query(1, ge=1, description="Page number"),
    limit: int = Query(10, ge=1, le=100, description="Items per page"),
    user: AuthResult = Depends(organization_admin_required)
):
    """Get users list with search, filtering, sorting and pagination for organization - Admin required"""

    try:
        async with AsyncSessionLocal() as db:
            org_id = user.current_organization_id

            from ..services.organization_service import OrganizationService
            max_seats = OrganizationService.member_limit()

            # Build base query with proper join to OrganizationMember
            query = select(User, OrganizationMember.role).join(
                OrganizationMember,
                User.id == OrganizationMember.user_id
            ).where(
                and_(
                    OrganizationMember.organization_id == org_id,
                    OrganizationMember.is_active.is_(True)
                )
            )

            # Apply search filter
            if search:
                search_pattern = f"%{search}%"
                query = query.where(
                    or_(
                        User.username.ilike(search_pattern),
                        User.email.ilike(search_pattern)
                    )
                )

            # Apply status filter
            if status:
                if status.lower() == "active":
                    query = query.where(User.is_active == True)
                elif status.lower() == "inactive":
                    query = query.where(User.is_active == False)

            # Apply sorting
            sort_column = User.created_at  # default
            if sort_by == "name":
                sort_column = User.username
            elif sort_by == "email":
                sort_column = User.email
            elif sort_by == "created_at":
                sort_column = User.created_at
            elif sort_by == "last_active":
                sort_column = User.updated_at

            if order.lower() == "desc":
                sort_column = desc(sort_column)

            query = query.order_by(sort_column)

            # Get total count before pagination
            count_query = select(func.count()).select_from(User).join(
                OrganizationMember,
                User.id == OrganizationMember.user_id
            ).where(
                and_(
                    OrganizationMember.organization_id == org_id,
                    OrganizationMember.is_active.is_(True)
                )
            )

            # Apply same filters to count query
            if search:
                search_pattern = f"%{search}%"
                count_query = count_query.where(
                    or_(
                        User.username.ilike(search_pattern),
                        User.email.ilike(search_pattern)
                    )
                )

            if status:
                if status.lower() == "active":
                    count_query = count_query.where(User.is_active == True)
                elif status.lower() == "inactive":
                    count_query = count_query.where(User.is_active == False)

            total_result = await db.execute(count_query)
            total = total_result.scalar() or 0

            # Apply pagination
            offset = (page - 1) * limit
            query = query.offset(offset).limit(limit)

            # Execute query
            result = await db.execute(query)
            user_role_pairs = result.fetchall()

            user_ids = [u.id for (u, _r) in user_role_pairs]

            # Get joined_at timestamps for users (organization membership created_at)
            joined_at_map = {}
            if user_ids:
                joined_q = select(
                    OrganizationMember.user_id,
                    OrganizationMember.created_at
                ).where(
                    and_(
                        OrganizationMember.organization_id == org_id,
                        OrganizationMember.user_id.in_(user_ids),
                        OrganizationMember.is_active.is_(True)
                    )
                )
                joined_res = await db.execute(joined_q)
                for uid, joined_at in joined_res.fetchall():
                    joined_at_map[str(uid)] = joined_at

            # Import CredentialUsageLog for last_active_at
            from ..models.credential import CredentialUsageLog

            # Aggregate last active per user from credential_usage_logs
            last_active_map = {}
            if user_ids:
                la_q = select(
                    CredentialUsageLog.user_id,
                    func.max(CredentialUsageLog.executed_at).label("last"),
                ).where(
                    and_(
                        CredentialUsageLog.organization_id == org_id,
                        CredentialUsageLog.user_id.in_(user_ids),
                    )
                ).group_by(CredentialUsageLog.user_id)
                la_res = await db.execute(la_q)
                for uid, last in la_res.fetchall():
                    last_active_map[str(uid)] = last

            # Batch-aggregate auxiliary data to avoid N+1 queries
            users_data = []
            if user_role_pairs:

                # Build user rows
                for user_obj, org_role in user_role_pairs:
                    uid_str = str(user_obj.id)

                    # Get last_active_at: use credential_usage_logs if available, else joined_at
                    last_active = last_active_map.get(uid_str)
                    if not last_active:
                        # Fallback to joined_at if no usage logs
                        last_active = joined_at_map.get(uid_str)

                    user_data = {
                        "id": uid_str,
                        "email": user_obj.email,
                        "username": user_obj.username,
                        "avatar": None,
                        "role": org_role,
                        "is_active": user_obj.is_active,
                        "created_at": (
                            user_obj.created_at.isoformat()
                            if user_obj.created_at
                            else None
                        ),
                        "updated_at": (
                            user_obj.updated_at.isoformat()
                            if user_obj.updated_at
                            else None
                        ),
                        "last_active_at": (
                            last_active.isoformat() if last_active else None
                        ),
                    }
                    users_data.append(user_data)

            # Fetch invitations and prepend to list
            # Include statuses: pending, rejected, expired, canceled
            invite_statuses = [
                "pending", "rejected", "expired", "canceled"
            ]
            invites_query = select(OrganizationInvitation).where(
                and_(
                    OrganizationInvitation.organization_id == org_id,
                    OrganizationInvitation.status.in_(invite_statuses)
                )
            ).order_by(desc(OrganizationInvitation.created_at))

            invites_result = await db.execute(invites_query)
            all_invites = invites_result.scalars().all()

            # Exclude invites whose invited_user_id is already an active member
            invited_user_ids = [
                inv.invited_user_id for inv in all_invites
                if inv.invited_user_id is not None
            ]

            existing_member_ids = set()
            if invited_user_ids:
                member_ids_result = await db.execute(
                    select(OrganizationMember.user_id).where(
                        and_(
                            OrganizationMember.organization_id == org_id,
                            OrganizationMember.is_active.is_(True),
                            OrganizationMember.user_id.in_(invited_user_ids)
                        )
                    )
                )
                existing_member_ids = set(
                    row[0] for row in member_ids_result.fetchall()
                )

            filtered_invites = [
                inv for inv in all_invites
                if (
                    inv.invited_user_id is None or
                    inv.invited_user_id not in existing_member_ids
                )
            ]

            # Deduplicate by invited_user_id or invited_email (keep most recent)
            invites_data = []
            seen_user_ids = set()
            seen_emails = set()
            for inv in filtered_invites:
                uid = str(inv.invited_user_id) if inv.invited_user_id is not None else None
                email_norm = (inv.invited_email or "").strip().lower()
                if uid and uid in seen_user_ids:
                    continue
                if email_norm and email_norm in seen_emails:
                    continue
                if uid:
                    seen_user_ids.add(uid)
                if email_norm:
                    seen_emails.add(email_norm)
                invites_data.append({
                    "id": str(inv.id),
                    "email": inv.invited_email,
                    "username": None,
                    "avatar": None,
                    "role": inv.role,
                    "is_active": False,
                    "created_at": (
                        inv.created_at.isoformat() if inv.created_at else None
                    ),
                    "updated_at": None,
                    "last_active_at": None,
                    # Invitation-specific flags/fields
                    "is_invitation": True,
                    "invitation_status": inv.status,
                    "invitation_expires_at": (
                        inv.expires_at.isoformat() if inv.expires_at else None
                    ),
                    "invited_user_id": (
                        str(inv.invited_user_id)
                        if inv.invited_user_id is not None else None
                    ),
                    "invited_at": (
                        inv.created_at.isoformat() if inv.created_at else None
                    )
                })

            # Calculate pagination info
            total_pages = (total + limit - 1) // limit  # Ceiling division

            return {
                "success": True,
                "organization_id": org_id,
                # Invitations are prepended to the users list
                "users": (invites_data + users_data),
                "invitation_count": len(invites_data),
                "max_seats": max_seats,
                "total": total,
                "total_pages": total_pages,
                "current_page": page,
                "limit": limit,
                "has_next": page < total_pages,
                "has_previous": page > 1
            }

    except Exception as e:
        logging.error(f"Error retrieving users: {e}", exc_info=True)
        return {
            "success": False,
            "error": {
                "code": "USER_ERROR",
                "message": "Failed to retrieve users",
                "details": str(e)
            }
        }
