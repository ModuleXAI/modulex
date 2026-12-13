"""Closed request identity for organization-paid MCP service-principal usage."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from .context import McpExecutionContext


@dataclass(frozen=True, slots=True)
class McpServiceIdentity:
    resource_organization_id: uuid.UUID
    service_principal_id: uuid.UUID
    mcp_server_id: uuid.UUID
    mcp_tool_id: uuid.UUID
    mcp_invocation_id: uuid.UUID
    mcp_key_id: uuid.UUID | None
    mcp_oauth_grant_id: uuid.UUID | None
    correlation_id: uuid.UUID
    delegated_actor_user_id: uuid.UUID | None = None

    def __post_init__(self) -> None:
        if self.service_principal_id != self.mcp_server_id:
            raise ValueError("MCP service principal must equal server")
        if (self.mcp_key_id is None) == (self.mcp_oauth_grant_id is None):
            raise ValueError("MCP usage requires exactly one credential identity")

    @classmethod
    def from_context(cls, context: McpExecutionContext) -> McpServiceIdentity:
        return cls(
            resource_organization_id=context.resource_organization_id,
            service_principal_id=context.service_principal_id,
            mcp_server_id=context.server_id,
            mcp_tool_id=context.tool_id,
            mcp_invocation_id=context.invocation_id,
            mcp_key_id=(
                context.credential_id if context.authentication_method == "server_key" else None
            ),
            mcp_oauth_grant_id=(
                context.credential_id if context.authentication_method == "oauth" else None
            ),
            correlation_id=context.correlation_id,
            delegated_actor_user_id=context.actor_user_id,
        )

    def sync_exec_rate_limit_checks(self) -> list[tuple[str, int]]:
        """Per-server and per-credential throttles below the org-wide one.

        Declared here rather than read field-by-field by usage_gate, which is how
        `persistence_values` already works: the caller must not need to know
        which identity it holds. A caller that reaches for `.mcp_server_id`
        directly crashes on any non-MCP identity, and "fixing" that by adding a
        null field would collapse every other subject into one shared bucket.
        """
        return [
            (f"ratelimit:sync_exec:mcp_server:{self.mcp_server_id}", 60),
            (
                "ratelimit:sync_exec:mcp_credential:"
                f"{self.mcp_key_id or self.mcp_oauth_grant_id}",
                30,
            ),
        ]

    def persistence_values(self) -> dict:
        return {
            "mcp_invocation_id": self.mcp_invocation_id,
            "mcp_server_id": self.mcp_server_id,
            "mcp_service_principal_id": self.service_principal_id,
            "mcp_tool_id": self.mcp_tool_id,
            "mcp_key_id": self.mcp_key_id,
            "mcp_oauth_grant_id": self.mcp_oauth_grant_id,
            "correlation_id": self.correlation_id,
        }
