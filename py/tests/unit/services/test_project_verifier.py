"""Verifier tests, centred on the algorithm-confusion defense.

The manual signature check in the verifier exists to stop a forgery that claims
a symmetric algorithm and is signed with the issuer's PUBLIC key. Removing it
would be a full pre-auth authentication bypass, so it
gets a test that actually mounts the attack.
"""

from __future__ import annotations

import base64
import json
import time

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
import jwt

from app.services.projects.verifier import (
    ProjectTokenError,
    VerifierConfig,
    reset_key_cache,
    verify_project_token,
)

pytestmark = pytest.mark.unit

ISSUER = "https://idp.example.com"
JWKS_URI = "https://idp.example.com/.well-known/jwks.json"
AUDIENCE = "my-project"


@pytest.fixture(autouse=True)
def _clear_cache():
    reset_key_cache()
    yield
    reset_key_cache()


def _rsa_keypair():
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()
    public_pem = private.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode()
    return private_pem, public_pem


def _ec_keypair():
    private = ec.generate_private_key(ec.SECP256R1())
    private_pem = private.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()
    public_pem = private.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode()
    return private_pem, public_pem


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _forge_hs256(claims: dict, secret: str, kid: str) -> str:
    """Hand-craft the algorithm-confusion forgery.

    python-jose refuses to sign with an asymmetric key as an HMAC secret, but a
    real attacker is not using python-jose — they just compute the HMAC. Building
    the token by hand is what makes this test an actual attack rather than a
    check that our own library is polite.
    """
    import hashlib
    import hmac

    header = _b64url(json.dumps({"alg": "HS256", "typ": "JWT", "kid": kid}).encode())
    payload = _b64url(json.dumps(claims).encode())
    message = f"{header}.{payload}"
    signature = hmac.new(secret.encode(), message.encode(), hashlib.sha256).digest()
    return f"{message}.{_b64url(signature)}"


def _jwks_from_pem(public_pem: str, kid: str, algorithm: str) -> dict:
    from cryptography.hazmat.primitives.serialization import load_pem_public_key
    public = load_pem_public_key(public_pem.encode() if isinstance(public_pem, str) else public_pem)
    normalized = json.loads(jwt.get_algorithm_by_name(algorithm).to_jwk(public))
    normalized["kid"] = kid
    normalized["alg"] = algorithm
    return {"keys": [normalized]}


@pytest.fixture
def rsa_setup(monkeypatch):
    private_pem, public_pem = _rsa_keypair()
    jwks = _jwks_from_pem(public_pem, "key-1", "RS256")

    async def _fake_fetch(url: str):
        assert url == JWKS_URI
        return jwks

    monkeypatch.setattr("app.services.projects.verifier._fetch", _fake_fetch)
    return private_pem, public_pem


def _config(**overrides) -> VerifierConfig:
    base = {
        "provider": "clerk",
        "issuer": ISSUER,
        "jwks_uri": JWKS_URI,
        "audience": AUDIENCE,
        "aud_policy": "required",
        "algorithms": ("RS256",),
        "leeway_seconds": 60,
    }
    base.update(overrides)
    return VerifierConfig(**base)


def _claims(**overrides) -> dict:
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "sub": "user_abc",
        "aud": AUDIENCE,
        "exp": now + 300,
        "iat": now,
        "email": "person@example.com",
    }
    claims.update(overrides)
    return {k: v for k, v in claims.items() if v is not None}


async def test_valid_rs256_token_is_accepted(rsa_setup):
    private_pem, _ = rsa_setup
    token = jwt.encode(_claims(), private_pem, algorithm="RS256", headers={"kid": "key-1"})
    result = await verify_project_token(token, _config())
    assert result.subject == "user_abc"
    assert result.email == "person@example.com"
    assert result.claims_digest["email"] == "person@example.com"


async def test_hs256_forgery_signed_with_the_public_key_is_rejected(rsa_setup):
    """The algorithm-confusion attack itself.

    An attacker takes the issuer's PUBLIC RSA key (published at the JWKS URL)
    and uses it as an HMAC secret, claiming alg:HS256. A verifier that derived
    the key type from the token header would accept this and hand out a fully
    forged identity.
    """
    _, public_pem = rsa_setup
    forged = _forge_hs256(_claims(sub="attacker"), public_pem, "key-1")
    with pytest.raises(ProjectTokenError) as exc:
        await verify_project_token(forged, _config())
    # Rejected before any key material is touched, because HS256 is not in the
    # project's allowlist.
    assert exc.value.reason == "unsupported_algorithm"


async def test_hs256_forgery_rejected_even_if_project_also_allows_hs256(rsa_setup):
    """Belt and braces: allowing HS256 must not let an RSA-keyed token through.

    Even with HS256 in the allowlist, the forged token needs the project's
    configured shared secret — the issuer's public key is not it.
    """
    _, public_pem = rsa_setup
    forged = _forge_hs256(_claims(sub="attacker"), public_pem, "key-1")
    config = _config(algorithms=("RS256", "HS256"), shared_secret="a-totally-different-test-secret-for-the-fixture")
    with pytest.raises(ProjectTokenError) as exc:
        await verify_project_token(forged, config)
    assert exc.value.reason in {"invalid_token", "invalid_signature"}


async def test_token_signed_by_a_different_key_is_rejected(rsa_setup):
    other_private, _ = _rsa_keypair()
    token = jwt.encode(_claims(), other_private, algorithm="RS256", headers={"kid": "key-1"})
    with pytest.raises(ProjectTokenError) as exc:
        await verify_project_token(token, _config())
    assert exc.value.reason == "invalid_signature"


async def test_unknown_kid_is_rejected(rsa_setup):
    private_pem, _ = rsa_setup
    token = jwt.encode(_claims(), private_pem, algorithm="RS256", headers={"kid": "nope"})
    with pytest.raises(ProjectTokenError) as exc:
        await verify_project_token(token, _config())
    assert exc.value.reason == "unknown_kid"


async def test_missing_kid_is_rejected(rsa_setup):
    private_pem, _ = rsa_setup
    token = jwt.encode(_claims(), private_pem, algorithm="RS256")
    with pytest.raises(ProjectTokenError) as exc:
        await verify_project_token(token, _config())
    assert exc.value.reason == "missing_kid"


async def test_wrong_issuer_is_rejected(rsa_setup):
    private_pem, _ = rsa_setup
    token = jwt.encode(
        _claims(iss="https://evil.example.com"),
        private_pem,
        algorithm="RS256",
        headers={"kid": "key-1"},
    )
    with pytest.raises(ProjectTokenError) as exc:
        await verify_project_token(token, _config())
    assert exc.value.reason == "invalid_issuer"


async def test_expired_token_is_rejected(rsa_setup):
    private_pem, _ = rsa_setup
    token = jwt.encode(
        _claims(exp=int(time.time()) - 3600),
        private_pem,
        algorithm="RS256",
        headers={"kid": "key-1"},
    )
    with pytest.raises(ProjectTokenError) as exc:
        await verify_project_token(token, _config())
    assert exc.value.reason == "token_expired"


async def test_leeway_absorbs_a_small_clock_skew(rsa_setup):
    """External end-user devices have poor clock hygiene; both existing ModuleX
    verifiers run at python-jose's zero-leeway default."""
    private_pem, _ = rsa_setup
    token = jwt.encode(
        _claims(exp=int(time.time()) - 10),
        private_pem,
        algorithm="RS256",
        headers={"kid": "key-1"},
    )
    result = await verify_project_token(token, _config(leeway_seconds=60))
    assert result.subject == "user_abc"


async def test_token_without_exp_is_rejected(rsa_setup):
    """python-jose only validates exp when present; absence must fail too."""
    private_pem, _ = rsa_setup
    claims = _claims()
    claims.pop("exp")
    token = jwt.encode(claims, private_pem, algorithm="RS256", headers={"kid": "key-1"})
    with pytest.raises(ProjectTokenError) as exc:
        await verify_project_token(token, _config())
    assert exc.value.reason == "missing_exp"


async def test_token_without_subject_is_rejected(rsa_setup):
    private_pem, _ = rsa_setup
    claims = _claims()
    claims.pop("sub")
    token = jwt.encode(claims, private_pem, algorithm="RS256", headers={"kid": "key-1"})
    with pytest.raises(ProjectTokenError) as exc:
        await verify_project_token(token, _config())
    assert exc.value.reason == "missing_subject"


async def test_required_audience_rejects_a_token_with_no_aud(rsa_setup):
    """Firebase/Auth0 always populate aud and there it IS the tenant
    discriminator, so a missing one must not be waved through the way Clerk's
    absent aud is."""
    private_pem, _ = rsa_setup
    claims = _claims()
    claims.pop("aud")
    token = jwt.encode(claims, private_pem, algorithm="RS256", headers={"kid": "key-1"})
    with pytest.raises(ProjectTokenError) as exc:
        await verify_project_token(token, _config(aud_policy="required"))
    assert exc.value.reason == "missing_audience"


async def test_required_audience_rejects_a_mismatch(rsa_setup):
    private_pem, _ = rsa_setup
    token = jwt.encode(
        _claims(aud="someone-elses-project"),
        private_pem,
        algorithm="RS256",
        headers={"kid": "key-1"},
    )
    with pytest.raises(ProjectTokenError) as exc:
        await verify_project_token(token, _config(aud_policy="required"))
    assert exc.value.reason == "audience_mismatch"


async def test_enforce_if_present_accepts_a_token_with_no_aud(rsa_setup):
    """Clerk omits aud on access tokens entirely."""
    private_pem, _ = rsa_setup
    claims = _claims()
    claims.pop("aud")
    token = jwt.encode(claims, private_pem, algorithm="RS256", headers={"kid": "key-1"})
    result = await verify_project_token(
        token, _config(aud_policy="enforce_if_present")
    )
    assert result.subject == "user_abc"


async def test_enforce_if_present_still_rejects_a_wrong_aud(rsa_setup):
    private_pem, _ = rsa_setup
    token = jwt.encode(
        _claims(aud="someone-elses-project"),
        private_pem,
        algorithm="RS256",
        headers={"kid": "key-1"},
    )
    with pytest.raises(ProjectTokenError) as exc:
        await verify_project_token(token, _config(aud_policy="enforce_if_present"))
    assert exc.value.reason == "audience_mismatch"


async def test_es256_is_supported(monkeypatch):
    """Supabase issues ES256; the algorithm allowlist is per-project data."""
    private_pem, public_pem = _ec_keypair()
    jwks = _jwks_from_pem(public_pem, "ec-1", "ES256")

    async def _fake_fetch(url: str):
        return jwks

    monkeypatch.setattr("app.services.projects.verifier._fetch", _fake_fetch)
    token = jwt.encode(_claims(), private_pem, algorithm="ES256", headers={"kid": "ec-1"})
    result = await verify_project_token(
        token, _config(provider="supabase", algorithms=("ES256",))
    )
    assert result.subject == "user_abc"


async def test_es256_token_is_rejected_by_an_rs256_only_project(monkeypatch):
    private_pem, public_pem = _ec_keypair()
    jwks = _jwks_from_pem(public_pem, "ec-1", "ES256")

    async def _fake_fetch(url: str):
        return jwks

    monkeypatch.setattr("app.services.projects.verifier._fetch", _fake_fetch)
    token = jwt.encode(_claims(), private_pem, algorithm="ES256", headers={"kid": "ec-1"})
    with pytest.raises(ProjectTokenError) as exc:
        await verify_project_token(token, _config(algorithms=("RS256",)))
    assert exc.value.reason == "unsupported_algorithm"


async def test_jwks_fetch_failure_fails_closed(monkeypatch):
    import httpx

    async def _boom(url: str):
        raise httpx.ConnectError("down")

    monkeypatch.setattr("app.services.projects.verifier._fetch", _boom)
    private_pem, _ = _rsa_keypair()
    token = jwt.encode(_claims(), private_pem, algorithm="RS256", headers={"kid": "key-1"})
    with pytest.raises(ProjectTokenError) as exc:
        await verify_project_token(token, _config())
    assert exc.value.reason == "jwks_unavailable"


async def test_key_cache_is_keyed_per_issuer(monkeypatch):
    """A single-slot cache would thrash to a fetch-per-request across projects."""
    private_a, public_a = _rsa_keypair()
    private_b, public_b = _rsa_keypair()
    jwks_a = _jwks_from_pem(public_a, "a-1", "RS256")
    jwks_b = _jwks_from_pem(public_b, "b-1", "RS256")
    calls: list[str] = []

    async def _fake_fetch(url: str):
        calls.append(url)
        return jwks_a if url.endswith("a.json") else jwks_b

    monkeypatch.setattr("app.services.projects.verifier._fetch", _fake_fetch)

    config_a = _config(jwks_uri="https://idp.example.com/a.json")
    config_b = _config(jwks_uri="https://idp.example.com/b.json")
    token_a = jwt.encode(_claims(), private_a, algorithm="RS256", headers={"kid": "a-1"})
    token_b = jwt.encode(_claims(), private_b, algorithm="RS256", headers={"kid": "b-1"})

    for _ in range(3):
        assert (await verify_project_token(token_a, config_a)).subject == "user_abc"
        assert (await verify_project_token(token_b, config_b)).subject == "user_abc"

    # Both issuers cached independently: one fetch each, not six.
    assert sorted(set(calls)) == [
        "https://idp.example.com/a.json",
        "https://idp.example.com/b.json",
    ]
    assert len(calls) == 2


async def test_error_messages_never_contain_token_material(rsa_setup):
    private_pem, _ = rsa_setup
    token = jwt.encode(
        _claims(iss="https://evil.example.com"),
        private_pem,
        algorithm="RS256",
        headers={"kid": "key-1"},
    )
    with pytest.raises(ProjectTokenError) as exc:
        await verify_project_token(token, _config())
    message = str(exc.value)
    assert token not in message
    assert token.split(".")[1] not in message


async def test_auth0_trailing_slash_issuer_is_accepted(rsa_setup):
    """Auth0's `iss` carries a trailing slash; our stored issuer never does.

    Both the write path (ProjectService._build_verifier) and
    VerifierConfig.from_row rstrip the slash off, so delegating the comparison to
    python-jose's exact-match `issuer=` kwarg rejected every Auth0 token as a
    foreign issuer — an unconfigurable, 100%-fatal break of one of the four
    supported providers.
    """
    private_pem, _ = rsa_setup
    token = jwt.encode(
        _claims(iss=f"{ISSUER}/"),
        private_pem,
        algorithm="RS256",
        headers={"kid": "key-1"},
    )
    subject = await verify_project_token(token, _config(provider="auth0"))
    assert subject.subject == "user_abc"


async def test_a_missing_issuer_claim_is_rejected(rsa_setup):
    """Absent must fail exactly like wrong — the check is ours now, not jose's."""
    private_pem, _ = rsa_setup
    claims = _claims()
    claims.pop("iss")
    token = jwt.encode(claims, private_pem, algorithm="RS256", headers={"kid": "key-1"})
    with pytest.raises(ProjectTokenError) as exc:
        await verify_project_token(token, _config())
    assert exc.value.reason == "invalid_issuer"


async def test_issuer_match_is_exact_beyond_the_trailing_slash(rsa_setup):
    """Normalizing a trailing slash must not have loosened this into a prefix test."""
    private_pem, _ = rsa_setup
    for forged in (f"{ISSUER}/tenant-two", f"{ISSUER}.evil.example.com", ISSUER.upper()):
        token = jwt.encode(
            _claims(iss=forged), private_pem, algorithm="RS256", headers={"kid": "key-1"}
        )
        with pytest.raises(ProjectTokenError) as exc:
            await verify_project_token(token, _config())
        assert exc.value.reason == "invalid_issuer", forged
