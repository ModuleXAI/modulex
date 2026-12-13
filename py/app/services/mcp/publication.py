"""Validation and schema publication for MCP tools."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from jsonschema import Draft202012Validator

from .limits import (
    BUILTIN_TOOL_NAMES,
    MAX_PARAMETER_DESCRIPTION_BYTES,
    MAX_SYNC_ERROR_CODE_BYTES,
    MAX_TOOL_DESCRIPTION_BYTES,
    MAX_TOOL_NAME_BYTES,
    MAX_WORKFLOW_SCHEMA_BYTES,
)


class McpPublicationError(ValueError):
    """A workflow or capability cannot be safely published."""


@dataclass(frozen=True, slots=True)
class PublishedWorkflowInterface:
    """Validated, bounded interface derived from one immutable live deployment."""

    external_name: str
    description: str | None
    input_schema: dict[str, Any]
    schema_sha256: str


_STATE_TYPE_TO_JSON_SCHEMA: dict[str, dict[str, Any]] = {
    "string": {"type": "string"},
    "integer": {"type": "integer"},
    "float": {"type": "number"},
    "boolean": {"type": "boolean"},
    "object": {"type": "object", "additionalProperties": True},
    "array": {"type": "array", "items": {}},
    "messages": {
        "type": "array",
        "items": {"type": "object", "additionalProperties": True},
    },
}


def normalize_tool_name(value: str) -> str:
    """Return a deterministic MCP-safe name; uniqueness is enforced per server."""
    normalized = unicodedata.normalize("NFKD", value or "").encode("ascii", "ignore").decode()
    normalized = re.sub(r"[^a-zA-Z0-9]+", "_", normalized).strip("_").lower()
    normalized = re.sub(r"_+", "_", normalized)
    if not normalized:
        normalized = "workflow"
    if not normalized[0].isalpha():
        normalized = f"workflow_{normalized}"
    return normalized.encode("utf-8")[:MAX_TOOL_NAME_BYTES].decode("utf-8").rstrip("_")


def validate_builtin_tool_name(value: str) -> str:
    if value not in BUILTIN_TOOL_NAMES:
        raise McpPublicationError(f"Built-in MCP tool '{value}' is not supported")
    return value


def scope_managed_tool_name(
    source_name: str,
    workflow_id: uuid.UUID,
    *,
    occupied_names: set[str],
) -> str:
    """Choose a deterministic broad-scope name without changing existing names."""
    base = normalize_tool_name(source_name)
    if base not in occupied_names and base not in BUILTIN_TOOL_NAMES:
        return base

    suffix = workflow_id.hex[:8]
    base_budget = MAX_TOOL_NAME_BYTES - len(suffix) - 1
    candidate_base = base[:base_budget].rstrip("_") or "workflow"
    candidate = f"{candidate_base}_{suffix}"
    if candidate not in occupied_names and candidate not in BUILTIN_TOOL_NAMES:
        return candidate
    return f"workflow_{workflow_id.hex}"


def _field_schema(field_name: str, field: dict[str, Any]) -> dict[str, Any]:
    state_type = str(field.get("type", ""))
    try:
        result = dict(_STATE_TYPE_TO_JSON_SCHEMA[state_type])
    except KeyError as exc:
        raise McpPublicationError(
            f"State field '{field_name}' has unsupported type '{state_type}'"
        ) from exc

    description = field.get("description")
    if description is not None:
        if not isinstance(description, str):
            raise McpPublicationError(f"State field '{field_name}' has an invalid description")
        if len(description.encode("utf-8")) > MAX_PARAMETER_DESCRIPTION_BYTES:
            raise McpPublicationError(
                f"State field '{field_name}' description exceeds its byte budget"
            )
        if description:
            result["description"] = description
    return result


def _flatten_input_default(value: Any) -> Any:
    """Unwrap ModuleX's stored ``{"type", "value"}`` input envelope to its runtime value.

    Deployment input defaults are persisted nested (``{"query": {"type": "string",
    "value": "..."}}``) and flattened by ``app.api.workflows.normalize_workflow_input``
    before execution. The published tool schema must mirror the value the workflow
    actually receives at runtime — the scalar ``value`` — not the storage wrapper, which
    would never validate against the field's declared scalar type.
    """
    if isinstance(value, dict) and "value" in value and "type" in value:
        return value["value"]
    return value


def derive_workflow_input_schema(
    deployment_schema: dict[str, Any],
    deployment_input: dict[str, Any] | None,
) -> dict[str, Any]:
    """Derive the external contract from one immutable deployment snapshot.

    Runtime inputs map directly to ModuleX state fields. Deployment defaults override
    field defaults because the workflow execution path applies them in that order.
    Stored defaults use the nested ``{"type", "value"}`` envelope, so each is flattened
    to its runtime value before type validation (mirroring ``normalize_workflow_input``).
    """
    state_schema = deployment_schema.get("state_schema")
    fields = state_schema.get("fields") if isinstance(state_schema, dict) else None
    if not isinstance(fields, dict):
        raise McpPublicationError("The deployed workflow has no valid state schema")
    if not isinstance(deployment_input or {}, dict):
        raise McpPublicationError("The deployed workflow input defaults must be an object")

    # Stored input can carry keys that are no longer state fields (schema drift over a
    # workflow's lifetime — e.g. an input parameter later removed from the state schema).
    # Runtime tolerates these: LangGraph drops input keys absent from the state channels,
    # so the workflow still executes. Publication mirrors that leniency — unknown keys
    # simply never become tool parameters, rather than failing the whole interface closed.
    supplied_defaults = deployment_input or {}

    properties: dict[str, Any] = {}
    required: list[str] = []
    for field_name in sorted(fields):
        if not isinstance(field_name, str) or not field_name or len(field_name.encode()) > 128:
            raise McpPublicationError("State field names must be non-empty and at most 128 bytes")
        field = fields[field_name]
        if not isinstance(field, dict):
            raise McpPublicationError(f"State field '{field_name}' is invalid")
        property_schema = _field_schema(field_name, field)
        has_default = field_name in supplied_defaults or field.get("default") is not None
        if has_default:
            default = _flatten_input_default(
                supplied_defaults.get(field_name, field.get("default"))
            )
            errors = list(Draft202012Validator(property_schema).iter_errors(default))
            if errors:
                raise McpPublicationError(
                    f"Default for state field '{field_name}' does not match its declared type"
                )
            property_schema["default"] = default
        elif field.get("required") is True:
            required.append(field_name)
        properties[field_name] = property_schema

    result: dict[str, Any] = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        result["required"] = required
    encoded = json.dumps(result, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(encoded) > MAX_WORKFLOW_SCHEMA_BYTES:
        raise McpPublicationError("Published workflow schema exceeds its byte budget")
    return result


def prepare_workflow_interface(
    *,
    server,
    workflow,
    deployment,
    requested_name: str | None,
    description_override: str | None,
    timeout_seconds: int,
) -> PublishedWorkflowInterface:
    """Validate and derive a publishable interface without mutating persistence."""
    if not (
        server.organization_id == workflow.organization_id == deployment.organization_id
    ):
        raise McpPublicationError("Server, workflow, and deployment organization must align")
    if deployment.workflow_id != workflow.id:
        raise McpPublicationError("Deployment does not belong to the workflow")
    if workflow.live_deployment_id is None or deployment.id != workflow.live_deployment_id:
        raise McpPublicationError("Only the workflow's active deployment can be published")
    if workflow.status == "archived":
        raise McpPublicationError("Archived workflows cannot be published")
    if not 1 <= timeout_seconds <= 180:
        raise McpPublicationError("Workflow timeout must be between 1 and 180 seconds")

    external_name = normalize_tool_name(requested_name or deployment.name or workflow.name)
    if external_name in BUILTIN_TOOL_NAMES:
        raise McpPublicationError(f"Tool name '{external_name}' is reserved")
    description = description_override if description_override is not None else deployment.description
    if description is not None:
        description = description.strip()
        if len(description.encode("utf-8")) > MAX_TOOL_DESCRIPTION_BYTES:
            raise McpPublicationError("Published tool description exceeds its byte budget")
    schema = derive_workflow_input_schema(deployment.workflow_schema, deployment.input)
    schema_bytes = json.dumps(schema, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return PublishedWorkflowInterface(
        external_name=external_name,
        description=description or None,
        input_schema=schema,
        schema_sha256=hashlib.sha256(schema_bytes).hexdigest(),
    )


def new_workflow_mapping(
    *,
    server,
    workflow,
    deployment,
    interface: PublishedWorkflowInterface,
    actor_user_id: uuid.UUID,
    description_overridden: bool,
    timeout_seconds: int,
    management_mode: str,
):
    """Build a new persistence row from a previously validated interface."""
    from app.models.mcp_publishing import McpWorkflowTool

    if management_mode not in {"selected", "all_deployed"}:
        raise McpPublicationError("Unsupported workflow management mode")
    server_scope = getattr(server, "workflow_scope", None) or "selected"
    if server_scope != management_mode:
        raise McpPublicationError("Workflow management mode must match the server scope")
    return McpWorkflowTool(
        id=uuid.uuid4(),
        server_id=server.id,
        organization_id=server.organization_id,
        management_mode=management_mode,
        workflow_id=workflow.id,
        source_deployment_id=deployment.id,
        external_name=interface.external_name,
        published_description=interface.description,
        description_overridden=description_overridden,
        published_input_schema=interface.input_schema,
        parameter_description_overrides={},
        schema_sha256=interface.schema_sha256,
        sync_status="current",
        sync_error_code=None,
        timeout_seconds=timeout_seconds,
        created_by_user_id=actor_user_id,
    )


def apply_current_interface(
    tool,
    *,
    interface: PublishedWorkflowInterface,
    deployment_id: uuid.UUID,
    now: datetime,
) -> None:
    """Advance one stable mapping to a validated live deployment interface."""
    tool.source_deployment_id = deployment_id
    tool.external_name = interface.external_name
    tool.published_description = interface.description
    tool.published_input_schema = interface.input_schema
    tool.schema_sha256 = interface.schema_sha256
    tool.sync_status = "current"
    tool.sync_error_code = None
    tool.synced_at = now
    tool.updated_at = now


def apply_invalid_interface(
    tool,
    *,
    deployment_id: uuid.UUID | None,
    error_code: str,
    now: datetime,
) -> None:
    """Fail a mapping closed while preserving its stable identity and bounded reason."""
    if not error_code or len(error_code.encode("utf-8")) > MAX_SYNC_ERROR_CODE_BYTES:
        raise McpPublicationError("Workflow publication error code exceeds its byte budget")
    if deployment_id is not None:
        tool.source_deployment_id = deployment_id
    tool.published_input_schema = None
    tool.schema_sha256 = None
    tool.sync_status = "invalid"
    tool.sync_error_code = error_code
    tool.synced_at = now
    tool.updated_at = now


def prepare_workflow_tool(
    *,
    server,
    workflow,
    deployment,
    actor_user_id: uuid.UUID,
    requested_name: str | None,
    description_override: str | None,
    timeout_seconds: int,
):
    """Compatibility wrapper for explicit selected-mode publication."""
    interface = prepare_workflow_interface(
        server=server,
        workflow=workflow,
        deployment=deployment,
        requested_name=requested_name,
        description_override=description_override,
        timeout_seconds=timeout_seconds,
    )
    return new_workflow_mapping(
        server=server,
        workflow=workflow,
        deployment=deployment,
        interface=interface,
        actor_user_id=actor_user_id,
        description_overridden=description_override is not None,
        timeout_seconds=timeout_seconds,
        management_mode="selected",
    )
