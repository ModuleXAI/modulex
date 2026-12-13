"""Apply operator-defined run limits before changing workflow state."""
from typing import Any

from app.core.limit_errors import rate_denied
from app.core.redis_client import redis_client
from app.services.rate_limit_service import RateLimitService
from app.services.workspace_policy import workspace_policy


async def consume_sync_exec(
    *,
    organization_id: str,
    user_id: str | None,
    api_key_id: str | None = None,
    request_identity: Any = None,
) -> None:
    policy = workspace_policy()
    rl = RateLimitService(redis_client)
    if request_identity is None:
        if not user_id:
            raise ValueError("Synchronous human execution requires a user")
        checks = rl.build_checks(
            "sync_exec", organization_id, user_id, api_key_id=api_key_id,
            entitlements=policy,
        )
    else:
        configured = (policy).get("rate_limit") or {}
        # Each service account supplies its own scoped keys.
        checks = [
            (f"ratelimit:sync_exec:org:{organization_id}", configured.get("sync_exec")),
            *request_identity.sync_exec_rate_limit_checks(),
        ]
    ok, res = await rl.check_and_consume_class("sync_exec", checks)
    if not ok:
        raise rate_denied(
            key="sync_exec",
            limit=res.limit if res else None,
            remaining=res.remaining if res else None,
            reset_at=res.reset_at if res else None,
            retry_after=res.retry_after if res else None,
            current=(res.limit - res.remaining) if res else None,
        )
