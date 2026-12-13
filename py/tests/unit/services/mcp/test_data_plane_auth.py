from __future__ import annotations

import uuid
from dataclasses import FrozenInstanceError, fields
from datetime import UTC, datetime, timedelta

import pytest
from starlette.datastructures import Headers, QueryParams

from app.services.mcp.auth import (
    McpAuthenticatedPrincipal,
    McpAuthenticationError,
    extract_mcp_credential,
    normalize_mcp_client_ip,
    should_record_key_usage,
)
from app.services.mcp.context import McpExecutionContext


def test_server_key_can_use_exactly_one_supported_header() -> None:
    key = "mx_mcp_" + "A" * 43
    assert extract_mcp_credential(Headers({"x-api-key": key}), QueryParams()) == (
        "server_key",
        key,
    )
    assert extract_mcp_credential(
        Headers({"authorization": f"Bearer {key}"}), QueryParams()
    ) == ("server_key", key)
    assert extract_mcp_credential(
        Headers({"authorization": "Bearer eyJhbGciOiJSUzI1NiJ9.payload.signature"}),
        QueryParams(),
    )[0] == "oauth"


def test_duplicate_credential_header_lines_are_rejected() -> None:
    key = "mx_mcp_" + "A" * 43
    headers = Headers(
        raw=[
            (b"x-api-key", key.encode()),
            (b"x-api-key", key.encode()),
        ]
    )
    with pytest.raises(McpAuthenticationError, match="Multiple"):
        extract_mcp_credential(headers, QueryParams())


@pytest.mark.parametrize(
    ("headers", "query", "message"),
    [
        ({}, "api_key=mx_mcp_secret", "query"),
        ({"x-organization-id": str(uuid.uuid4())}, "", "organization"),
        ({"x-api-key": "mx_live_abc"}, "", "credential"),
        (
            {
                "x-api-key": "mx_mcp_" + "A" * 43,
                "authorization": "Bearer mx_mcp_" + "A" * 43,
            },
            "",
            "Multiple",
        ),
    ],
)
def test_credential_extraction_rejects_tenant_and_credential_confusion(
    headers: dict[str, str], query: str, message: str
) -> None:
    with pytest.raises(McpAuthenticationError, match=message):
        extract_mcp_credential(Headers(headers), QueryParams(query))


def test_authenticated_principal_and_execution_context_are_immutable_and_secret_free() -> None:
    server_id = uuid.uuid4()
    organization_id = uuid.uuid4()
    key_id = uuid.uuid4()
    principal = McpAuthenticatedPrincipal(
        server_id=server_id,
        organization_id=organization_id,
        service_principal_id=server_id,
        authentication_method="server_key",
        credential_id=key_id,
        actor_type="service_principal",
        actor_user_id=None,
        auth_epoch=1,
        rate_limit_per_minute=60,
    )
    context = McpExecutionContext.from_principal(
        principal,
        tool_id=uuid.uuid4(),
        tool_name="files_list",
        invocation_id=uuid.uuid4(),
        correlation_id=uuid.uuid4(),
        deadline_seconds=30,
    )
    assert context.organization_id == organization_id
    assert context.resource_organization_id == organization_id
    assert context.service_principal_id == server_id
    field_names = {field.name for field in fields(context)}
    assert "key" not in field_names
    assert "credential" not in field_names
    with pytest.raises(FrozenInstanceError):
        context.organization_id = uuid.uuid4()  # type: ignore[misc]


def test_service_principal_must_equal_server() -> None:
    with pytest.raises(ValueError, match="service principal"):
        McpAuthenticatedPrincipal(
            server_id=uuid.uuid4(),
            organization_id=uuid.uuid4(),
            service_principal_id=uuid.uuid4(),
            authentication_method="server_key",
            credential_id=uuid.uuid4(),
            actor_type="service_principal",
            actor_user_id=None,
            auth_epoch=1,
            rate_limit_per_minute=60,
        )


def test_execution_context_rejects_tenant_and_actor_confusion() -> None:
    server_id = uuid.uuid4()
    with pytest.raises(ValueError, match="payer"):
        McpExecutionContext(
            server_id=server_id,
            organization_id=uuid.uuid4(),
            service_principal_id=server_id,
            authentication_method="server_key",
            credential_id=uuid.uuid4(),
            actor_type="service_principal",
            actor_user_id=None,
            tool_id=uuid.uuid4(),
            tool_name="files_list",
            invocation_id=uuid.uuid4(),
            correlation_id=uuid.uuid4(),
            resource_organization_id=uuid.uuid4(),
            trigger_source="mcp",
            deadline_at=datetime.now(UTC),
        )


def test_client_ip_is_bounded_to_a_canonical_address_or_unknown() -> None:
    assert normalize_mcp_client_ip("2001:0db8::1") == "2001:db8::1"
    assert normalize_mcp_client_ip("203.0.113.7") == "203.0.113.7"
    assert normalize_mcp_client_ip("attacker:value\r\nignored") == "unknown"
    assert normalize_mcp_client_ip(None) == "unknown"


def test_key_usage_tracking_is_throttled_to_avoid_a_hot_auth_row() -> None:
    now = datetime.now(UTC)
    assert should_record_key_usage(None, now)
    assert not should_record_key_usage(now - timedelta(minutes=4), now)
    assert should_record_key_usage(now - timedelta(minutes=5), now)
    assert should_record_key_usage(
        (now - timedelta(minutes=5)).replace(tzinfo=None),
        now,
    )
