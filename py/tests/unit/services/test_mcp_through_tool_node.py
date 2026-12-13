"""Calling an MCP server is the `tool` node's job, and this pins that it stays true.

Two independent design reviews were asked to specify an `mcp` node type and both came back
`belongs-behind-tool`, for the same reason: a `tool` node whose ToolDefinition is
`{integration_name: "mcp_server", service_name: <tool>, credential_id: <server>}` already executes
this end to end. A dedicated type would have carried exactly those three fields plus an
`input_mapping`, which is the `tool` node's shape spelled differently.

So the decision was to NOT add the type — and the risk of a decision like that is that the path it
depends on quietly stops working, with nothing failing until somebody tries it. These tests are
what makes the absence of a node type safe rather than merely cheaper.

The one thing genuinely missing was discoverability: nothing told a model that MCP lives behind
`tool`. That is now in the knowledge file, and pinned here too, because a note nobody checks drifts
into a lie.
"""
from __future__ import annotations

import json
import pathlib

import pytest

from app.models.workflow_schemas import NodeType, WorkflowDefinition

_PY_ROOT = pathlib.Path(__file__).resolve().parents[3]

MCP_INTEGRATION = "mcp_server"


def test_the_mcp_server_integration_exists():
    """The `tool` node reaches MCP by integration NAME, so the name is load-bearing — renaming the
    integration file would break every MCP node with nothing raising until a run."""
    path = _PY_ROOT / "app/integrations/tools/mcp_server_integration.json"
    assert path.exists(), path

    manifest = json.loads(path.read_text())
    assert manifest.get("name") == MCP_INTEGRATION, manifest.get("name")


def test_the_tool_loader_still_special_cases_mcp():
    """The whole path hangs off this branch. If it is renamed or removed, an MCP tool node silently
    loads zero tools and the agent behaves as though the server had nothing to offer."""
    source = (_PY_ROOT / "app/tools/auto_loader.py").read_text()

    assert 'integration_name == "mcp_server"' in source
    assert "async def _load_mcp_tools" in source


def test_mcp_tool_loading_is_scoped_to_the_organization():
    """A workflow names a credential id. Without the organization predicate it could name another
    tenant's MCP credential and connect to their server with their decrypted secrets."""
    source = (_PY_ROOT / "app/tools/auto_loader.py").read_text()
    loader = source.split("async def _load_mcp_tools", 1)[1].split("\n    async def ", 1)[0]

    assert "organization_id" in loader


def test_a_tool_node_can_be_authored_against_an_mcp_server():
    """The config a dedicated `mcp` node would have carried — server, tool, mapping — expressed in
    the type that already exists."""
    workflow = WorkflowDefinition.model_validate({
        "metadata": {"name": "t"},
        "state_schema": {"fields": {}},
        "nodes": [{
            "id": "call", "type": "tool", "x": 0, "y": 0,
            "tool_config": {
                "tool": {
                    "integration_name": MCP_INTEGRATION,
                    "service_name": "search_documents",
                    "credential_id": "cred-abc",
                },
                "input_mapping": {"query": "{{question.text}}"},
            },
        }],
        "edges": [],
    })

    tool = workflow.nodes[0].tool_config.tool
    assert tool.integration_name == MCP_INTEGRATION
    assert tool.service_name == "search_documents"     # which tool on that server
    assert tool.credential_id == "cred-abc"            # which server


def test_there_is_no_separate_mcp_node_type():
    """Pinned as a decision, not an oversight. If someone adds one later they will have to delete
    this test, and the docstring above tells them what two reviews concluded and why."""
    assert "mcp" not in {member.value for member in NodeType}


def test_the_knowledge_file_tells_the_model_where_mcp_lives():
    """A model that cannot find the path will invent one — most likely by asking for a node type
    that does not exist and reporting the failure as ours."""
    knowledge = json.loads(
        (_PY_ROOT / "data/ai_knowledge/static_knowledge.json").read_text()
    )
    tool_entry = next(
        e for e in knowledge["workflow_schema"]["node_types"] if e["type"] == "tool"
    )

    guidance = json.dumps(tool_entry.get("mcp_servers") or {})
    assert MCP_INTEGRATION in guidance
    assert "credential_id" in guidance
    assert "service_name" in guidance
