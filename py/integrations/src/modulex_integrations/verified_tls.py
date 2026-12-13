"""Certificate policy shared by the local connectors and their connection checks."""
import os
import ssl
from urllib.parse import urlsplit


def client_context() -> ssl.SSLContext:
    context = ssl.create_default_context()
    if extra_ca := os.getenv("MODULEX_CONNECTOR_CA_FILE"):
        context.load_verify_locations(cafile=extra_ca)
    return context


def database_tls(auth: dict) -> ssl.SSLContext | bool:
    """Default to verified TLS. Plaintext requires an explicit loopback connection."""
    mode = str(auth.get("ssl_mode") or "verify").strip().lower()
    if mode == "disabled" and auth.get("host") in ("127.0.0.1", "::1"):
        return False
    if mode != "verify":
        raise ValueError("Use a verified TLS connection for this database")
    return client_context()


def obsidian_base(target: str | None = None) -> str:
    """Send the API key only to the installation's configured Obsidian plugin."""
    trusted = os.getenv("MODULEX_OBSIDIAN_URL", "https://127.0.0.1:27124").rstrip("/")
    parsed = urlsplit(trusted)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or "\\" in trusted or parsed.password is not None or parsed.fragment or parsed.query
            or any(c.isspace() for c in trusted) or (target is not None and target.rstrip("/") != trusted)):
        raise ValueError("Use the configured HTTPS endpoint for Obsidian")
    return trusted
