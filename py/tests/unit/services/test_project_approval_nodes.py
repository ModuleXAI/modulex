"""An approval node behind a Project endpoint can never be answered.

The caller is one of the customer's own end-users. No ModuleX operator is
watching, and the surface is a single request/response with nowhere to render an
approval. So a run that reaches an interrupt node terminates as `interrupted`,
and three things happen at once: the caller gets an error, a run row is left
behind that nobody can resume, and the organization has already been charged —
the credit is taken just before execution starts.

Two changes, and the split between them is the point:

* At RUNTIME the outcome is reported as 409 `approval_required` rather than
  being folded into the generic 502 `workflow_failed`. "Your backend is
  misconfigured" and "the run crashed" need completely different responses, and
  a generic failure sent the last investigation to the wrong layer entirely.
* At CONFIGURATION time the offending nodes are named in the endpoint's schema
  preview, so an admin sees it before any end-user does.

Reported, not blocked. Under `live` binding a workflow can gain an interrupt
node long after the endpoint was created, so a bind-time refusal would buy false
confidence while leaving the real case uncovered.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from app.services.projects.runtime import approval_node_names

pytestmark = pytest.mark.unit

_PY_ROOT = Path(__file__).resolve().parents[3]


def test_an_interrupt_node_is_named():
    schema = {
        "nodes": [
            {"id": "n1", "type": "llm", "name": "draft"},
            {"id": "n2", "type": "interrupt", "name": "manager approval"},
        ]
    }
    assert approval_node_names(schema) == ["manager approval"]


def test_the_node_id_is_used_when_it_has_no_name():
    assert approval_node_names({"nodes": [{"id": "n7", "type": "interrupt"}]}) == ["n7"]


def test_the_type_match_is_case_insensitive():
    assert approval_node_names({"nodes": [{"id": "n1", "type": "INTERRUPT"}]}) == ["n1"]


def test_a_workflow_without_one_reports_nothing():
    schema = {"nodes": [{"id": "n1", "type": "llm"}, {"id": "n2", "type": "files"}]}
    assert approval_node_names(schema) == []


def test_a_malformed_schema_does_not_raise():
    """Called while rendering a page; a bad schema must not take the page down."""
    for junk in (None, {}, {"nodes": None}, {"nodes": ["x"]}, [], "nodes"):
        assert approval_node_names(junk) == []


def test_the_node_type_matches_the_engine():
    """Pins the string against the enum the engine actually branches on."""
    from app.models.workflow_schemas import NodeType

    assert NodeType.INTERRUPT.value == "interrupt", (
        "the interrupt node type changed; approval_node_names still looks for 'interrupt' "
        "and would silently report no approval nodes at all"
    )


def test_an_interrupted_run_is_not_reported_as_a_crash():
    """Asserted on the source: reproducing it needs a live workflow run.

    The failure being guarded is a REGRESSION to indistinguishability — folding
    this back into workflow_failed produces no error and no test failure, just a
    caller who cannot tell a misconfiguration from an outage.
    """
    source = (_PY_ROOT / "app" / "api" / "project_runtime.py").read_text()
    tree = ast.parse(source)

    handler = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "_run_workflow_endpoint"
    )
    body = ast.get_source_segment(source, handler) or ""

    assert '"interrupted"' in body, "the interrupted outcome is no longer special-cased"
    assert "approval_required" in body, (
        "an interrupted run is folded back into workflow_failed; the caller cannot "
        "distinguish a misconfigured endpoint from a crashed run"
    )


def test_the_schema_preview_surfaces_it():
    """The admin has to be able to see it without an end-user hitting it first."""
    from app.api.projects import EndpointSchemaResponse

    assert "approval_nodes" in EndpointSchemaResponse.model_fields

    source = (_PY_ROOT / "app" / "api" / "projects.py").read_text()
    assert "approval_nodes=approval_node_names(" in source, (
        "the field exists but is never populated, so every endpoint reports none"
    )
