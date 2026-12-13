"""One routing decision for credential checks, model calls and embedding requests."""
from __future__ import annotations

import os
from urllib.parse import urlsplit

import httpx

from app.services.http_egress import GuardedTransport
from app.services.local_model import configuration

DEFAULT_BASES = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com",
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "xai": "https://api.x.ai/v1",
}


class ModelEndpointError(ValueError):
    pass


def custom_base(provider: str, auth: dict) -> str | None:
    """A credential may narrow the operator's choices, never expand them."""
    if provider not in DEFAULT_BASES or not auth.get("base_url"):
        return None
    base = str(auth["base_url"]).strip().rstrip("/")
    if base == DEFAULT_BASES[provider]:
        return None
    allowed = {item.strip().rstrip("/") for item in os.getenv("MODULEX_MODEL_BASE_URLS", "").split(",")}
    if not base or f"{provider}={base}" not in allowed:
        raise ModelEndpointError("Choose a model address approved by this installation.")
    try:
        parsed = urlsplit(base)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or parsed.query or parsed.fragment
                or "\\" in base or any(c.isspace() for c in base) or parsed.port == 0):
            raise ValueError()
    except ValueError:
        raise ModelEndpointError("Custom model addresses must use HTTPS.") from None
    return base


def credential_check(provider: str, auth: dict, url: str) -> tuple[str, httpx.AsyncBaseTransport]:
    """Pin local destinations to the operator's configured endpoints."""
    if provider == "obsidian":
        from modulex_integrations.verified_tls import client_context, obsidian_base
        return obsidian_base() + "/", httpx.AsyncHTTPTransport(verify=client_context(), trust_env=False)
    if provider == "local_model":
        configured = configuration()
        if not configured or url != configured[0] + "/models":
            raise ModelEndpointError("Check the installation's local model configuration.")
        return url, httpx.AsyncHTTPTransport(trust_env=False)
    base = custom_base(provider, auth)
    if base:
        prefix = DEFAULT_BASES[provider] + "/"
        if not url.startswith(prefix):
            raise ModelEndpointError("Unexpected model credential check address.")
        return base + "/" + url[len(prefix):], httpx.AsyncHTTPTransport(trust_env=False)
    return url, GuardedTransport()
