"""Offline project verification uses a single public P-256 JWK in a data URI."""
import base64
import json
import re

import jwt

PREFIX = "data:application/jwk+json;base64,"


def public_key(uri: str):
    """Accept only public coordinates. Never import token-supplied key material."""
    if not uri.startswith(PREFIX) or len(uri) > 512:
        raise ValueError("Expected a P-256 public key URI")
    try:
        raw = base64.b64decode(uri[len(PREFIX):], validate=True)
        jwk = json.loads(raw)
        if (not isinstance(jwk, dict) or set(jwk) != {"kty", "crv", "x", "y"}
                or jwk["kty"] != "EC" or jwk["crv"] != "P-256"
                or not all(isinstance(jwk[k], str) and re.fullmatch(r"[a-zA-Z0-9_-]{43}", jwk[k])
                           for k in ("x", "y"))):
            raise ValueError
        # Reject duplicate or hidden fields, including any private key material.
        expected = json.dumps(jwk, separators=(",", ":"), sort_keys=True).encode()
        if raw != expected:
            raise ValueError
        return jwt.PyJWK.from_dict(jwk, algorithm="ES256").key
    except (ValueError, TypeError, jwt.PyJWTError) as exc:
        raise ValueError("Invalid public key URI") from exc


def public_uri(key) -> str:
    """Serialize the public half of an operator-owned signing key."""
    jwk = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(key.public_key()))
    raw = json.dumps(jwk, separators=(",", ":"), sort_keys=True).encode()
    uri = PREFIX + base64.b64encode(raw).decode("ascii")
    public_key(uri)
    return uri
