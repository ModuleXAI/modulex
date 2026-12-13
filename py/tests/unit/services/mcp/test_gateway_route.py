"""Contract tests for the universal MCP gateway surface.

The transport shell is shared with /mcp/serve (already covered); these tests
pin the gateway-specific behavior: discovery metadata, the selection-tool
overlay, choose_organization interception, and the execution principal shape.
"""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.api.mcp_gateway import (
    CHOOSE_ORGANIZATION_TOOL,
    LIST_ORGANIZATIONS_TOOL,
    _GatewayCatalog,
    _GatewayExecution,
)
from app.core.config import settings
from app.services.mcp.gateway_identity import (
    GatewayIdentity,
    GatewayResolution,
    McpGatewayIdentityError,
    OrganizationOption,
)
from app.services.mcp.gateway_provisioning import build_gateway_principal
from app.services.mcp.oauth import (
    MCP_GATEWAY_OAUTH_SCOPES,
    build_gateway_protected_resource_metadata,
    canonical_gateway_resource,
    gateway_configured,
    gateway_oauth_challenge,
)
from app.services.mcp.oauth_token import McpOAuthClaims

ORG_A = uuid.uuid4()
ORG_B = uuid.uuid4()
USER_ID = uuid.uuid4()

CLAIMS = McpOAuthClaims(
    subject="user_2abc",
    client_id="client_123",
    scopes=frozenset({"openid"}),
    audiences=("https://connect.example.test/mcp",),
)


def _resolution(state: str, *, active: uuid.UUID | None = None) -> GatewayResolution:
    identity = None
    if state == "active":
        identity = GatewayIdentity(
            user_id=USER_ID,
            organization_id=active or ORG_A,
            clerk_subject="user_2abc",
            oauth_client_id="client_123",
        )
    options = (
        ()
        if state == "no_organizations"
        else (
            OrganizationOption(ORG_A, "Acme", "admin"),
            OrganizationOption(ORG_B, "Globex", "owner"),
        )
    )
    return GatewayResolution(state=state, identity=identity, options=options)


def _content_payload(result: dict) -> dict:
    assert result["isError"] is False
    return json.loads(result["content"][0]["text"])


# -- discovery ----------------------------------------------------------------


def test_gateway_discovery_is_bound_to_the_canonical_connect_resource() -> None:
    with (
        patch.object(settings, "MCP_OAUTH_ENABLED", True),
        patch.object(settings, "MCP_OAUTH_ISSUER", "https://identity.example.test/"),
        patch.object(settings, "MCP_GATEWAY_BASE_URL", "https://connect.example.test/"),
    ):
        assert gateway_configured() is True
        assert canonical_gateway_resource() == "https://connect.example.test/mcp"
        assert build_gateway_protected_resource_metadata() == {
            "resource": "https://connect.example.test/mcp",
            "authorization_servers": ["https://identity.example.test"],
            "scopes_supported": list(MCP_GATEWAY_OAUTH_SCOPES),
            "bearer_methods_supported": ["header"],
        }
        challenge = gateway_oauth_challenge(error="invalid_token")
        assert (
            'resource_metadata="https://connect.example.test/'
            '.well-known/oauth-protected-resource/mcp"' in challenge
        )
        assert 'error="invalid_token"' in challenge


def test_gateway_stays_dark_unless_fully_configured() -> None:
    cases = [
        {"MCP_OAUTH_ENABLED": False},
        {"MCP_OAUTH_ISSUER": ""},
        {"MCP_GATEWAY_BASE_URL": "http://connect.example.test"},
    ]
    for overrides in cases:
        values = {
            "MCP_OAUTH_ENABLED": True,
            "MCP_OAUTH_ISSUER": "https://identity.example.test",
            "MCP_GATEWAY_BASE_URL": "https://connect.example.test",
            **overrides,
        }
        with (
            patch.object(settings, "MCP_OAUTH_ENABLED", values["MCP_OAUTH_ENABLED"]),
            patch.object(settings, "MCP_OAUTH_ISSUER", values["MCP_OAUTH_ISSUER"]),
            patch.object(
                settings, "MCP_GATEWAY_BASE_URL", values["MCP_GATEWAY_BASE_URL"]
            ),
        ):
            assert gateway_configured() is False


# -- catalog overlay ----------------------------------------------------------


class _StubDelegateCatalog:
    async def list_tools(self, principal, *, cursor, page_size=50):
        tool = LIST_ORGANIZATIONS_TOOL.model_copy(deep=True)
        tool.name = "acme__send_email"
        return [tool], "next-cursor"


async def test_selection_state_lists_only_selection_tools() -> None:
    catalog = _GatewayCatalog(_resolution("selection_required"), principal=None)
    tools, cursor = await catalog.list_tools(None, cursor=None)
    assert [tool.name for tool in tools] == [
        LIST_ORGANIZATIONS_TOOL.name,
        CHOOSE_ORGANIZATION_TOOL.name,
    ]
    assert cursor is None


async def test_no_organizations_state_hides_choose_tool() -> None:
    catalog = _GatewayCatalog(_resolution("no_organizations"), principal=None)
    tools, _ = await catalog.list_tools(None, cursor=None)
    assert [tool.name for tool in tools] == [LIST_ORGANIZATIONS_TOOL.name]


async def test_active_state_prepends_selection_tools_on_first_page_only() -> None:
    catalog = _GatewayCatalog(_resolution("active"), principal=object())
    catalog._delegate = _StubDelegateCatalog()

    first_page, cursor = await catalog.list_tools(None, cursor=None)
    assert [tool.name for tool in first_page] == [
        LIST_ORGANIZATIONS_TOOL.name,
        CHOOSE_ORGANIZATION_TOOL.name,
        "acme__send_email",
    ]
    assert cursor == "next-cursor"

    second_page, _ = await catalog.list_tools(None, cursor="next-cursor")
    assert [tool.name for tool in second_page] == ["acme__send_email"]


async def test_selection_state_rejects_cursors() -> None:
    catalog = _GatewayCatalog(_resolution("selection_required"), principal=None)
    with pytest.raises(ValueError):
        await catalog.list_tools(None, cursor="stale")


# -- execution overlay --------------------------------------------------------


async def test_list_my_organizations_reports_state_and_active_flag() -> None:
    execution = _GatewayExecution(
        _resolution("active", active=ORG_B), principal=object(), claims=CLAIMS
    )
    result = await execution.call_tool(
        principal=None,
        name=LIST_ORGANIZATIONS_TOOL.name,
        arguments={},
        idempotency_key=None,
        correlation_id=uuid.uuid4(),
    )
    payload = _content_payload(result)
    assert payload["state"] == "active"
    assert payload["active_organization_id"] == str(ORG_B)
    flags = {row["name"]: row["active"] for row in payload["organizations"]}
    assert flags == {"Acme": False, "Globex": True}


async def test_workflow_call_without_selection_is_a_clear_error() -> None:
    execution = _GatewayExecution(
        _resolution("selection_required"), principal=None, claims=CLAIMS
    )
    result = await execution.call_tool(
        principal=None,
        name="acme__send_email",
        arguments={},
        idempotency_key=None,
        correlation_id=uuid.uuid4(),
    )
    assert result["isError"] is True
    assert "organization_not_selected" in result["content"][0]["text"]


async def test_active_state_delegates_workflow_calls_with_the_real_principal() -> None:
    sentinel_principal = object()
    seen: dict = {}

    class _StubDelegate:
        async def call_tool(self, *, principal, name, arguments, idempotency_key, correlation_id):
            seen.update(principal=principal, name=name)
            return {"content": [{"type": "text", "text": "{}"}], "isError": False}

    execution = _GatewayExecution(
        _resolution("active"), principal=sentinel_principal, claims=CLAIMS
    )
    execution._delegate = _StubDelegate()
    await execution.call_tool(
        principal=None,
        name="acme__send_email",
        arguments={"to": "x"},
        idempotency_key=None,
        correlation_id=uuid.uuid4(),
    )
    assert seen["principal"] is sentinel_principal
    assert seen["name"] == "acme__send_email"


class _FakeSession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc_info):
        return False

    async def commit(self):
        return None

    async def rollback(self):
        return None


async def test_choose_organization_rejects_malformed_ids_without_db() -> None:
    execution = _GatewayExecution(
        _resolution("selection_required"), principal=None, claims=CLAIMS
    )
    result = await execution.call_tool(
        principal=None,
        name=CHOOSE_ORGANIZATION_TOOL.name,
        arguments={"organization_id": "not-a-uuid"},
        idempotency_key=None,
        correlation_id=uuid.uuid4(),
    )
    assert result["isError"] is True
    assert "invalid_arguments" in result["content"][0]["text"]


async def test_choose_organization_maps_membership_rejection_to_tool_error() -> None:
    class _RejectingService:
        def __init__(self, db):
            pass

        async def choose_organization(self, claims, organization_id):
            raise McpGatewayIdentityError("not_a_member")

    with (
        patch("app.api.mcp_gateway.AsyncSessionLocal", _FakeSession),
        patch("app.api.mcp_gateway.McpGatewayIdentityService", _RejectingService),
    ):
        execution = _GatewayExecution(
            _resolution("selection_required"), principal=None, claims=CLAIMS
        )
        result = await execution.call_tool(
            principal=None,
            name=CHOOSE_ORGANIZATION_TOOL.name,
            arguments={"organization_id": str(ORG_B)},
            idempotency_key=None,
            correlation_id=uuid.uuid4(),
        )
    assert result["isError"] is True
    assert "not_a_member" in result["content"][0]["text"]


async def test_choose_organization_returns_new_state_and_refresh_note() -> None:
    class _AcceptingService:
        def __init__(self, db):
            pass

        async def choose_organization(self, claims, organization_id):
            assert organization_id == ORG_B
            return _resolution("active", active=ORG_B)

    with (
        patch("app.api.mcp_gateway.AsyncSessionLocal", _FakeSession),
        patch("app.api.mcp_gateway.McpGatewayIdentityService", _AcceptingService),
    ):
        execution = _GatewayExecution(
            _resolution("selection_required"), principal=None, claims=CLAIMS
        )
        result = await execution.call_tool(
            principal=None,
            name=CHOOSE_ORGANIZATION_TOOL.name,
            arguments={"organization_id": str(ORG_B)},
            idempotency_key=None,
            correlation_id=uuid.uuid4(),
        )
    payload = _content_payload(result)
    assert payload["active_organization_id"] == str(ORG_B)
    assert "refresh the tool list" in payload["note"]


# -- execution principal ------------------------------------------------------


def test_gateway_principal_satisfies_the_oauth_invariants() -> None:
    server_id = uuid.uuid4()
    org_id = uuid.uuid4()
    grant_id = uuid.uuid4()
    server = SimpleNamespace(id=server_id, organization_id=org_id, auth_epoch=3)
    grant = SimpleNamespace(id=grant_id)

    principal = build_gateway_principal(server=server, grant=grant, user_id=USER_ID)

    assert principal.server_id == server_id
    assert principal.service_principal_id == server_id
    assert principal.organization_id == org_id
    assert principal.authentication_method == "oauth"
    assert principal.credential_id == grant_id
    assert principal.actor_type == "delegated_user"
    assert principal.actor_user_id == USER_ID
    assert principal.auth_epoch == 3
