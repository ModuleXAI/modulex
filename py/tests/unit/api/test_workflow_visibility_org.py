"""Regression tests for org-level workflow visibility (COMMIT 2).

Product intent: an org has only admin/owner, there is NO per-user "private"
concept, and EVERY workflow must be viewable/runnable/resumable by all
admins+owners of the owning org. The only creator-based gate was the
`visibility == "private"` branch in get_workflow_with_visibility_check (used by
POST /run and POST /resume); it is removed. Tenant isolation (organization_id
match) is retained.
"""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.api.workflows import get_workflow_with_visibility_check
from app.core.auth import AuthResult
from app.models.workflow import Workflow


def _auth(org_id: str, user_id: str) -> AuthResult:
    return AuthResult(
        user_id=user_id,
        email="x@example.com",
        username="x",
        role="user",
        is_active=True,
        current_organization_id=org_id,
        current_organization_role="admin",
    )


def _db_returning(workflow):
    result = MagicMock()
    result.scalar_one_or_none = MagicMock(return_value=workflow)
    db = MagicMock()
    db.execute = AsyncMock(return_value=result)
    return db


@pytest.mark.asyncio
async def test_private_workflow_accessible_to_non_creator_admin():
    """Core intent: a non-creator admin in the SAME org can access (and thus run
    AND resume — both gate through this function) a `private` workflow."""
    org = str(uuid.uuid4())
    wf_id = str(uuid.uuid4())
    workflow = SimpleNamespace(
        id=wf_id,
        organization_id=org,
        creator_id=str(uuid.uuid4()),   # a DIFFERENT user created it
        visibility="private",
    )
    caller = _auth(org_id=org, user_id=str(uuid.uuid4()))  # not the creator

    got = await get_workflow_with_visibility_check(wf_id, caller, _db_returning(workflow))
    assert got is workflow  # no 403 — creator restriction removed


@pytest.mark.asyncio
async def test_cross_org_workflow_still_denied():
    """Tenant isolation must NOT be weakened: a workflow in another org -> 403."""
    wf_id = str(uuid.uuid4())
    workflow = SimpleNamespace(
        id=wf_id,
        organization_id=str(uuid.uuid4()),   # org A
        creator_id=str(uuid.uuid4()),
        visibility="organization",
    )
    caller = _auth(org_id=str(uuid.uuid4()), user_id=str(uuid.uuid4()))  # org B

    with pytest.raises(HTTPException) as ei:
        await get_workflow_with_visibility_check(wf_id, caller, _db_returning(workflow))
    assert ei.value.status_code == 403


@pytest.mark.asyncio
async def test_missing_workflow_404():
    caller = _auth(org_id=str(uuid.uuid4()), user_id=str(uuid.uuid4()))
    with pytest.raises(HTTPException) as ei:
        await get_workflow_with_visibility_check(str(uuid.uuid4()), caller, _db_returning(None))
    assert ei.value.status_code == 404


def test_new_workflow_defaults_to_organization():
    """The ORM default for new workflows is `organization`, not `private`."""
    default = Workflow.__table__.columns["visibility"].default
    assert default is not None
    assert default.arg == "organization"
