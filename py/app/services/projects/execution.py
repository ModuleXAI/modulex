"""Immutable trusted context and request identity for Project endpoint calls.

Mirrors app/services/mcp/context.py + identity.py. The HTTP adapter cannot supply
tenant, actor, endpoint or payer values: they are derived from the resolved Host,
the project's verifier, and control-plane state — never from client input.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

MIN_DEADLINE_SECONDS = 1
MAX_DEADLINE_SECONDS = 230


@dataclass(frozen=True, slots=True)
class ProjectRequestIdentity:
    """Organization-funded request identity for external end-user traffic.

    Deliberately exposes ``mcp_invocation_id = None`` and
    ``delegated_actor_user_id = None`` so it satisfies the existing
    ``mcp_request_identity`` duck type threaded through usage_gate,
    credit_management_service and the tool executor without those modules
    needing to learn about Projects. The attribution columns it persists are the
    project ones; the MCP columns stay NULL, which is exactly what the widened
    ``ck_org_credit_human_or_mcp_subject`` third branch requires.
    """

    resource_organization_id: uuid.UUID
    project_id: uuid.UUID
    project_endpoint_id: uuid.UUID
    project_request_log_id: uuid.UUID
    project_correlation_id: uuid.UUID
    project_external_user_id: uuid.UUID | None = None

    # --- mcp_request_identity duck-type surface -------------------------------
    # Read by usage_gate's and credit_management_service's idempotency-conflict
    # branches. NULL is correct: a project row genuinely has no MCP invocation,
    # so the conflict lookup narrows to `mcp_invocation_id IS NULL`.
    mcp_invocation_id: None = None
    delegated_actor_user_id: None = None

    def sync_exec_rate_limit_checks(self) -> list[tuple[str, int]]:
        """Per-project and per-endpoint throttles below the org-wide one.

        The MCP identity throttles per server and per credential; the equivalent
        blast radius here is the project and the individual endpoint. Deliberately
        NOT keyed on the external user — that is already rate-limited per subject
        earlier in the request path, and re-checking it here would consume the
        sync_exec class twice for one request.
        """
        return [
            (f"ratelimit:sync_exec:project:{self.project_id}", 60),
            (f"ratelimit:sync_exec:project_endpoint:{self.project_endpoint_id}", 30),
        ]

    def persistence_values(self) -> dict:
        return {
            "project_request_log_id": self.project_request_log_id,
            "project_id": self.project_id,
            "project_endpoint_id": self.project_endpoint_id,
            "project_external_user_id": self.project_external_user_id,
            "project_correlation_id": self.project_correlation_id,
        }


@dataclass(frozen=True, slots=True)
class ProjectExecutionContext:
    """What the runtime proved before any work started."""

    organization_id: uuid.UUID
    project_id: uuid.UUID
    project_slug: str
    endpoint_id: uuid.UUID
    endpoint_name: str
    endpoint_kind: str
    external_user_id: uuid.UUID | None
    external_subject: str
    request_log_id: uuid.UUID
    correlation_id: uuid.UUID
    resource_organization_id: uuid.UUID
    trigger_source: str
    deadline_at: datetime

    def __post_init__(self) -> None:
        if self.resource_organization_id != self.organization_id:
            raise ValueError("Project payer must equal the project organization")
        if self.trigger_source != "project":
            raise ValueError("Project execution trigger source is invalid")
        if self.deadline_at.tzinfo is None:
            raise ValueError("Project execution deadline must be timezone-aware")
        if self.endpoint_kind not in ("workflow", "assistant"):
            raise ValueError("Unsupported project endpoint kind")
        if not self.external_subject:
            raise ValueError("Project execution requires a verified subject")

    @classmethod
    def build(
        cls,
        *,
        organization_id: uuid.UUID,
        project_id: uuid.UUID,
        project_slug: str,
        endpoint_id: uuid.UUID,
        endpoint_name: str,
        endpoint_kind: str,
        external_user_id: uuid.UUID | None,
        external_subject: str,
        request_log_id: uuid.UUID,
        correlation_id: uuid.UUID,
        deadline_seconds: int,
    ) -> ProjectExecutionContext:
        if not MIN_DEADLINE_SECONDS <= deadline_seconds <= MAX_DEADLINE_SECONDS:
            raise ValueError(
                f"Project deadline must be between {MIN_DEADLINE_SECONDS} and "
                f"{MAX_DEADLINE_SECONDS} seconds"
            )
        return cls(
            organization_id=organization_id,
            project_id=project_id,
            project_slug=project_slug,
            endpoint_id=endpoint_id,
            endpoint_name=endpoint_name,
            endpoint_kind=endpoint_kind,
            external_user_id=external_user_id,
            external_subject=external_subject,
            request_log_id=request_log_id,
            correlation_id=correlation_id,
            resource_organization_id=organization_id,
            trigger_source="project",
            deadline_at=datetime.now(UTC) + timedelta(seconds=deadline_seconds),
        )

    # --- seam consumed by execute_workflow_awaitable --------------------------

    def request_identity(self) -> ProjectRequestIdentity:
        return ProjectRequestIdentity(
            resource_organization_id=self.resource_organization_id,
            project_id=self.project_id,
            project_endpoint_id=self.endpoint_id,
            project_request_log_id=self.request_log_id,
            project_correlation_id=self.correlation_id,
            project_external_user_id=self.external_user_id,
        )

    @property
    def execution_subject_id(self) -> uuid.UUID:
        """Subject used for org credential resolution during execution.

        The endpoint, never the external end-user: credentials belong to the
        organization and the admin's allowlist decides which of them an endpoint
        may use. This is an execution subject, never a usage or file-author
        identity.
        """
        return self.endpoint_id

    def remaining_seconds(self) -> int:
        delta = int((self.deadline_at - datetime.now(UTC)).total_seconds())
        return max(1, min(MAX_DEADLINE_SECONDS, delta))
