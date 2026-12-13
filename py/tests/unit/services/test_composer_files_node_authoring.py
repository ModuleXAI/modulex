"""The composer's ability to PLACE a Files node on the canvas.

Ported from the per-tool era. The original finding stands and is the reason this file exists: a
node type is authorable only if several independent registries all list it, and **missing any one
fails differently and quietly**. None of them raise.

Two of the five registries the original test named are gone, because what they guarded no longer
exists:

  * the `add_files_node` closure — one batch editor now takes every type;
  * the system prompt's node-type list — the prompt no longer enumerates types, it tells the model
    to fetch the shape from `get_node_type_schema`. Removing a copy is better than guarding it.

Three remain, and one of them is the quietest failure in the whole system:

  * `get_node_type_schema`'s Literal — without it the model cannot ask what the node needs;
  * `static_knowledge.json` — the lookup answers "Unknown node type" even once the Literal allows it;
  * `WORKFLOW_MODIFYING_TOOLS` — **the edit lands in the database and the canvas never syncs**, so
    the user watches the composer report success while nothing appears.

That last one was nearly shipped broken during this refactor: the write path moved to
`apply_workflow_edit` and the set still listed the twelve deleted `add_*_node` tools.
"""
from __future__ import annotations

import json
import pathlib

import pytest

from app.models.workflow_schemas import NODE_TYPE_TO_CONFIG_FIELD
from app.services.workflow_compile import compile_workflow
from app.services.workflow_edit_ops import apply_operations


def _static_knowledge() -> dict:
    path = pathlib.Path(__file__).resolve().parents[3] / "data/ai_knowledge/static_knowledge.json"
    return json.loads(path.read_text())


def _modifying_tools() -> set:
    from app.services.composer.composer_executor_service import WORKFLOW_MODIFYING_TOOLS

    return set(WORKFLOW_MODIFYING_TOOLS)


# ------------------------------------------------------------------ registries

def test_the_type_has_a_configuration_field():
    assert NODE_TYPE_TO_CONFIG_FIELD["files"] == "files_config"


def test_the_batch_editor_can_author_it():
    schema, summary = apply_operations(
        {"nodes": [], "edges": []},
        [{"op": "add_node", "id": "f1", "node_type": "files", "config": {"operation": "read"}}],
    )
    assert summary["added"] == ["f1"]
    assert schema["nodes"][0]["files_config"] == {"operation": "read"}


def test_the_static_knowledge_describes_it():
    entries = {e["type"] for e in _static_knowledge()["workflow_schema"]["node_types"]}
    assert "files" in entries


# ------------------------------------------------------------------ the quiet one

def test_the_write_tools_are_registered_for_canvas_sync():
    """The failure this guards: the edit is committed, the composer reports success, and the user
    sees nothing appear. Nothing raises, nothing logs — the canvas is simply never told."""
    assert {"apply_workflow_edit", "patch_node_text"} <= _modifying_tools()


def test_no_deleted_tool_is_still_listed_as_a_writer():
    """A stale entry is harmless at run time but hides the missing real one during review — which
    is exactly how this nearly shipped broken."""
    stale = {
        "apply_workflow_changes",
        "add_files_node",
        "add_llm_node",
        "remove_node_safely",
        "cleanup_workflow_schema",
    }
    assert not (stale & _modifying_tools())


# ------------------------------------------------------------------ validation reaches the author

def test_an_incomplete_files_node_is_named_before_anything_is_written():
    """Replaces the per-argument checks the tool signature used to make. The batch editor is loose
    by design, so the naming now happens at compile — and it must still name the NODE and the
    FIELD, not a positional path."""
    schema, _ = apply_operations(
        {"nodes": [], "edges": []},
        [{"op": "add_node", "id": "f1", "node_type": "files", "config": {}}],
    )
    compiled = compile_workflow(schema)
    assert not compiled.ok
    assert {d.node_id for d in compiled.errors} == {"f1"}
    assert all(d.field for d in compiled.errors)


def test_a_complete_files_node_compiles():
    schema, _ = apply_operations(
        {"nodes": [], "edges": []},
        [
            {
                "op": "add_node",
                "id": "f1",
                "node_type": "files",
                "config": {"operation": "read", "file_id": "abc"},
                "connect_from": "__start__",
            }
        ],
    )
    compiled = compile_workflow(schema)
    assert compiled.ok, [d.as_dict() for d in compiled.errors]
