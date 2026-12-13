from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.routing import iter_route_contexts
from pydantic import ValidationError

from app.api.mcp_servers import (
    CreateMcpServerRequest,
    CreateMcpServerResponse,
    McpKeyResponse,
    McpServerResponse,
    McpWorkflowToolResponse,
    ReconcileMcpWorkflowScopeRequest,
    RotateMcpKeyRequest,
    UpdateMcpServerRequest,
    WorkflowToolSelection,
)
from app.core.auth import organization_admin_required
from app.main import app
from app.models.mcp_publishing import McpServer, McpServerApiKey
from app.services.mcp.control_plane import (
    McpControlPlaneError,
    build_server_key,
    validate_key_expiration,
)


def test_control_plane_routes_are_registered_separately_from_data_plane() -> None:
    routes = {(route.path, next(iter(route.methods))) for route in iter_route_contexts(app.routes) if route.methods}
    assert any(
        route.path == "/mcp/servers" and "POST" in route.methods for route in iter_route_contexts(app.routes)
    )
    assert any(path == "/mcp/servers/{server_id}/keys" for path, _ in routes)
    assert any(path.startswith("/mcp/serve/") for path, _ in routes)
    assert any(
        route.path == "/mcp/workflow-candidates" and "GET" in route.methods
        for route in iter_route_contexts(app.routes)
    )
    assert not any(
        route.path.startswith("/mcp/serve/")
        for route in __import__("app.api.mcp_servers", fromlist=["router"]).router.routes
    )

    candidate_route = next(
        route for route in iter_route_contexts(app.routes) if route.path == "/mcp/workflow-candidates"
    )
    assert organization_admin_required in {
        dependency.call for dependency in candidate_route.dependant.dependencies
    }


def test_server_creation_contract_is_private_and_has_no_tenant_override() -> None:
    request = CreateMcpServerRequest(name="Production assistants", initial_key_name="Desktop")
    assert request.access_mode == "private"
    assert "organization_id" not in request.model_fields_set
    assert "server_id" not in request.__class__.model_fields
    assert "owner_user_id" not in request.__class__.model_fields
    with pytest.raises(ValidationError):
        CreateMcpServerRequest(
            name="Public",
            initial_key_name="Desktop",
            access_mode="public",
        )


def test_server_creation_accepts_transactional_workflow_selection() -> None:
    workflow_id = uuid.uuid4()
    request = CreateMcpServerRequest(
        name="Selected workflows",
        initial_key_name="Desktop",
        workflow_scope="selected",
        workflow_tools=[{"workflow_id": workflow_id, "timeout_seconds": 120}],
    )

    assert request.workflow_scope == "selected"
    assert request.workflow_tools == [
        WorkflowToolSelection(workflow_id=workflow_id, timeout_seconds=120)
    ]
    with pytest.raises(ValidationError):
        CreateMcpServerRequest(
            name="Broad",
            initial_key_name="Desktop",
            workflow_scope="all_deployed",
            workflow_tools=[{"workflow_id": workflow_id}],
        )
    with pytest.raises(ValidationError):
        CreateMcpServerRequest(
            name="Duplicate",
            initial_key_name="Desktop",
            workflow_tools=[
                {"workflow_id": workflow_id},
                {"workflow_id": workflow_id},
            ],
        )


def test_one_time_secret_is_only_present_in_creation_response() -> None:
    now = datetime.now(UTC)
    server = McpServerResponse(
        id=str(uuid.uuid4()),
        organization_id=str(uuid.uuid4()),
        name="Production",
        description=None,
        status="active",
        access_mode="private",
        oauth_enabled=False,
        workflow_scope="selected",
        publication_status="healthy",
        workflow_tool_counts={
            "current": 0,
            "invalid": 0,
            "archived": 0,
            "unmaterialized": 0,
        },
        version=1,
        serve_url="https://api.example.test/mcp/serve/server",
        created_at=now,
        updated_at=now,
    )
    key_metadata = {
        "id": str(uuid.uuid4()),
        "name": "Desktop",
        "key_hint": "12345678",
        "rate_limit_per_minute": 60,
        "not_before": now,
        "expires_at": now + timedelta(days=90),
        "created_at": now,
        "revoked_at": None,
    }
    safe_key = McpKeyResponse(**key_metadata)
    assert "key" not in safe_key.model_dump()

    created = CreateMcpServerResponse(
        server=server,
        initial_key={**key_metadata, "key": "mx_mcp_" + "A" * 43},
        publication_summary={
            "publication_status": "healthy",
            "current": 0,
            "invalid": 0,
            "archived": 0,
            "unmaterialized": 0,
        },
    )
    assert created.initial_key.key.startswith("mx_mcp_")
    assert "key_hash" not in created.model_dump_json()


def test_key_builder_never_places_plaintext_on_model() -> None:
    server = McpServer(id=uuid.uuid4(), organization_id=uuid.uuid4(), name="Production")
    record, plaintext = build_server_key(
        server=server,
        actor_user_id=uuid.uuid4(),
        name="Desktop",
        expires_at=datetime.now(UTC) + timedelta(days=30),
        rate_limit_per_minute=60,
    )
    assert plaintext.startswith("mx_mcp_")
    assert record.server_id == server.id
    assert record.organization_id == server.organization_id
    assert record.key_hash not in plaintext
    assert not hasattr(record, "key")


def test_key_expiration_and_rotation_grace_are_bounded() -> None:
    now = datetime.now(UTC)
    assert validate_key_expiration(now + timedelta(days=1), now=now) > now
    with pytest.raises(McpControlPlaneError, match="365 days"):
        validate_key_expiration(now + timedelta(days=366), now=now)
    with pytest.raises(ValidationError):
        RotateMcpKeyRequest(grace_hours=25)


def test_response_models_never_serialize_hashes() -> None:
    assert "key_hash" not in McpKeyResponse.model_fields
    assert "key_hash" not in CreateMcpServerResponse.model_fields
    assert "key_hash" in McpServerApiKey.__table__.columns


def test_control_plane_exposes_complete_soft_lifecycle_contracts() -> None:
    paths: dict[str, set[str]] = {}
    for route in iter_route_contexts(app.routes):
        if route.methods:
            paths.setdefault(route.path, set()).update(route.methods)
    base = "/mcp/servers/{server_id}/workflow-tools"
    assert "GET" in paths[base]
    assert "PATCH" in paths["/mcp/servers/{server_id}"]
    assert "POST" in paths[f"{base}/{{tool_id}}/archive"]
    assert "POST" in paths[f"{base}/{{tool_id}}/restore"]
    assert "DELETE" in paths[f"{base}/{{tool_id}}"]
    assert "GET" in paths["/mcp/servers/{server_id}/builtin-tools"]
    assert "POST" in paths[
        "/mcp/servers/{server_id}/workflow-tools/reconcile"
    ]

    update = UpdateMcpServerRequest(expected_version=4, name="Renamed")
    assert update.expected_version == 4
    assert "organization_id" not in update.__class__.model_fields
    assert "workflow_scope" not in update.__class__.model_fields
    assert ReconcileMcpWorkflowScopeRequest(expected_version=7).expected_version == 7
    assert {
        "workflow_name",
        "source_deployment_version",
        "sync_error_code",
        "managed_by_scope",
    } <= set(McpWorkflowToolResponse.model_fields)
    with pytest.raises(ValidationError):
        UpdateMcpServerRequest(expected_version=0, access_mode="public")
