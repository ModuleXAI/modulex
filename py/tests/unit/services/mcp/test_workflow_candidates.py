from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from app.models.workflow import Workflow
from app.models.workflow_deployment import WorkflowDeployment
from app.services.mcp.workflow_candidates import (
    decode_candidate_cursor,
    encode_candidate_cursor,
    list_workflow_candidates,
)


def _candidate_rows(organization_id: uuid.UUID):
    now = datetime.now(UTC)
    eligible_workflow_id = uuid.uuid4()
    invalid_workflow_id = uuid.uuid4()
    eligible_deployment_id = uuid.uuid4()
    invalid_deployment_id = uuid.uuid4()
    eligible_workflow = Workflow(
        id=eligible_workflow_id,
        organization_id=organization_id,
        name="Alpha workflow",
        description="A" * 5_000,
        status="active",
        workflow_schema={},
        input={},
        config={},
        live_deployment_id=eligible_deployment_id,
        updated_at=now,
    )
    invalid_workflow = Workflow(
        id=invalid_workflow_id,
        organization_id=organization_id,
        name="Broken workflow",
        description="Needs a valid deployed input contract",
        status="active",
        workflow_schema={},
        input={},
        config={},
        live_deployment_id=invalid_deployment_id,
        updated_at=now,
    )
    eligible_deployment = WorkflowDeployment(
        id=eligible_deployment_id,
        organization_id=organization_id,
        workflow_id=eligible_workflow_id,
        deployed_by=uuid.uuid4(),
        name="Alpha workflow",
        description="Published alpha interface",
        version="2.1.0",
        workflow_schema={
            "state_schema": {
                "fields": {"query": {"type": "string", "required": True}}
            }
        },
        input={},
        config={},
    )
    invalid_deployment = WorkflowDeployment(
        id=invalid_deployment_id,
        organization_id=organization_id,
        workflow_id=invalid_workflow_id,
        deployed_by=uuid.uuid4(),
        name="Broken workflow",
        description=None,
        version="1.0.0",
        workflow_schema={},
        input={},
        config={},
    )
    return [
        (eligible_workflow, eligible_deployment, eligible_workflow.name.lower()),
        (invalid_workflow, invalid_deployment, invalid_workflow.name.lower()),
    ]


def test_candidate_cursor_round_trips() -> None:
    workflow_id = uuid.uuid4()
    cursor = encode_candidate_cursor("release notes", workflow_id)

    assert decode_candidate_cursor(cursor) == ("release notes", workflow_id)


@pytest.mark.parametrize("cursor", ["a" * 2_049, "not-base64", "e30"])
def test_candidate_cursor_rejects_invalid_input(cursor: str) -> None:
    with pytest.raises(ValueError, match="Invalid workflow candidate cursor"):
        decode_candidate_cursor(cursor)


@pytest.mark.asyncio
async def test_candidate_listing_is_tenant_pinned_ordered_and_safely_projected() -> None:
    organization_id = uuid.uuid4()
    statements: list[str] = []

    class Result:
        def all(self):
            return _candidate_rows(organization_id)

    class Session:
        async def execute(self, statement):
            statements.append(str(statement))
            return Result()

    items, next_cursor = await list_workflow_candidates(
        Session(),
        organization_id=organization_id,
        cursor=None,
        limit=10,
    )

    assert next_cursor is None
    assert [item.name for item in items] == ["Alpha workflow", "Broken workflow"]
    assert items[0].eligible is True
    assert items[0].ineligible_reason is None
    assert items[0].live_deployment_version == "2.1.0"
    assert items[0].default_tool_name == "alpha_workflow"
    assert len((items[0].description or "").encode("utf-8")) <= 4_096
    assert items[1].eligible is False
    assert items[1].ineligible_reason == "INVALID_TOOL_INTERFACE"
    assert not hasattr(items[0], "organization_id")
    assert not hasattr(items[0], "input_schema")

    sql = statements[0]
    assert "workflows.organization_id" in sql
    assert "workflow_deployments.organization_id" in sql
    assert "workflows.live_deployment_id = workflow_deployments.id" in sql
    assert "lower(workflows.name)" in sql
    assert "workflows.id" in sql


@pytest.mark.asyncio
async def test_candidate_listing_uses_stable_limit_plus_one_pagination() -> None:
    organization_id = uuid.uuid4()
    rows = _candidate_rows(organization_id)

    class Result:
        def all(self):
            return rows

    class Session:
        async def execute(self, _statement):
            return Result()

    items, next_cursor = await list_workflow_candidates(
        Session(),
        organization_id=organization_id,
        cursor=None,
        limit=1,
    )

    assert len(items) == 1
    assert decode_candidate_cursor(next_cursor) == (
        items[0].name.lower(),
        items[0].workflow_id,
    )
