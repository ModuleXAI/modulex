"""Outbound HTTP must not be able to reach our own infrastructure.

`http_request` takes a URL, templates it from workflow state, sets arbitrary headers and follows
redirects, with no destination check. That is a server-side request forgery primitive available to
anyone who can author or influence a workflow — including an LLM writing one, and anything that
can inject into a state value the URL is built from.

The destination that matters most is `169.254.169.254`. The cloud metadata service there returns an
access token for this container's Managed Identity — which holds Key Vault and Storage access — to
any caller that sets `Metadata: true`, a header this node lets the author set. The same private
network carries Postgres, Redis and our own control plane.

The test that earns its place is the redirect one. A guard that validates the URL the author typed
is bypassed by pointing at a public host that answers `302 Location: http://169.254.169.254/...`,
and that bypass is the reason the check hooks every hop rather than the first.
"""
from __future__ import annotations

import ipaddress

import httpx
import pytest

from app.services.http_egress import (
    EgressBlocked,
    assert_allowed,
    classify,
    egress_hooks,
)

# The addresses an attacker actually wants, and what each one gets them.
_FORBIDDEN = [
    ("169.254.169.254", "cloud metadata — a Managed Identity token for Key Vault and Storage"),
    ("127.0.0.1", "this server, including anything bound to localhost"),
    ("10.0.0.5", "the private network: Postgres, Redis, the control plane"),
    ("172.17.0.2", "container networking"),
    ("192.168.1.1", "a private network"),
    ("100.100.100.200", "Alibaba Cloud metadata, which Python does not flag as private"),
    ("0.0.0.0", "the unspecified address"),
    ("::1", "loopback over IPv6"),
    ("fd00::1", "a private IPv6 network"),
    ("fe80::1", "link-local over IPv6"),
]


@pytest.mark.parametrize("address,what_it_reaches", _FORBIDDEN)
def test_every_internal_destination_is_classified_as_blocked(address, what_it_reaches):
    assert classify(ipaddress.ip_address(address)) is not None, what_it_reaches


@pytest.mark.parametrize("address", ["8.8.8.8", "1.1.1.1", "93.184.216.34", "2606:4700::1111"])
def test_a_public_destination_is_not_blocked(address):
    """The guard must not break the ordinary case, which is every existing workflow."""
    assert classify(ipaddress.ip_address(address)) is None


# --------------------------------------------------------------------------- url level

@pytest.mark.asyncio
@pytest.mark.parametrize("url", [
    "http://169.254.169.254/metadata/identity/oauth2/token?resource=https://vault.azure.net",
    "http://127.0.0.1:5432/",
    "https://10.0.0.5/internal",
    "http://[::1]:6379/",
])
async def test_a_request_at_an_internal_address_is_refused(url):
    with pytest.raises(EgressBlocked):
        await assert_allowed(url)


@pytest.mark.asyncio
async def test_a_public_url_passes(monkeypatch):
    await assert_allowed("https://8.8.8.8/anything")


@pytest.mark.asyncio
@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://x/y", "gopher://x"])
async def test_only_http_and_https_are_allowed(url):
    with pytest.raises(EgressBlocked, match="http and https"):
        await assert_allowed(url)


@pytest.mark.asyncio
async def test_a_refusal_names_the_class_of_destination_not_what_the_name_resolved_to(monkeypatch):
    """A probe must not learn our internal topology from an error string. Pointing a hostname at
    an internal address and reading the error back is otherwise a free subnet scan.

    Checked with a HOSTNAME, because for an IP-literal URL the address is what the author typed
    and echoing it reveals nothing they did not already know."""
    from app.services import http_egress

    async def _fake(host):
        return [ipaddress.ip_address("10.11.12.13")]

    monkeypatch.setattr(http_egress, "_resolve", _fake)
    with pytest.raises(EgressBlocked) as excinfo:
        await assert_allowed("https://probe.example.com/x")

    message = str(excinfo.value)
    assert "10.11.12.13" not in message, message
    # It still says enough for the author to understand what to change.
    assert "private network" in message


@pytest.mark.asyncio
async def test_a_hostname_resolving_to_a_private_address_is_refused(monkeypatch):
    """The common shape of this attack is a name the attacker controls, not a literal address."""
    from app.services import http_egress

    async def _fake(host):
        return [ipaddress.ip_address("169.254.169.254")]

    monkeypatch.setattr(http_egress, "_resolve", _fake)
    with pytest.raises(EgressBlocked):
        await assert_allowed("https://totally-legitimate.example.com/")


@pytest.mark.asyncio
async def test_a_name_answering_with_both_public_and_private_addresses_is_refused(monkeypatch):
    """All answers are checked, not the first: otherwise the stack picks and the guard guessed."""
    from app.services import http_egress

    async def _fake(host):
        return [ipaddress.ip_address("8.8.8.8"), ipaddress.ip_address("10.0.0.9")]

    monkeypatch.setattr(http_egress, "_resolve", _fake)
    with pytest.raises(EgressBlocked):
        await assert_allowed("https://split-horizon.example.com/")


# --------------------------------------------------------------------------- the redirect bypass

@pytest.mark.asyncio
async def test_a_redirect_into_the_metadata_service_is_refused():
    """THE test. A guard that checks only the URL the author typed is defeated by a public host
    answering `302 Location: http://169.254.169.254/...`, and the redirect is followed by default.

    httpx fires the request hook once per hop inside its redirect loop, so the second destination
    is checked even though nobody wrote it down.
    """
    hops = []

    def handler(request: httpx.Request) -> httpx.Response:
        hops.append(str(request.url))
        if request.url.host == "8.8.8.8":
            return httpx.Response(
                302,
                headers={"Location": "http://169.254.169.254/metadata/identity/oauth2/token"},
            )
        return httpx.Response(200, json={"token": "should never be reached"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(
        transport=transport, follow_redirects=True, event_hooks=egress_hooks()
    ) as client:
        with pytest.raises(EgressBlocked):
            await client.get("http://8.8.8.8/start")

    # The first hop happened; the second was refused before it left the process.
    assert hops == ["http://8.8.8.8/start"]


@pytest.mark.asyncio
async def test_an_ordinary_redirect_between_public_hosts_still_works():
    """The guard must not turn every redirect into a failure."""
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "8.8.8.8":
            return httpx.Response(302, headers={"Location": "https://1.1.1.1/final"})
        return httpx.Response(200, json={"ok": True})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), follow_redirects=True, event_hooks=egress_hooks()
    ) as client:
        response = await client.get("https://8.8.8.8/start")

    assert response.status_code == 200
    assert response.json() == {"ok": True}


# --------------------------------------------------------------------------- allowlist

@pytest.mark.asyncio
async def test_a_self_hosted_deployment_can_allow_its_own_network(monkeypatch):
    """Empty by default. On a multi-tenant deployment the private network is OURS, and no tenant
    has business reaching it — but a self-hosted install's private network is its own."""
    monkeypatch.setenv("HTTP_EGRESS_ALLOWLIST", "10.0.0.0/8")
    await assert_allowed("http://10.0.0.5/internal")


@pytest.mark.asyncio
async def test_the_allowlist_does_not_leak_to_neighbouring_ranges(monkeypatch):
    monkeypatch.setenv("HTTP_EGRESS_ALLOWLIST", "10.0.0.0/8")
    with pytest.raises(EgressBlocked):
        await assert_allowed("http://192.168.1.1/x")


@pytest.mark.asyncio
async def test_metadata_stays_blocked_unless_named_explicitly(monkeypatch):
    """Allowing a private range must not silently hand over the metadata service too."""
    monkeypatch.setenv("HTTP_EGRESS_ALLOWLIST", "10.0.0.0/8")
    with pytest.raises(EgressBlocked):
        await assert_allowed("http://169.254.169.254/metadata")


@pytest.mark.asyncio
async def test_nothing_is_allowed_by_default(monkeypatch):
    monkeypatch.delenv("HTTP_EGRESS_ALLOWLIST", raising=False)
    with pytest.raises(EgressBlocked):
        await assert_allowed("http://10.0.0.5/internal")


# --------------------------------------------------------------------------- the node

@pytest.mark.asyncio
async def test_the_function_node_reports_a_refusal_rather_than_an_unexpected_error(monkeypatch):
    """The catch-all would have made this "Unexpected error: ...", which reads like our fault and
    tells the author nothing about what to change."""
    from app.services.functions.http_request import HttpRequestFunction

    result = await HttpRequestFunction().execute(
        {}, {"url": "http://169.254.169.254/metadata", "method": "GET"}
    )

    assert result.success is False
    assert result.metadata.get("blocked") is True
    assert "not allowed" in result.error


@pytest.mark.asyncio
async def test_the_webhook_function_is_guarded_too():
    """Same primitive, same reachable network — it posts wherever it is told and returns the
    response."""
    from app.services.functions.send_webhook import SendWebhookFunction

    result = await SendWebhookFunction().execute(
        {}, {"url": "http://127.0.0.1:6379/", "event_type": "test", "payload": {"a": 1}}
    )

    assert result.success is False
    assert result.metadata.get("blocked") is True


@pytest.mark.asyncio
async def test_a_refused_webhook_is_not_retried():
    """A refused destination is refused identically every time; retrying multiplies log noise from
    what is a configuration mistake."""
    from app.services.functions.send_webhook import SendWebhookFunction

    result = await SendWebhookFunction().execute(
        {}, {"url": "http://10.0.0.1/hook", "event_type": "test", "retry_count": 3}
    )

    assert result.success is False
    assert (result.metadata or {}).get("attempts") in (None, 1)


@pytest.mark.asyncio
async def test_an_unresolvable_host_is_refused_rather_than_attempted():
    """Fail closed. A name that does not resolve cannot be shown to be public, and the guard's job
    is to be sure — not to give the benefit of the doubt to a destination it could not check."""
    with pytest.raises(EgressBlocked, match="resolve"):
        await assert_allowed("https://no-such-host.invalid/path")


@pytest.mark.asyncio
async def test_pinned_transport_keeps_the_logical_https_origin(monkeypatch):
    from app.services import http_egress

    resolved = []
    async def resolve(host):
        resolved.append(host)
        return [ipaddress.ip_address("8.8.8.8")]

    async def receive(self, request):
        assert request.url.host == "8.8.8.8"
        assert request.headers["host"] == "example.org:8443"
        assert request.extensions["sni_hostname"] == "example.org"
        # The underlying HTTP client consumes the stream even for a bodyless GET.
        assert b"".join([part async for part in request.stream]) == b""
        return httpx.Response(200)

    monkeypatch.setattr(http_egress, "_resolve", resolve)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", receive)
    async with httpx.AsyncClient(transport=http_egress.GuardedTransport()) as client:
        response = await client.get("https://example.org:8443/service")
        assert response.request.url.host == "example.org"
    assert resolved == ["example.org"]


@pytest.mark.asyncio
async def test_pinned_request_preserves_streaming_post_and_original_url(monkeypatch):
    from app.services import http_egress

    async def body():
        yield b"first"
        yield b"second"

    async def receive(self, request):
        assert request.method == "POST"
        assert request.url.raw_path == b"/items?q=1"
        assert request.headers["content-type"] == "text/plain"
        assert [part async for part in request.stream] == [b"first", b"second"]
        return httpx.Response(204)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", receive)
    async with httpx.AsyncClient(transport=http_egress.GuardedTransport()) as client:
        response = await client.post("https://8.8.8.8/items?q=1", content=body(),
                                     headers={"Content-Type": "text/plain"})
    assert response.status_code == 204
    assert "sni_hostname" not in response.request.extensions


@pytest.mark.asyncio
async def test_mcp_clients_use_the_same_network_rules(monkeypatch):
    from app.services.http_egress import mcp_connection

    monkeypatch.delenv("HTTP_EGRESS_ALLOWLIST", raising=False)
    for protocol in ("http", "sse", "streamable_http"):
        config = mcp_connection("http://localhost", protocol)
        async with config["httpx_client_factory"]() as client:
            with pytest.raises(EgressBlocked):
                await client.get("http://127.0.0.1/")
    with pytest.raises(EgressBlocked):
        mcp_connection("http://localhost", "stdio")
