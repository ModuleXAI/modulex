from __future__ import annotations

import json
import uuid
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.services.mcp.publication import (
    McpPublicationError,
    PublishedWorkflowInterface,
    apply_current_interface,
    apply_invalid_interface,
    derive_workflow_input_schema,
    normalize_tool_name,
    scope_managed_tool_name,
    validate_builtin_tool_name,
)


@pytest.mark.asyncio
async def test_control_plane_translates_publication_validation_to_stable_error() -> None:
    from app.services.mcp.control_plane import McpControlPlaneError, McpControlPlaneService

    service = McpControlPlaneService(object())
    with pytest.raises(McpControlPlaneError) as exc_info:
        await service.set_builtin_tool(
            organization_id=uuid.uuid4(),
            server_id=uuid.uuid4(),
            tool_name="not_a_supported_capability",
            actor_user_id=uuid.uuid4(),
            enabled=True,
        )
    assert exc_info.value.code == "INVALID_TOOL_INTERFACE"
    assert exc_info.value.status_code == 422


@pytest.mark.asyncio
async def test_control_plane_translates_publication_lock_timeout(monkeypatch) -> None:
    from sqlalchemy.exc import OperationalError

    from app.services.mcp import control_plane

    async def lock_timeout(*_args):
        raise OperationalError(
            "lock", {}, type("DatabaseError", (), {"sqlstate": "55P03"})()
        )

    monkeypatch.setattr(control_plane, "lock_mcp_publication_scope", lock_timeout)
    service = control_plane.McpControlPlaneService(object())
    with pytest.raises(control_plane.McpControlPlaneError) as exc_info:
        await service._lock_scope(uuid.uuid4())
    assert exc_info.value.code == "PUBLICATION_BUSY"
    assert exc_info.value.status_code == 409


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("Customer Intake", "customer_intake"),
        ("  2026 Sales / Triage  ", "workflow_2026_sales_triage"),
        ("Already__Safe", "already_safe"),
        ("___", "workflow"),
    ],
)
def test_tool_name_normalization_is_deterministic(source: str, expected: str) -> None:
    assert normalize_tool_name(source) == expected


def test_tool_name_normalization_enforces_byte_budget() -> None:
    assert len(normalize_tool_name("A" * 200).encode("utf-8")) <= 64


def test_builtin_capability_registry_is_closed() -> None:
    assert validate_builtin_tool_name("files_list") == "files_list"
    with pytest.raises(McpPublicationError, match="not supported"):
        validate_builtin_tool_name("files_delete")


def test_workflow_schema_comes_from_deployed_state_contract_and_defaults() -> None:
    deployment_schema = {
        "metadata": {"name": "Research"},
        "state_schema": {
            "fields": {
                "query": {
                    "type": "string",
                    "description": "Question to investigate",
                    "required": True,
                    "reducer": "none",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum sources",
                    "required": False,
                    "default": 5,
                    "reducer": "none",
                },
                "metadata": {
                    "type": "object",
                    "required": False,
                    "reducer": "update",
                },
                "messages": {
                    "type": "messages",
                    "required": False,
                    "reducer": "add",
                },
            }
        },
    }

    result = derive_workflow_input_schema(
        deployment_schema,
        deployment_input={"limit": 3},
    )

    assert result == {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {
            "limit": {
                "type": "integer",
                "description": "Maximum sources",
                "default": 3,
            },
            "messages": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": True,
                },
            },
            "metadata": {"type": "object", "additionalProperties": True},
            "query": {"type": "string", "description": "Question to investigate"},
        },
        "required": ["query"],
        "additionalProperties": False,
    }
    assert len(json.dumps(result, separators=(",", ":")).encode("utf-8")) <= 65_536


def test_workflow_schema_rejects_missing_or_oversized_contracts() -> None:
    with pytest.raises(McpPublicationError, match="state schema"):
        derive_workflow_input_schema({}, {})

    oversized = {
        "state_schema": {
            "fields": {
                "query": {
                    "type": "string",
                    "description": "x" * 70_000,
                    "required": True,
                }
            }
        }
    }
    with pytest.raises(McpPublicationError, match="byte budget"):
        derive_workflow_input_schema(oversized, {})


def test_workflow_schema_rejects_invalid_defaults() -> None:
    schema = {
        "state_schema": {
            "fields": {
                "count": {"type": "integer", "required": False},
            }
        }
    }
    with pytest.raises(McpPublicationError, match="does not match"):
        derive_workflow_input_schema(schema, {"count": "not-an-integer"})


def test_workflow_schema_flattens_nested_input_envelope_defaults() -> None:
    """Stored defaults use ModuleX's nested ``{"type", "value"}`` envelope; the published
    contract must surface the runtime scalar, mirroring ``normalize_workflow_input``.
    Without flattening the wrapper dict fails validation against the scalar field type."""
    schema = {
        "state_schema": {
            "fields": {
                "sheet_name": {"type": "string", "required": False},
                "max_results": {"type": "integer", "required": False},
            }
        }
    }

    result = derive_workflow_input_schema(
        schema,
        deployment_input={
            "sheet_name": {"type": "string", "value": "Keywords"},
            "max_results": {"type": "integer", "value": 20},
        },
    )

    assert result["properties"]["sheet_name"] == {"type": "string", "default": "Keywords"}
    assert result["properties"]["max_results"] == {"type": "integer", "default": 20}


def test_workflow_schema_ignores_input_defaults_for_unknown_state_fields() -> None:
    """Schema drift can leave stored input keys with no matching state field. Runtime
    ignores them (LangGraph drops channels absent from the state), so publication does
    the same — the stale keys are dropped rather than failing the interface closed."""
    schema = {
        "state_schema": {
            "fields": {
                "query": {"type": "string", "required": True},
            }
        }
    }

    result = derive_workflow_input_schema(
        schema,
        deployment_input={
            "query": {"type": "string", "value": "hi"},
            "calendar_id": {"type": "string", "value": ""},  # stale: no such field
            "sheets_id": {"type": "string", "value": ""},
        },
    )

    assert set(result["properties"]) == {"query"}
    assert result["properties"]["query"] == {"type": "string", "default": "hi"}


def test_scope_managed_collision_uses_stable_workflow_suffix() -> None:
    workflow_id = uuid.UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")

    assert scope_managed_tool_name(
        "Release Notes",
        workflow_id,
        occupied_names={"release_notes"},
    ) == "release_notes_aaaaaaaa"
    assert scope_managed_tool_name(
        "files_list",
        workflow_id,
        occupied_names=set(),
    ) == "files_list_aaaaaaaa"


def test_published_workflow_interface_is_immutable() -> None:
    interface = PublishedWorkflowInterface(
        external_name="release_notes",
        description="Release notes",
        input_schema={"type": "object"},
        schema_sha256="a" * 64,
    )
    with pytest.raises(FrozenInstanceError):
        interface.external_name = "changed"


def test_invalid_interface_clears_callable_metadata() -> None:
    old_deployment_id = uuid.uuid4()
    new_deployment_id = uuid.uuid4()
    now = datetime.now(UTC)
    tool = SimpleNamespace(
        source_deployment_id=old_deployment_id,
        published_input_schema={"type": "object"},
        schema_sha256="a" * 64,
        sync_status="current",
        sync_error_code=None,
        synced_at=None,
        updated_at=None,
    )

    apply_invalid_interface(
        tool,
        deployment_id=new_deployment_id,
        error_code="INVALID_TOOL_INTERFACE",
        now=now,
    )

    assert tool.source_deployment_id == new_deployment_id
    assert tool.published_input_schema is None
    assert tool.schema_sha256 is None
    assert tool.sync_status == "invalid"
    assert tool.sync_error_code == "INVALID_TOOL_INTERFACE"
    assert tool.synced_at == now
    assert tool.updated_at == now


def test_current_interface_replaces_callable_metadata() -> None:
    deployment_id = uuid.uuid4()
    now = datetime.now(UTC)
    interface = PublishedWorkflowInterface(
        external_name="release_notes",
        description="Current release notes",
        input_schema={"type": "object", "additionalProperties": False},
        schema_sha256="b" * 64,
    )
    tool = SimpleNamespace(
        source_deployment_id=uuid.uuid4(),
        external_name="release_notes",
        published_description="Old",
        published_input_schema=None,
        schema_sha256=None,
        sync_status="invalid",
        sync_error_code="INVALID_TOOL_INTERFACE",
        synced_at=None,
        updated_at=None,
    )

    apply_current_interface(
        tool,
        interface=interface,
        deployment_id=deployment_id,
        now=now,
    )

    assert tool.source_deployment_id == deployment_id
    assert tool.external_name == "release_notes"
    assert tool.published_description == "Current release notes"
    assert tool.published_input_schema == interface.input_schema
    assert tool.schema_sha256 == "b" * 64
    assert tool.sync_status == "current"
    assert tool.sync_error_code is None
