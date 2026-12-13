import ipaddress
import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
import httpx

from app.services.model_endpoints import DEFAULT_BASES, ModelEndpointError, credential_check, custom_base
from app.services.http_egress import GuardedTransport


@pytest.mark.parametrize("provider", DEFAULT_BASES)
def test_provider_endpoint_is_bound_to_the_credential(provider, monkeypatch):
    base = DEFAULT_BASES[provider]
    url = base + "/models"
    custom = "https://models.example.com/proxy"
    monkeypatch.delenv("MODULEX_MODEL_BASE_URLS", raising=False)
    assert custom_base(provider, {"base_url": base}) is None
    assert credential_check(provider, {}, url)[0] == url
    assert isinstance(credential_check(provider, {}, url)[1], GuardedTransport)
    with pytest.raises(ModelEndpointError):
        credential_check(provider, {"base_url": custom}, url)
    monkeypatch.setenv("MODULEX_MODEL_BASE_URLS", f"{provider}={custom}")
    assert credential_check(provider, {"base_url": custom}, url)[0] == custom + "/models"
    with pytest.raises(ModelEndpointError):
        credential_check(provider, {"base_url": custom}, "https://other.example.com/models")
    with pytest.raises(ModelEndpointError):
        custom_base(provider, {"base_url": custom + "/other"})


def test_fixed_local_model_is_independent_of_workflow_egress(monkeypatch):
    base = "http://127.0.0.1:11434/v1"
    monkeypatch.setenv("LOCAL_MODEL_BASE_URL", base)
    monkeypatch.setenv("LOCAL_MODEL_ID", "example")
    url = base + "/models"
    assert isinstance(credential_check("local_model", {}, url)[1], httpx.AsyncHTTPTransport)
    with pytest.raises(ModelEndpointError):
        credential_check("local_model", {}, base + "/other")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,body,valid,notice",
    [
        (200, {"data": {"label": "private-label"}}, True, "valid"),
        (200, {"other": "private-label"}, False, "format"),
        (401, {"error": "private-label"}, False, "401"),
        (403, {"error": "private-label"}, False, "403"),
        (429, {"error": "private-label"}, False, "429"),
        (503, {"error": "private-label"}, False, "503"),
    ],
)
async def test_openrouter_key_check_through_pinned_transport(monkeypatch, status, body, valid, notice):
    from app.services import http_egress, integration_loader
    from app.services.credential_service import CredentialService

    manifest = Path(__file__).resolve().parents[3] / "app/integrations/llm_providers/openrouter_integration.json"
    monkeypatch.setattr(integration_loader.get_integration_loader(), "get_integration",
                        AsyncMock(return_value=json.loads(manifest.read_text())))
    monkeypatch.setattr(http_egress, "_resolve", AsyncMock(return_value=[ipaddress.ip_address("8.8.8.8")]))
    requests = []

    async def receive(self, request):
        payload = b"".join([part async for part in request.stream])
        requests.append((request.method, request.url.raw_path, request.headers["host"],
                         request.headers["authorization"], request.extensions["sni_hostname"], payload))
        return httpx.Response(status, json=body)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", receive)
    result = await CredentialService(None).test_temporary_credential(
        "workspace", "openrouter", "api_key", {"api_key": "test-placeholder"}
    )
    assert requests == [("GET", b"/api/v1/key", "openrouter.ai", "Bearer test-placeholder", "openrouter.ai", b"")]
    assert result["is_valid"] is valid and result["status_code"] == status
    assert notice in result["message"]
    assert "private-label" not in str(result) and "test-placeholder" not in str(result)
