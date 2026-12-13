"""Optional operator-pinned OpenAI-compatible model. Workflows cannot choose the host."""
from __future__ import annotations

import ipaddress
import os
import re
from urllib.parse import urlsplit


def configuration() -> tuple[str, str] | None:
    base = os.environ.get("LOCAL_MODEL_BASE_URL", "").rstrip("/")
    model = os.environ.get("LOCAL_MODEL_ID", "")
    if not base and not model:
        return None
    parsed = urlsplit(base)
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.query or parsed.fragment or "\\" in base
            or any(char.isspace() for char in base) or not re.fullmatch(r"[\w.:/-]{1,160}", model)):
        raise ValueError("Check LOCAL_MODEL_BASE_URL and LOCAL_MODEL_ID")
    if parsed.scheme == "http" and parsed.hostname not in {"localhost", "host.docker.internal"}:
        try:
            ip = ipaddress.ip_address(parsed.hostname)
        except ValueError:
            raise ValueError("Use HTTPS for remote model endpoints") from None
        if not (ip.is_loopback or (ip.is_private and not ip.is_link_local and not ip.is_unspecified)):
            raise ValueError("Use HTTPS for remote model endpoints")
    return base, model


def catalog_entry():
    config = configuration()
    if config is None:
        return None
    base, model = config
    return {
        "name": "local_model", "display_name": "Local model", "integration_type": "llm_provider",
        "description": "Use the OpenAI-compatible model configured by this installation's owner.",
        "version": "1.0.0", "author": "ModuleX contributors",
        "categories": ["AI & LLM Providers", "chat"],
        "models": [{
            "id": model, "display_name": model, "provider": "Local model", "provider_id": "openai",
            "body_extra": {"model": model}, "headers_extra": {}, "status": "healthy",
            "description": "Local chat model. Agent features require tool calls.",
        }],
        "auth_schemas": [{
            "auth_type": "api_key", "display_name": "Local model key",
            "description": "Only enter a key issued for this installation's local model endpoint.",
            "setup_instructions": [
                "Use the token for the configured local endpoint. For Ollama without authentication, enter ollama.",
            ],
            "setup_environment_variables": [{
                "name": "api_key", "display_name": "Local model key", "sensitive": True,
                "description": "For an unauthenticated Ollama server, enter ollama.",
                "required": True,
            }],
            "test_endpoint": {
                "url": base + "/models", "method": "GET", "cost_level": "none",
                "headers": {"Authorization": "Bearer {api_key}"},
                "success_indicators": {"status_codes": [200], "response_fields": ["data"]},
            },
        }],
        "metadata": {"status": "active"},
    }
