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
