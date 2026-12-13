"""Manage an offline project's signer outside the checkout. Never upload its private key."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import time
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
import jwt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "py/app/services/projects"))
from local_key import public_uri  # noqa: E402


def new_file(path: Path, payload: bytes):
    with path.open("xb") as file:
        os.fchmod(file.fileno(), 0o600)
        file.write(payload)


def private_key(path: Path):
    if path.is_symlink() or path.stat().st_mode & 0o077:
        raise ValueError("Keep this key private")
    signer = serialization.load_pem_private_key(path.read_bytes(), password=None)
    if not isinstance(signer, ec.EllipticCurvePrivateKey) or not isinstance(signer.curve, ec.SECP256R1):
        raise ValueError("Expected a P-256 signing key")
    return signer


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("init", "public", "issue"))
    parser.add_argument("key", type=Path, help="Private key outside the source checkout")
    parser.add_argument("--audience", help="Unique project audience")
    parser.add_argument("--subject", help="Opaque external user ID")
    parser.add_argument("--issuer", default="https://localhost", help="Issuer identifier")
    parser.add_argument("--output", type=Path, help="New file to hold a five-minute bearer token")
    args = parser.parse_args()
    if any(path and path.resolve().is_relative_to(ROOT) for path in (args.key, args.output)):
        parser.error("Store keys and bearer tokens outside the source checkout")
    if args.command == "init":
        signer = ec.generate_private_key(ec.SECP256R1())
        new_file(args.key, signer.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        ))
    else:
        signer = private_key(args.key)
    if args.command != "issue":
        print(public_uri(signer))
        return
    issuer = urlsplit(args.issuer)
    if (not args.output or not args.audience or not args.subject or issuer.scheme != "https"
            or not issuer.hostname or issuer.username or issuer.password or issuer.query or issuer.fragment):
        parser.error("Supply --audience, --subject, --output and a valid HTTPS issuer identifier")
    now = int(time.time())
    token = jwt.encode({"sub": args.subject, "iat": now, "exp": now + 300,
                        "iss": args.issuer.rstrip("/"), "aud": args.audience},
                       signer, algorithm="ES256")
    new_file(args.output, token.encode("ascii"))
    print("Saved a five-minute project token.")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("Could not read the key or create a new private output file. "
                         "Check permissions and choose an unused output path.") from None
