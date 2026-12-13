"""Contract tests for the audience-strict MCP OAuth token validator.

Real RS256 keypair, real signatures — every rejection path is proven against a
token that differs from a valid one by exactly the claim under test.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
import jwt
from cryptography.hazmat.primitives.serialization import load_pem_public_key

from app.core.config import settings
from app.services.mcp import oauth_token as oauth_token_module
from app.services.mcp.oauth_token import (
    McpOAuthClaims,
    McpOAuthTokenError,
    validate_mcp_oauth_token,
)

ISSUER = "https://identity.example.test"
AUDIENCE = "https://connect.example.test/mcp"
KID = "test-key-1"
OTHER_KID = "unknown-key"


def _generate_keypair() -> tuple[str, str]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("utf-8")
    public_pem = (
        private_key.public_key()
        .public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("utf-8")
    )
    return private_pem, public_pem


PRIVATE_PEM, PUBLIC_PEM = _generate_keypair()
JWKS = {"keys": [{**json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(load_pem_public_key(PUBLIC_PEM.encode() if isinstance(PUBLIC_PEM, str) else PUBLIC_PEM))), "kid": KID}]}


def _claims(**overrides) -> dict:
    base = {
        "iss": ISSUER,
        "sub": "user_2abc",
        "aud": AUDIENCE,
        "exp": int(time.time()) + 300,
        "iat": int(time.time()) - 5,
        "scope": "openid profile email",
        "azp": "client_123",
    }
    base.update(overrides)
    return {key: value for key, value in base.items() if value is not None}


def _mint(claims: dict, *, kid: str = KID) -> str:
    return jwt.encode(claims, PRIVATE_PEM, algorithm="RS256", headers={"kid": kid})


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


async def _validate(token: str, **kwargs) -> McpOAuthClaims:
    with (
        patch.object(settings, "MCP_OAUTH_ISSUER", ISSUER),
        patch.object(oauth_token_module, "_jwks_cache", oauth_token_module._JwksCache()),
        patch.object(oauth_token_module, "_fetch_jwks", _fake_fetch_jwks),
    ):
        kwargs.setdefault("expected_audience", AUDIENCE)
        return await validate_mcp_oauth_token(token, **kwargs)


async def _fake_fetch_jwks(jwks_url: str) -> dict:
    assert jwks_url == f"{ISSUER}/.well-known/jwks.json"
    return JWKS


async def test_happy_path_yields_subject_scopes_and_client() -> None:
    result = await _validate(_mint(_claims()))
    assert result.subject == "user_2abc"
    assert result.client_id == "client_123"
    assert result.scopes == frozenset({"openid", "profile", "email"})
    assert result.audiences == (AUDIENCE,)


async def test_audience_list_containing_expected_is_accepted() -> None:
    result = await _validate(_mint(_claims(aud=[AUDIENCE, "https://other.example.test"])))
    assert AUDIENCE in result.audiences


async def test_trailing_slash_difference_still_matches() -> None:
    result = await _validate(
        _mint(_claims(aud=AUDIENCE + "/")), expected_audience=AUDIENCE
    )
    assert result.subject == "user_2abc"


async def test_token_without_aud_is_accepted() -> None:
    # Clerk does not populate `aud` on its OAuth access tokens even when the
    # client sends an RFC 8707 resource param — verified against a real token.
    # Such tokens must validate; authorization rests on issuer + scope + the
    # gateway's per-request org-membership check.
    result = await _validate(_mint(_claims(aud=None)))
    assert result.subject == "user_2abc"
    assert result.audiences == ()


async def test_token_with_wrong_aud_is_still_rejected() -> None:
    # Enforce-if-present: a token that DOES carry an aud must match.
    with pytest.raises(McpOAuthTokenError) as exc_info:
        await _validate(_mint(_claims(aud="https://other.example.test/mcp")))
    assert exc_info.value.reason == "audience_mismatch"


async def test_scp_list_form_is_accepted() -> None:
    result = await _validate(
        _mint(_claims(scope=None, scp=["openid", "email"])),
        required_scopes=frozenset({"openid"}),
    )
    assert result.scopes == frozenset({"openid", "email"})


@pytest.mark.parametrize(
    ("mutation", "reason"),
    [
        ({"iss": "https://evil.example.test"}, "invalid_issuer"),
        ({"aud": "https://other.example.test/mcp"}, "audience_mismatch"),
        ({"exp": int(time.time()) - 60}, "token_expired"),
        ({"exp": None}, "missing_exp"),
        ({"sub": None}, "missing_subject"),
        ({"sub": "  "}, "missing_subject"),
    ],
)
async def test_each_bad_claim_is_rejected(mutation: dict, reason: str) -> None:
    with pytest.raises(McpOAuthTokenError) as exc_info:
        await _validate(_mint(_claims(**mutation)))
    assert exc_info.value.reason == reason


async def test_missing_required_scope_is_rejected() -> None:
    with pytest.raises(McpOAuthTokenError) as exc_info:
        await _validate(
            _mint(_claims(scope="profile email")),
            required_scopes=frozenset({"openid"}),
        )
    assert exc_info.value.reason == "insufficient_scope"


async def test_unknown_kid_is_rejected() -> None:
    with pytest.raises(McpOAuthTokenError) as exc_info:
        await _validate(_mint(_claims(), kid=OTHER_KID))
    assert exc_info.value.reason == "unknown_kid"


async def test_signature_from_wrong_key_is_rejected() -> None:
    other_private_pem, _ = _generate_keypair()
    forged = jwt.encode(
        _claims(), other_private_pem, algorithm="RS256", headers={"kid": KID}
    )
    with pytest.raises(McpOAuthTokenError) as exc_info:
        await _validate(forged)
    assert exc_info.value.reason == "invalid_signature"


async def test_algorithm_confusion_hs256_with_public_key_is_rejected() -> None:
    # The classic forgery: alg=HS256, HMAC-signed with the PUBLIC RSA key
    # (which the JWKS endpoint publishes to the world). Built by hand because
    # modern jose refuses to create it. Must die at the alg allowlist, and
    # would also fail the manual RSA verification (defense in depth).
    header = _b64url(json.dumps({"alg": "HS256", "typ": "JWT", "kid": KID}).encode())
    payload = _b64url(json.dumps(_claims()).encode())
    message = f"{header}.{payload}".encode("ascii")
    signature = _b64url(hmac.new(PUBLIC_PEM.encode(), message, hashlib.sha256).digest())
    forged = f"{header}.{payload}.{signature}"

    with pytest.raises(McpOAuthTokenError) as exc_info:
        await _validate(forged)
    assert exc_info.value.reason == "unsupported_algorithm"


async def test_missing_kid_is_rejected() -> None:
    token = jwt.encode(_claims(), PRIVATE_PEM, algorithm="RS256")
    with pytest.raises(McpOAuthTokenError) as exc_info:
        await _validate(token)
    assert exc_info.value.reason == "missing_kid"


async def test_garbage_token_is_rejected() -> None:
    with pytest.raises(McpOAuthTokenError) as exc_info:
        await _validate("not-a-jwt")
    assert exc_info.value.reason == "malformed_token"


async def test_unconfigured_issuer_fails_closed() -> None:
    token = _mint(_claims())
    for bad_issuer in ("", "http://identity.example.test"):
        with patch.object(settings, "MCP_OAUTH_ISSUER", bad_issuer):
            with pytest.raises(McpOAuthTokenError) as exc_info:
                await validate_mcp_oauth_token(token, expected_audience=AUDIENCE)
            assert exc_info.value.reason == "issuer_not_configured"


async def test_empty_expected_audience_fails_closed() -> None:
    with pytest.raises(McpOAuthTokenError) as exc_info:
        await _validate(_mint(_claims()), expected_audience="  ")
    assert exc_info.value.reason == "expected_audience_not_configured"


async def test_error_messages_never_contain_token_material() -> None:
    token = _mint(_claims(sub=None))
    with pytest.raises(McpOAuthTokenError) as exc_info:
        await _validate(token)
    assert token not in str(exc_info.value)
    assert "user_2abc" not in str(exc_info.value)
