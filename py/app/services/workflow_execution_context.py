"""What an ordinary in-app run knows about itself.

Two execution contexts already existed, both for callers from outside the product: the MCP gateway
builds one per invocation, the Projects runtime one per request. Each answers the same three
questions — who pays, what kind of caller this is, and whose credentials the run may resolve — and
`execute_workflow_awaitable` reads exactly that seam.

A run started from the builder, an API key, a schedule or a webhook had no such object, because
nothing had needed one: those paths pass `organization_id` and `user_id` down as loose arguments.
The sub-workflow node is what made the gap matter. It refuses to start a child it cannot attribute,
so on every path without a context it refused always — the node type could be authored, validated,
deployed and never once run.

The one thing this must NOT do is present itself as an MCP identity. Several attribution paths read
`mcp_request_identity is not None` to mean "no human is attributable here: bill the identity and
fail closed". An in-app run is the opposite case — a person or a key acted, and the ordinary
`user_id` / `api_key_id` columns are where that belongs — so `request_identity()` returns None and
those branches keep seeing what they saw before.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional


@dataclass(frozen=True, slots=True)
class PlatformExecutionContext:
    """An in-app run: the organization pays, and a person or an API key acted."""

    organization_id: Any
    user_id: Any = None
    api_key_id: Any = None
    trigger_source: str = "manual"

    # --- seam consumed by execute_workflow_awaitable --------------------------

    def request_identity(self) -> Optional[Any]:
        """None, deliberately — see the module docstring.

        Present as a method rather than absent so the caller takes the branch that reads
        `trigger_source` and `execution_subject_id` from this object instead of the one that
        assumes an MCP context.
        """
        return None

    @property
    def execution_subject_id(self) -> Any:
        """Subject used for org credential resolution inside the child run.

        The same actor as the parent: a sub-workflow runs on behalf of whoever started the run that
        called it, and giving the child a different subject would let it reach credentials the
        caller could not.
        """
        return self.user_id
