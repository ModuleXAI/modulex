"""A new workspace includes the original starter workflow. Credentials are always user-supplied."""
import logging
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.workflow import Workflow
from ..utils.workflow_name_generator import (
    build_default_workflow_schema,
    generate_workflow_name,
)

logger = logging.getLogger(__name__)


async def _seed_default_workflow(
    db: AsyncSession,
    *,
    organization_id: str,
    owner_user_id: Optional[str],
    owner_email: Optional[str],
) -> Optional[Workflow]:
    """Add one empty default workflow to the session (no commit).

    Idempotent: skips if the org already has any workflow. Mirrors the the realtime service
    direct-INSERT contract (workflowService.ts createWorkflow): status='active',
    visibility='organization', edit_version=0, config={'thread_id': None}.
    """
    existing = await db.execute(
        select(func.count(Workflow.id)).where(
            Workflow.organization_id == organization_id
        )
    )
    if (existing.scalar() or 0) > 0:
        logger.info(
            f"[seed] org {organization_id} already has workflows; skipping default workflow"
        )
        return None

    name = generate_workflow_name()
    schema = build_default_workflow_schema(name=name, author_email=owner_email)

    workflow = Workflow(
        organization_id=organization_id,
        creator_id=owner_user_id,
        name=name,
        description=None,
        version="1.0.0",
        tags=[],
        status="active",
        visibility="organization",
        workflow_schema=schema,
        input={},
        config={"thread_id": None},
        edit_version=0,
    )
    db.add(workflow)
    logger.info(
        f"[seed] queued default workflow '{name}' for org {organization_id}"
    )
    return workflow


async def seed_new_organization_defaults(
    db: AsyncSession,
    *,
    organization_id: str,
    owner_user_id: Optional[str] = None,
    owner_email: Optional[str] = None,
) -> None:
    await db.flush()
    await _seed_default_workflow(
        db, organization_id=organization_id, owner_user_id=owner_user_id, owner_email=owner_email
    )
    await db.flush()
