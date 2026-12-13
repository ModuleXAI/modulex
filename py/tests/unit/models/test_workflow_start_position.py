"""Unit tests for the START-node position field on WorkflowDefinition.

The start node (`__start__`) is virtual and never appears in `nodes[]`, so its
canvas position is stored as a flat, optional `start_position` field. These tests
pin the back-compat contract: old workflows (no field) validate unchanged, and a
present field round-trips.
"""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.models.workflow_schemas import Position, WorkflowDefinition


def _minimal_schema(**extra) -> dict:
    """Smallest valid WorkflowDefinition payload."""
    base = {
        "metadata": {"name": "T"},
        "state_schema": {"fields": {"input": {"type": "string"}}},
        "nodes": [{"id": "n1", "type": "llm", "name": "N1", "x": 300, "y": 0}],
        "edges": [{"source": "__start__", "target": "n1"}],
    }
    base.update(extra)
    return base


def test_validates_without_start_position():
    """Back-compat: a workflow with no start_position is valid (field defaults to None)."""
    wf = WorkflowDefinition(**_minimal_schema())
    assert wf.start_position is None


def test_validates_and_roundtrips_with_start_position():
    wf = WorkflowDefinition(**_minimal_schema(start_position={"x": 100, "y": 200}))
    assert wf.start_position == Position(x=100, y=200)
    dumped = wf.model_dump()
    assert dumped["start_position"] == {"x": 100, "y": 200}


def test_position_requires_int_coords():
    with pytest.raises(ValidationError):
        Position(x=10)  # type: ignore[call-arg]  # missing y


def test_negative_coords_allowed():
    """The start node commonly sits at a negative x (left of the first node)."""
    wf = WorkflowDefinition(**_minimal_schema(start_position={"x": -200, "y": 0}))
    assert wf.start_position is not None
    assert wf.start_position.x == -200


def test_unknown_ui_keys_still_ignored():
    """extra='ignore' is preserved: stray sibling keys don't break validation."""
    wf = WorkflowDefinition(**_minimal_schema(viewport={"zoom": 1.5}))
    assert not hasattr(wf, "viewport")
