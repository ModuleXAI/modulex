from __future__ import annotations

import uuid
from unittest.mock import patch

from app.core.config import settings
from app.services.mcp.oauth import (
    MCP_OAUTH_SCOPE,
    build_protected_resource_metadata,
    oauth_adapter_configured,
    oauth_challenge,
)


def test_resource_metadata_and_challenge_are_bound_to_exact_server_url() -> None:
    server_id = uuid.uuid4()
    with (
        patch.object(settings, "BASE_URL", "https://api.example.test/"),
        patch.object(settings, "MCP_OAUTH_ISSUER", "https://identity.example.test/"),
    ):
        metadata = build_protected_resource_metadata(server_id)
        challenge = oauth_challenge(server_id)

    assert metadata == {
        "resource": f"https://api.example.test/mcp/serve/{server_id}",
        "authorization_servers": ["https://identity.example.test"],
        "scopes_supported": [MCP_OAUTH_SCOPE],
        "bearer_methods_supported": ["header"],
    }
    assert (
        f'resource_metadata="https://api.example.test/.well-known/'
        f'oauth-protected-resource/mcp/serve/{server_id}"' in challenge
    )
    assert f'scope="{MCP_OAUTH_SCOPE}"' in challenge


def test_oauth_enablement_fails_closed_until_token_adapter_is_available() -> None:
    with (
        patch.object(settings, "MCP_OAUTH_ENABLED", True),
        patch.object(settings, "MCP_OAUTH_ISSUER", "https://identity.example.test"),
    ):
        assert oauth_adapter_configured() is False
