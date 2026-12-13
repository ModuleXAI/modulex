"""Immutable trusted context passed from MCP transport to execution services."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from .auth import McpAuthenticatedPrincipal


@dataclass(frozen=True, slots=True)
class McpExecutionContext:
    server_id: uuid.UUID
    organization_id: uuid.UUID
    service_principal_id: uuid.UUID
    authentication_method: str
    credential_id: uuid.UUID
    actor_type: str
    actor_user_id: uuid.UUID | None
    tool_id: uuid.UUID
    tool_name: str
    invocation_id: uuid.UUID
    correlation_id: uuid.UUID
    resource_organization_id: uuid.UUID
    trigger_source: str
    deadline_at: datetime

    def __post_init__(self) -> None:
        if self.service_principal_id != self.server_id:
            raise ValueError("MCP execution service principal must equal server")
        if self.resource_organization_id != self.organization_id:
            raise ValueError("MCP payer must equal the server organization")
        if self.trigger_source != "mcp":
            raise ValueError("MCP execution trigger source is invalid")
        if self.deadline_at.tzinfo is None:
            raise ValueError("MCP execution deadline must be timezone-aware")
        if self.authentication_method == "server_key":
            if self.actor_type != "service_principal" or self.actor_user_id is not None:
                raise ValueError("MCP server-key actor context is invalid")
        elif self.authentication_method == "oauth":
            if self.actor_type != "delegated_user" or self.actor_user_id is None:
                raise ValueError("MCP OAuth actor context is invalid")
        else:
            raise ValueError("Unsupported MCP authentication method")

    @classmethod
    def from_principal(
        cls,
        principal: McpAuthenticatedPrincipal,
        *,
        tool_id: uuid.UUID,
        tool_name: str,
        invocation_id: uuid.UUID,
        correlation_id: uuid.UUID,
        deadline_seconds: int,
    ) -> McpExecutionContext:
        if not 1 <= deadline_seconds <= 180:
            raise ValueError("MCP deadline must be between 1 and 180 seconds")
        return cls(
            server_id=principal.server_id,
            organization_id=principal.organization_id,
            service_principal_id=principal.service_principal_id,
            authentication_method=principal.authentication_method,
            credential_id=principal.credential_id,
            actor_type=principal.actor_type,
            actor_user_id=principal.actor_user_id,
            tool_id=tool_id,
            tool_name=tool_name,
            invocation_id=invocation_id,
            correlation_id=correlation_id,
            resource_organization_id=principal.organization_id,
            trigger_source="mcp",
            deadline_at=datetime.now(UTC) + timedelta(seconds=deadline_seconds),
        )
