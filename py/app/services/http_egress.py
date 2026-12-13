"""Apply the operator's network policy on each HTTP hop.

Resolve once per hop and connect directly to a validated IP. Preserve the original
authority for TLS validation and HTTP routing. Keep separate pools per authority.
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
import socket
from typing import Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)

ALLOWED_SCHEMES = ("http", "https")

# Addresses Python's own classification does not flag. Alibaba Cloud's metadata service is a
# routable-looking address with no special bits set, so it has to be named.
_EXTRA_BLOCKED = frozenset({
    ipaddress.ip_address("100.100.100.200"),
    ipaddress.ip_address("168.63.129.16"),
})

# Comma-separated hosts or CIDRs a deployment deliberately allows, for a self-hosted install whose
# private network genuinely belongs to the person running it. Empty by default: on a multi-tenant
# deployment the private network is OURS, and no tenant has business reaching it.
_ALLOWLIST_ENV = "HTTP_EGRESS_ALLOWLIST"


class EgressBlocked(Exception):
    """A request was refused before it left the process."""


def _allowlist() -> List[str]:
    raw = os.getenv(_ALLOWLIST_ENV) or ""
    return [item.strip() for item in raw.split(",") if item.strip()]


def _is_allowlisted(host: str, address: ipaddress._BaseAddress) -> bool:
    for entry in _allowlist():
        if entry.lower() == host.lower():
            return True
        try:
            if address in ipaddress.ip_network(entry, strict=False):
                return True
        except ValueError:
            continue
    return False


def classify(address: ipaddress._BaseAddress) -> Optional[str]:
    """Classify destinations without disclosing the resolved address."""
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        return classify(address.ipv4_mapped)
    if address in _EXTRA_BLOCKED:
        return "a cloud metadata service"
    if address.is_loopback:
        return "this server itself"
    if address.is_link_local:
        return "a link-local address, which is where cloud metadata services live"
    if address.is_unspecified:
        return "an unspecified address"
    if address.is_multicast:
        return "a multicast address"
    if address.is_private:
        return "a private network address"
    if address.is_reserved or not address.is_global:
        return "a reserved address"
    return None


async def _resolve(host: str) -> List[ipaddress._BaseAddress]:
    """Every address a hostname answers with.

    All of them, not the first: a name that resolves to one public and one private address would
    otherwise pass a check and connect to whichever the stack happened to pick.
    """
    try:
        return [ipaddress.ip_address(host)]
    except ValueError:
        pass

    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise EgressBlocked("Could not resolve the destination.") from exc

    addresses = []
    for info in infos:
        try:
            addresses.append(ipaddress.ip_address(info[4][0]))
        except ValueError:
            continue
    if not addresses:
        raise EgressBlocked(f"Could not resolve {host!r} to any address.")
    return addresses


async def _destinations(url: httpx.URL):
    if url.scheme not in ALLOWED_SCHEMES:
        raise EgressBlocked("Only http and https requests are allowed.")
    host = url.raw_host.decode("ascii")
    if not host or url.userinfo or "%" in host:
        raise EgressBlocked("The destination needs a host without embedded credentials.")
    addresses = await _resolve(host)
    for address in addresses:
        reason = classify(address)
        if reason:
            if reason in ("a private network address", "this server itself") and _is_allowlisted(host, address):
                continue
            logger.warning("Blocked outbound request")
            raise EgressBlocked(f"Requests are not allowed to {reason}.")
    return sorted(set(addresses), key=lambda addr: addr.version)


async def assert_allowed(url: str) -> None:
    await _destinations(httpx.URL(url))


class GuardedTransport(httpx.AsyncBaseTransport):
    """Keep user-selected HTTP connections on approved addresses, including redirects."""

    def __init__(self, verify: bool = True):
        self.verify = verify
        self.pools: dict[tuple, httpx.AsyncHTTPTransport] = {}

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        addresses = await _destinations(url)
        authority = (url.scheme, url.netloc)
        if authority not in self.pools:
            self.pools[authority] = httpx.AsyncHTTPTransport(verify=self.verify, trust_env=False)
        pool = self.pools[authority]
        for index, address in enumerate(addresses):
            # HTTPX drops the live stream when a Request is copied. Forward it
            # unchanged, including the empty stream consumed for a GET.
            headers = request.headers.copy()
            headers["host"] = url.netloc.decode("ascii")
            pinned = httpx.Request(
                request.method,
                url.copy_with(host=str(address)),
                headers=headers,
                stream=request.stream,
                extensions={**request.extensions, "sni_hostname": url.raw_host.decode("ascii")},
            )
            try:
                return await pool.handle_async_request(pinned)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if index + 1 == len(addresses):
                    raise
        raise EgressBlocked("The destination is unavailable.")

    async def aclose(self):
        for pool in self.pools.values():
            await pool.aclose()
        self.pools.clear()


def guarded_mcp_client(headers=None, timeout=None, auth=None):
    return httpx.AsyncClient(
        headers=headers, auth=auth, timeout=timeout or httpx.Timeout(30.0, read=300),
        transport=GuardedTransport(), trust_env=False,
    )


def mcp_connection(url: str, transport: str):
    if transport not in {"streamable_http", "http", "sse"}:
        raise EgressBlocked("Choose an HTTP transport for this MCP server.")
    return {"url": url, "transport": transport, "httpx_client_factory": guarded_mcp_client}


async def _guard_hook(request: httpx.Request) -> None:
    await assert_allowed(str(request.url))


def egress_hooks() -> Dict[str, list]:
    """Event hooks that validate every hop, redirects included.

    Passed to `httpx.AsyncClient(event_hooks=...)`. httpx calls the request hook once per hop
    inside its redirect loop, which is what makes this cover destinations the author never wrote.
    """
    return {"request": [_guard_hook]}
