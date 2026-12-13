"""Storage-quota resolution for the Files product (Phase 2).

The effective per-org storage cap is the org override
(``organizations.settings.custom_storage_limit_gb``, if a positive number) else the plan's
``storage.storage_bytes`` entitlement — the SAME cap the knowledge-base storage accounting enforces.

Semantics (mirrors ``entitlements`` value semantics): ``None`` => UNLIMITED (skip the check);
``0`` => BLOCKED (deny); ``>0`` => METERED (enforce that many bytes).
"""
import uuid
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.organization import Organization

GIB = 1024 ** 3


async def resolve_storage_cap_bytes(db: AsyncSession, organization_id: str) -> Optional[int]:
    """Return the effective storage cap in bytes for an org (None = unlimited, 0 = blocked)."""
    # 1) Per-org override wins when present and positive (used to raise a specific org's limit).
    settings = (
        await db.execute(
            select(Organization.settings).where(
                Organization.id == uuid.UUID(str(organization_id))
            )
        )
    ).scalar_one_or_none()
    if settings:
        override_gb = settings.get("custom_storage_limit_gb")
        if isinstance(override_gb, (int, float)) and override_gb > 0:
            return int(override_gb * GIB)

    # 2) Else the plan entitlement (null = unlimited, 0 = blocked, >0 = metered).
    from app.services.workspace_policy import workspace_policy

    storage = (
        workspace_policy()
    ).get("storage") or {}
    cap = storage.get("storage_bytes")
    if cap is None:
        return None
    return int(cap)
