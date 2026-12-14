"""The starter canvas matches newly created workflows and has no provider dependency."""
from __future__ import annotations

import re

from app.utils.workflow_name_generator import (
    build_default_workflow_schema,
    generate_workflow_name,
)


# --------------------------------------------------------------------------- #
# Workflow name + schema parity with the realtime service
# --------------------------------------------------------------------------- #

def test_generated_name_matches_ws_pattern():
    """adjective-noun-NNN, lower-case — same shape as generateWorkflowName()."""
    for _ in range(50):
        name = generate_workflow_name()
        assert re.fullmatch(r"[a-z]+-[a-z]+-[0-9]{3}", name), name


def test_default_schema_is_empty_start_only():
    schema = build_default_workflow_schema(name="able-core-100", author_email="test@example.org")
    # Empty workflow == only the virtual start node => no real nodes/edges.
    assert schema["nodes"] == []
    assert schema["edges"] == []
    assert schema["entry_point"] == "__start__"
    assert schema["state_schema"] == {"fields": {}}
    # config lifted from the WS payload's {thread_id: null} by normalizeSchemaToFlat.
    assert schema["config"] == {"thread_id": None}
    assert schema["metadata"] == {
        "name": "able-core-100",
        "description": "",
        "version": "1.0.0",
        "tags": [],
        "author": "test@example.org",
    }


def test_default_schema_has_no_start_node_in_nodes():
    """__start__ / __end__ are virtual and must never appear in `nodes`."""
    schema = build_default_workflow_schema(name="x-core-100")
    assert all(n.get("id") not in ("__start__", "__end__") for n in schema["nodes"])
