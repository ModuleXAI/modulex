"""OAuth errors must not contain provider-controlled messages or payloads."""
import httpx
import pytest

from app.services.oauth2_service import OAuth2Service, OAuth2ServiceError


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [200, 400, 503])
@pytest.mark.parametrize("operation", ["exchange", "refresh"])
async def test_provider_errors_do_not_retain_returned_secrets(monkeypatch, caplog, status, operation):
    secret = "test-only-private-value"

    async def post(*args, **kwargs):
        return httpx.Response(status, json={"error": secret, "ok": False, "nested": {"note": secret}})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    client = OAuth2Service()
    params = dict(client_id="fixture", client_secret=secret, token_url="https://example.org/token")
    with pytest.raises(OAuth2ServiceError) as caught:
        if operation == "exchange":
            await client.exchange_code_for_token(code="test", redirect_uri="https://example.org", **params)
        else:
            await client.refresh_access_token(refresh_token="test", **params)
    assert secret not in str(caught.value)
    assert secret not in caplog.text


@pytest.mark.asyncio
async def test_mcp_url_is_private_in_metadata_errors_and_logs(monkeypatch, caplog):
    from langchain_mcp_adapters import client
    from app.services.mcp_discovery_service import MCPDiscoveryError, MCPDiscoveryService

    fixture = "private-fixture-only"
    url = f"https://mcp.example.org/{fixture}?q={fixture}"

    async def discover(self):
        return []

    monkeypatch.setattr(client.MultiServerMCPClient, "get_tools", discover)
    service = MCPDiscoveryService()
    data = await service.discover_tools(url, {"Authorization": fixture})
    assert data["server_info"]["url"] == "https://mcp.example.org"
    assert fixture not in str(data)

    async def failure(self):
        raise ConnectionError(url)

    monkeypatch.setattr(client.MultiServerMCPClient, "get_tools", failure)
    with pytest.raises(MCPDiscoveryError) as caught:
        await service.discover_tools(url)
    assert fixture not in str(caught.value) and fixture not in caplog.text
