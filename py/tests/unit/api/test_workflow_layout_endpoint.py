"""`POST /workflows/{id}/layout` — the only way anything outside this repo can reach the engine.

The layout engine landed in phase 5 with nothing exposing it, so the canvas still had no way to
ask for an arrangement. These pin the parts an endpoint gets wrong rather than the geometry, which
`test_workflow_layout.py` already covers:

  * tenancy — a workflow in another organization must be invisible, not merely unwritable;
  * persistence — positions must actually reach the JSONB column, which needs `flag_modified`
    because SQLAlchemy does not observe in-place mutation of one;
  * `edit_version` — bumped only when something moved, or every canvas open on the workflow
    reloads itself for a no-op;
  * `container_sizes` — the renderer cannot compute a container's box, because its height depends
    on where the layout decided to put the body.
"""
from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.api import workflows as workflows_api
from app.core.auth import AuthResult


def _admin_of(org_id: str) -> AuthResult:
    return AuthResult(
        user_id=str(uuid.uuid4()),
        email="a@example.com",
        username="a",
        role="user",
        is_active=True,
        current_organization_id=org_id,
        current_organization_role="admin",
    )


def _schema():
    """A loop container plus a node after it — enough to exercise both frames."""
    def node(node_id, node_type="transformer", **extra):
        return {
            "id": node_id, "type": node_type, "x": 0, "y": 0,
            "transformer_config": {"source": "{{payload}}", "operations": []},
            **extra,
        }

    return {
        "nodes": [
            {"id": "L", "type": "loop", "x": 0, "y": 0,
             "loop_config": {"loop_id": "L1", "mode": "for", "iterations": 2,
                             "exit_target": "done"}},
            node("a", parent_id="L"),
            node("b", parent_id="L"),
            node("done"),
        ],
        "edges": [
            {"source": "__start__", "target": "L"},
            {"source": "a", "target": "b"},
            {"source": "L", "target": "done"},
        ],
    }


def _workflow_row(org_id, schema=None, edit_version=3):
    return SimpleNamespace(
        id=uuid.uuid4(),
        organization_id=org_id,
        workflow_schema=schema if schema is not None else _schema(),
        edit_version=edit_version,
        last_edited_by=None,
        last_edited_at=None,
    )


def _db_returning(row):
    db = MagicMock(name="db")
    result = MagicMock()
    result.scalar_one_or_none.return_value = row
    db.execute = AsyncMock(return_value=result)
    db.commit = AsyncMock()
    return db


async def _call(row, payload=None, org_id=None):
    org_id = org_id or str(uuid.uuid4())
    with patch.object(workflows_api, "flag_modified"), \
         patch("app.services.redis_event_service.get_redis_service", new=AsyncMock()):
        return await workflows_api.layout_workflow(
            workflow_id=str(uuid.uuid4()),
            payload=payload,
            user=_admin_of(org_id),
            db=_db_returning(row),
        )


# --- tenancy -----------------------------------------------------------------

@pytest.mark.asyncio
async def test_a_workflow_in_another_organization_is_not_found():
    """404, not 403: the org filter is in the SELECT, so a foreign workflow never loads at all."""
    with pytest.raises(HTTPException) as excinfo:
        await _call(None)
    assert excinfo.value.status_code == 404


# --- validation --------------------------------------------------------------

@pytest.mark.asyncio
async def test_an_unknown_mode_is_refused_rather_than_defaulted():
    """Silently treating a typo as 'full' would relayout a canvas the caller meant to leave."""
    with pytest.raises(HTTPException) as excinfo:
        await _call(_workflow_row("o"), {"mode": "diagonal"})
    assert excinfo.value.status_code == 422


# --- the arrangement ---------------------------------------------------------

@pytest.mark.asyncio
async def test_it_returns_a_position_for_every_node():
    row = _workflow_row("o")
    result = await _call(row)
    assert set(result["positions"]) == {"L", "a", "b", "done"}


@pytest.mark.asyncio
async def test_a_container_reports_the_box_its_body_needs():
    result = await _call(_workflow_row("o"))
    assert "L" in result["container_sizes"]
    size = result["container_sizes"]["L"]
    assert size["width"] > 0 and size["height"] > 0


@pytest.mark.asyncio
async def test_body_nodes_are_positioned_inside_the_container_not_beside_it():
    """Member coordinates are relative to the container, so they must stay within its box —
    if they were being emitted in the canvas frame they would land far outside it."""
    result = await _call(_workflow_row("o"))
    size = result["container_sizes"]["L"]
    for member in ("a", "b"):
        position = result["positions"][member]
        assert 0 <= position["x"] < size["width"], (member, position, size)
        assert 0 <= position["y"] < size["height"], (member, position, size)


# --- persistence -------------------------------------------------------------

@pytest.mark.asyncio
async def test_positions_are_written_back_and_the_version_bumped():
    row = _workflow_row("o", edit_version=3)
    result = await _call(row)

    assert result["persisted"] is True
    assert result["moved"] > 0
    assert row.edit_version == 4
    assert any(n["x"] or n["y"] for n in row.workflow_schema["nodes"])


@pytest.mark.asyncio
async def test_persist_false_leaves_the_record_untouched():
    row = _workflow_row("o", edit_version=3)
    result = await _call(row, {"persist": False})

    assert result["persisted"] is False
    assert row.edit_version == 3
    assert all(n["x"] == 0 and n["y"] == 0 for n in row.workflow_schema["nodes"])


@pytest.mark.asyncio
async def test_a_second_call_moves_nothing_and_does_not_bump_the_version():
    """Otherwise every canvas open on this workflow reloads itself for an unchanged layout."""
    row = _workflow_row("o", edit_version=3)
    await _call(row)
    settled = row.edit_version

    result = await _call(row)
    assert result["moved"] == 0
    assert result["persisted"] is False
    assert row.edit_version == settled


# --- measured heights --------------------------------------------------------

@pytest.mark.asyncio
async def test_a_measured_height_changes_where_the_next_node_lands():
    """The point of accepting them: a tall node must push its neighbour down rather than be
    overlapped by it."""
    plain = await _call(_workflow_row("o"), {"persist": False})
    tall = await _call(
        _workflow_row("o"), {"persist": False, "measured_heights": {"a": 900}}
    )
    assert tall["container_sizes"]["L"]["height"] > plain["container_sizes"]["L"]["height"]


@pytest.mark.asyncio
async def test_a_nonsense_measured_height_is_ignored_rather_than_trusted():
    """It arrives from a browser, so it is untrusted input; a negative height would invert a box."""
    result = await _call(
        _workflow_row("o"), {"persist": False, "measured_heights": {"a": -50, "b": "tall"}}
    )
    assert result["container_sizes"]["L"]["height"] > 0
