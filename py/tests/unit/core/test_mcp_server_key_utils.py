"""Security contracts for server-scoped MCP credentials."""

import hashlib
from unittest.mock import patch

from app.core import api_key_utils


def test_generated_server_key_uses_distinct_prefix_and_hash_domain() -> None:
    random_bytes = bytes(range(32))
    with (
        patch.object(api_key_utils, "_get_pepper", return_value=b"test-pepper"),
        patch.object(api_key_utils.secrets, "token_bytes", return_value=random_bytes),
    ):
        full_key, stored_hash, hint = api_key_utils.generate_mcp_server_key()

    assert full_key.startswith("mx_mcp_")
    assert not full_key.startswith(api_key_utils.API_KEY_PREFIX)
    assert hint and hint in full_key
    expected = hashlib.sha256(
        b"test-pepper" + b"mcp-server-key:v1\x00" + full_key.encode()
    ).hexdigest()
    assert stored_hash == expected


def test_server_key_verification_rejects_general_api_keys() -> None:
    with patch.object(api_key_utils, "_get_pepper", return_value=b"test-pepper"):
        _, stored_hash, _ = api_key_utils.generate_mcp_server_key()
        assert not api_key_utils.verify_mcp_server_key("mx_live_" + "A" * 43, stored_hash)


def test_server_key_format_requires_fixed_prefix_and_base62_secret() -> None:
    assert api_key_utils.is_valid_mcp_server_key_format("mx_mcp_" + "A" * 43)
    assert not api_key_utils.is_valid_mcp_server_key_format("mx_live_" + "A" * 43)
    assert not api_key_utils.is_valid_mcp_server_key_format("mx_mcp_" + "!" * 43)
    assert not api_key_utils.is_valid_mcp_server_key_format("mx_mcp_short")


def test_server_key_hint_does_not_contain_most_of_secret() -> None:
    with patch.object(api_key_utils, "_get_pepper", return_value=b"test-pepper"):
        full_key, _, hint = api_key_utils.generate_mcp_server_key()

    assert len(hint) == 8
    assert len(full_key) > len(hint) + len("mx_mcp_")
