"""Unit tests for `_ensure_start_position` — the composer helper that keeps
AI-built workflows from "forgetting" the virtual start node's canvas position.

Contract:
- set-if-absent by default (a user's manual drag always wins),
- recompute=True overwrites (auto_layout = explicit re-tidy),
- formula mirrors the FE: x = leftmost.x - _START_X_OFFSET, y = leftmost.y,
- default {x:100, y:200} when there are no real nodes.
"""
from __future__ import annotations

from app.services.composer.composer_tools import _ensure_start_position, _START_X_OFFSET


def test_sets_when_absent_from_leftmost_node():
    schema = {"nodes": [
        {"id": "a", "x": 300, "y": 0},
        {"id": "b", "x": 900, "y": 0},
    ]}
    _ensure_start_position(schema)
    assert schema["start_position"] == {"x": 300 - _START_X_OFFSET, "y": 0}


def test_picks_minimum_x_and_its_y():
    schema = {"nodes": [
        {"id": "a", "x": 900, "y": 50},
        {"id": "b", "x": 300, "y": 400},  # leftmost
    ]}
    _ensure_start_position(schema)
    assert schema["start_position"] == {"x": 300 - _START_X_OFFSET, "y": 400}


def test_does_not_overwrite_existing_without_recompute():
    """A user's dragged position must survive a later composer node edit."""
    schema = {
        "nodes": [{"id": "a", "x": 300, "y": 0}],
        "start_position": {"x": 42, "y": 99},
    }
    _ensure_start_position(schema)
    assert schema["start_position"] == {"x": 42, "y": 99}


def test_recompute_overwrites_existing():
    schema = {
        "nodes": [{"id": "a", "x": 300, "y": 0}],
        "start_position": {"x": 42, "y": 99},
    }
    _ensure_start_position(schema, recompute=True)
    assert schema["start_position"] == {"x": 300 - _START_X_OFFSET, "y": 0}


def test_default_when_no_nodes():
    schema = {"nodes": []}
    _ensure_start_position(schema)
    assert schema["start_position"] == {"x": 100, "y": 200}


def test_ignores_virtual_start_node_in_nodes_list():
    """Even if __start__ ever leaks into nodes[], it is not treated as a real node."""
    schema = {"nodes": [
        {"id": "__start__", "x": -999, "y": -999},
        {"id": "a", "x": 300, "y": 0},
    ]}
    _ensure_start_position(schema)
    assert schema["start_position"] == {"x": 300 - _START_X_OFFSET, "y": 0}


def test_handles_missing_xy_gracefully():
    schema = {"nodes": [{"id": "a"}]}  # no x/y
    _ensure_start_position(schema)
    assert schema["start_position"] == {"x": 0 - _START_X_OFFSET, "y": 0}


def test_offset_matches_frontend_constant():
    """Guard against silent drift from the FE calculateStartPosition offset."""
    assert _START_X_OFFSET == 200
