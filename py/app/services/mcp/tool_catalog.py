"""Explicit tool definitions and stable discovery pagination."""

from __future__ import annotations

import base64
import json
import uuid
from dataclasses import dataclass

from mcp.types import Tool, ToolAnnotations
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.mcp_publishing import McpBuiltinTool, McpServer, McpWorkflowTool
from app.models.workflow import Workflow
from app.models.workflow_deployment import WorkflowDeployment

from .auth import McpAuthenticatedPrincipal


def _object_schema(
    properties: dict,
    *,
    required: list[str] | None = None,
) -> dict:
    schema = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        schema["required"] = required
    return schema


_PAGINATION = {
    "cursor": {"type": "string", "maxLength": 2048},
    "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 50},
}


def _annotations(*, read_only: bool, open_world: bool = False) -> ToolAnnotations:
    return ToolAnnotations(
        readOnlyHint=read_only,
        destructiveHint=False,
        idempotentHint=read_only,
        openWorldHint=open_world,
    )


_BUILTIN_TOOLS: dict[str, Tool] = {
    "workflows_list_available": Tool(
        name="workflows_list_available",
        description="List workflows available on this MCP server.",
        inputSchema=_object_schema(dict(_PAGINATION)),
        annotations=_annotations(read_only=True),
    ),
    "files_list": Tool(
        name="files_list",
        description="List organization files in the root or one folder.",
        inputSchema=_object_schema(
            {
                "folder_id": {"type": ["string", "null"], "format": "uuid"},
                **_PAGINATION,
            }
        ),
        annotations=_annotations(read_only=True),
    ),
    "files_get_content": Tool(
        name="files_get_content",
        description="Read bounded text content from one organization file.",
        inputSchema=_object_schema(
            {
                "file_id": {"type": "string", "format": "uuid"},
                "max_characters": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100_000,
                    "default": 100_000,
                },
            },
            required=["file_id"],
        ),
        annotations=_annotations(read_only=True),
    ),
    "files_write_text": Tool(
        name="files_write_text",
        description="Create one text file in the organization workspace.",
        inputSchema=_object_schema(
            {
                "file_name": {"type": "string", "minLength": 1, "maxLength": 255},
                "content": {"type": "string", "maxLength": 100_000},
                "folder_id": {"type": ["string", "null"], "format": "uuid"},
            },
            required=["file_name", "content"],
        ),
        annotations=_annotations(read_only=False),
    ),
    "files_append_text": Tool(
        name="files_append_text",
        description="Append bounded text to one organization text file.",
        inputSchema=_object_schema(
            {
                "file_id": {"type": "string", "format": "uuid"},
                "content": {"type": "string", "minLength": 1, "maxLength": 100_000},
                "expected_content_version": {"type": "integer", "minimum": 1},
            },
            required=["file_id", "content"],
        ),
        annotations=_annotations(read_only=False),
    ),
    "knowledge_list": Tool(
        name="knowledge_list",
        description="List native knowledge bases available to this organization.",
        inputSchema=_object_schema(dict(_PAGINATION)),
        annotations=_annotations(read_only=True),
    ),
    "knowledge_search": Tool(
        name="knowledge_search",
        description="Search one native knowledge base and return bounded source-attributed matches.",
        inputSchema=_object_schema(
            {
                "knowledge_base_id": {"type": "string", "format": "uuid"},
                "query": {"type": "string", "minLength": 1, "maxLength": 2_000},
                "result_count": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 10,
                    "default": 5,
                },
                "max_context_characters": {
                    "type": "integer",
                    "minimum": 256,
                    "maximum": 40_000,
                    "default": 20_000,
                },
            },
            required=["knowledge_base_id", "query"],
        ),
        annotations=_annotations(read_only=True),
    ),
}


def get_builtin_tool_definition(name: str) -> Tool:
    try:
        return _BUILTIN_TOOLS[name].model_copy(deep=True)
    except KeyError as exc:
        raise ValueError("Unknown built-in MCP tool") from exc


def encode_tool_cursor(name: str, tool_id: uuid.UUID, *, server_version: int) -> str:
    raw = json.dumps(
        {"n": name, "i": str(tool_id), "v": server_version},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_tool_cursor(
    cursor: str, *, expected_server_version: int
) -> tuple[str, uuid.UUID]:
    try:
        if len(cursor) > 2048:
            raise ValueError
        padded = cursor + "=" * (-len(cursor) % 4)
        payload = json.loads(base64.b64decode(padded, altchars=b"-_", validate=True))
        if set(payload) != {"n", "i", "v"} or not isinstance(payload["n"], str):
            raise ValueError
        tool_id = uuid.UUID(payload["i"])
        version = int(payload["v"])
    except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid tool cursor") from exc
    if version != expected_server_version:
        raise ValueError("Tool cursor is stale")
    return payload["n"], tool_id


class McpCatalogError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class ResolvedMcpTool:
    kind: str
    id: uuid.UUID
    name: str
    input_schema: dict
    timeout_seconds: int
    workflow_id: uuid.UUID | None = None
    deployment_id: uuid.UUID | None = None


class McpToolCatalog:
    """Load an active server's explicit capabilities from canonical PostgreSQL state."""

    async def list_tools(
        self,
        principal: McpAuthenticatedPrincipal,
        *,
        cursor: str | None,
        page_size: int = 50,
    ) -> tuple[list[Tool], str | None]:
        async with AsyncSessionLocal() as db:
            server = (
                await db.execute(
                    select(McpServer).where(
                        McpServer.id == principal.server_id,
                        McpServer.organization_id == principal.organization_id,
                        McpServer.access_mode == "private",
                        McpServer.deleted_at.is_(None),
                        McpServer.revoked_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if server is None or server.auth_epoch != principal.auth_epoch:
                raise McpCatalogError("MCP server authorization changed")

            builtins = list(
                (
                    await db.execute(
                        select(McpBuiltinTool).where(
                            McpBuiltinTool.server_id == server.id,
                            McpBuiltinTool.organization_id == server.organization_id,
                            McpBuiltinTool.archived_at.is_(None),
                            McpBuiltinTool.deleted_at.is_(None),
                        )
                    )
                )
                .scalars()
                .all()
            )
            workflows = list(
                (
                    await db.execute(
                        select(McpWorkflowTool)
                        .join(
                            Workflow,
                            (Workflow.id == McpWorkflowTool.workflow_id)
                            & (Workflow.organization_id == McpWorkflowTool.organization_id),
                        )
                        .join(
                            WorkflowDeployment,
                            (
                                WorkflowDeployment.id
                                == McpWorkflowTool.source_deployment_id
                            )
                            & (
                                WorkflowDeployment.workflow_id
                                == McpWorkflowTool.workflow_id
                            )
                            & (
                                WorkflowDeployment.organization_id
                                == McpWorkflowTool.organization_id
                            ),
                        )
                        .where(
                            McpWorkflowTool.server_id == server.id,
                            McpWorkflowTool.organization_id == server.organization_id,
                            McpWorkflowTool.management_mode == server.workflow_scope,
                            McpWorkflowTool.archived_at.is_(None),
                            McpWorkflowTool.deleted_at.is_(None),
                            McpWorkflowTool.sync_status == "current",
                            McpWorkflowTool.published_input_schema.is_not(None),
                            McpWorkflowTool.schema_sha256.is_not(None),
                            Workflow.status != "archived",
                            Workflow.live_deployment_id
                            == McpWorkflowTool.source_deployment_id,
                        )
                    )
                )
                .scalars()
                .all()
            )

        entries: list[tuple[str, uuid.UUID, Tool]] = []
        for capability in builtins:
            entries.append(
                (
                    capability.tool_name,
                    capability.id,
                    get_builtin_tool_definition(capability.tool_name),
                )
            )
        for mapping in workflows:
            entries.append(
                (
                    mapping.external_name,
                    mapping.id,
                    Tool(
                        name=mapping.external_name,
                        description=mapping.published_description,
                        inputSchema=mapping.published_input_schema,
                        annotations=_annotations(read_only=False, open_world=True),
                    ),
                )
            )
        entries.sort(key=lambda entry: (entry[0], entry[1].hex))
        if len({name for name, _, _ in entries}) != len(entries):
            raise McpCatalogError("Duplicate active MCP tool names")

        start = 0
        if cursor:
            cursor_name, cursor_id = decode_tool_cursor(
                cursor, expected_server_version=server.version
            )
            cursor_key = (cursor_name, cursor_id.hex)
            while start < len(entries) and (entries[start][0], entries[start][1].hex) <= cursor_key:
                start += 1
        size = min(max(page_size, 1), 50)
        page = entries[start : start + size]
        next_cursor = None
        if start + size < len(entries) and page:
            next_cursor = encode_tool_cursor(
                page[-1][0], page[-1][1], server_version=server.version
            )
        return [entry[2] for entry in page], next_cursor

    async def resolve_tool(
        self, principal: McpAuthenticatedPrincipal, *, name: str
    ) -> ResolvedMcpTool:
        """Resolve one explicit capability and recheck all live tenant associations."""
        async with AsyncSessionLocal() as db:
            server = (
                await db.execute(
                    select(McpServer).where(
                        McpServer.id == principal.server_id,
                        McpServer.organization_id == principal.organization_id,
                        McpServer.access_mode == "private",
                        McpServer.deleted_at.is_(None),
                        McpServer.revoked_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            if server is None or server.auth_epoch != principal.auth_epoch:
                raise McpCatalogError("MCP server is unavailable")

            builtin = (
                await db.execute(
                    select(McpBuiltinTool).where(
                        McpBuiltinTool.server_id == server.id,
                        McpBuiltinTool.organization_id == server.organization_id,
                        McpBuiltinTool.tool_name == name,
                        McpBuiltinTool.archived_at.is_(None),
                        McpBuiltinTool.deleted_at.is_(None),
                    )
                )
            ).scalar_one_or_none()
            workflow_row = (
                await db.execute(
                    select(McpWorkflowTool, Workflow, WorkflowDeployment)
                    .join(
                        Workflow,
                        (Workflow.id == McpWorkflowTool.workflow_id)
                        & (Workflow.organization_id == McpWorkflowTool.organization_id),
                    )
                    .join(
                        WorkflowDeployment,
                        (WorkflowDeployment.id == McpWorkflowTool.source_deployment_id)
                        & (WorkflowDeployment.workflow_id == McpWorkflowTool.workflow_id)
                        & (
                            WorkflowDeployment.organization_id
                            == McpWorkflowTool.organization_id
                        ),
                    )
                    .where(
                        McpWorkflowTool.server_id == server.id,
                        McpWorkflowTool.organization_id == server.organization_id,
                        McpWorkflowTool.management_mode == server.workflow_scope,
                        McpWorkflowTool.external_name == name,
                        McpWorkflowTool.archived_at.is_(None),
                        McpWorkflowTool.deleted_at.is_(None),
                        McpWorkflowTool.sync_status == "current",
                        McpWorkflowTool.published_input_schema.is_not(None),
                        McpWorkflowTool.schema_sha256.is_not(None),
                        Workflow.status != "archived",
                        Workflow.live_deployment_id == McpWorkflowTool.source_deployment_id,
                    )
                )
            ).one_or_none()
        if builtin is not None and workflow_row is not None:
            raise McpCatalogError("Duplicate active MCP tool names")
        if builtin is not None:
            definition = get_builtin_tool_definition(builtin.tool_name)
            return ResolvedMcpTool(
                kind="builtin",
                id=builtin.id,
                name=builtin.tool_name,
                input_schema=definition.inputSchema,
                timeout_seconds=30,
            )
        if workflow_row is not None:
            mapping, workflow, deployment = workflow_row
            return ResolvedMcpTool(
                kind="workflow",
                id=mapping.id,
                name=mapping.external_name,
                input_schema=mapping.published_input_schema,
                timeout_seconds=mapping.timeout_seconds,
                workflow_id=workflow.id,
                deployment_id=deployment.id,
            )
        raise McpCatalogError("MCP tool is unavailable")
