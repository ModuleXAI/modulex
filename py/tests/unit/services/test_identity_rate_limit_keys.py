"""Every request identity must declare its own sub-organization throttles.

`consume_sync_exec` used to read `.mcp_server_id`, `.mcp_key_id` and
`.mcp_oauth_grant_id` straight off whatever identity it was handed. That works
for exactly one identity: every Project request died with
`AttributeError: 'ProjectRequestIdentity' object has no attribute 'mcp_server_id'`
before the workflow ran, surfacing to the external caller as 502 execution_failed.

The tempting repair — give the Project identity null MCP fields — is worse than
the crash: the key would render as `ratelimit:sync_exec:mcp_server:None`, identical
for every project in every organization, so one busy project would throttle
unrelated tenants. These tests pin the interface instead, and pin that separation.
"""

from __future__ import annotations

import uuid

import pytest

from app.services.mcp.identity import McpServiceIdentity
from app.services.projects.execution import ProjectRequestIdentity

pytestmark = pytest.mark.unit


def _project(project_id=None, endpoint_id=None) -> ProjectRequestIdentity:
    return ProjectRequestIdentity(
        resource_organization_id=uuid.uuid4(),
        project_id=project_id or uuid.uuid4(),
        project_endpoint_id=endpoint_id or uuid.uuid4(),
        project_request_log_id=uuid.uuid4(),
        project_correlation_id=uuid.uuid4(),
    )


def _mcp() -> McpServiceIdentity:
    server_id = uuid.uuid4()
    return McpServiceIdentity(
        resource_organization_id=uuid.uuid4(),
        service_principal_id=server_id,
        mcp_server_id=server_id,
        mcp_tool_id=uuid.uuid4(),
        mcp_invocation_id=uuid.uuid4(),
        mcp_key_id=uuid.uuid4(),
        mcp_oauth_grant_id=None,
        correlation_id=uuid.uuid4(),
    )


@pytest.mark.parametrize("identity", [_project(), _mcp()], ids=["project", "mcp"])
def test_every_identity_declares_sync_exec_checks(identity):
    checks = identity.sync_exec_rate_limit_checks()
    assert checks, "an identity with no sub-org throttle silently loses a limit tier"
    for key, limit in checks:
        assert isinstance(key, str) and key.startswith("ratelimit:sync_exec:")
        assert isinstance(limit, int) and limit > 0


def test_usage_gate_never_reaches_into_identity_internals():
    """The crash was a field access, so the absence of one is what to pin."""
    import inspect

    from app.services import usage_gate

    source = inspect.getsource(usage_gate.consume_sync_exec)
    for leaked in ("mcp_server_id", "mcp_key_id", "mcp_oauth_grant_id"):
        assert f"request_identity.{leaked}" not in source, (
            f"usage_gate reads {leaked} off the identity again — this crashes "
            "on every non-MCP subject"
        )


def test_project_keys_never_collapse_across_projects():
    """The failure mode a null-field 'fix' would have introduced."""
    a, b = _project(), _project()
    keys_a = {key for key, _ in a.sync_exec_rate_limit_checks()}
    keys_b = {key for key, _ in b.sync_exec_rate_limit_checks()}

    assert keys_a.isdisjoint(keys_b), (
        "two unrelated projects share a rate-limit bucket; traffic to one would "
        "throttle another organization"
    )
    assert not any("None" in key for key in keys_a | keys_b)


def test_endpoints_of_one_project_are_throttled_separately():
    project_id = uuid.uuid4()
    a = _project(project_id=project_id)
    b = _project(project_id=project_id)

    keys_a = dict(a.sync_exec_rate_limit_checks())
    keys_b = dict(b.sync_exec_rate_limit_checks())

    shared = set(keys_a) & set(keys_b)
    assert shared == {f"ratelimit:sync_exec:project:{project_id}"}, (
        "the project-wide bucket must be shared and the per-endpoint one must not"
    )


def test_project_and_mcp_key_namespaces_cannot_collide():
    project_keys = {key for key, _ in _project().sync_exec_rate_limit_checks()}
    mcp_keys = {key for key, _ in _mcp().sync_exec_rate_limit_checks()}
    assert project_keys.isdisjoint(mcp_keys)
