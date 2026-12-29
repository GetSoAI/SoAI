"""SoAI - MCP web scraper proxy management [backend/mcp/rag/scraper/proxy.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import contextlib
from collections.abc import AsyncGenerator
from typing import TYPE_CHECKING
from urllib.parse import urlparse

import httpx2

from core.errors.exception_logging import log_handled_exception
from core.errors.http_recoverable import HTTP_RECOVERABLE_EXCEPTIONS
from core.logging.trace import get_logger
from core.network.http_transport import PolicyPinnedAsyncHTTPTransport
from core.network.outbound_http_profiles import build_outbound_request_headers
from core.network.pinned_connections import PinnedHost
from core.runtime.network_policy import (
    require_online_mode,
    require_runtime_http_pin,
    resolve_outbound_http_request_addresses,
)

if TYPE_CHECKING:
    from mcp.rag.scraper.internal_protocols import WebContentFetcherProtocol

__all__ = (
    "get_http_client",
    "get_proxy_url",
    "should_bypass_proxy",
)

LOGGER_NAME = "SoAI.mcp.rag.proxy"
OPERATION = "mcp.rag.scraper.proxy.should_bypass_proxy"


def should_bypass_proxy(self: WebContentFetcherProtocol, url: str) -> bool:
    logger = get_logger(LOGGER_NAME)
    if not self.proxy_no_proxy:
        return False
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        if not host:
            return False
        no_proxy_hosts = [
            host.strip().lower() for host in self.proxy_no_proxy.split(",") if host.strip()
        ]
        return host in no_proxy_hosts
    except HTTP_RECOVERABLE_EXCEPTIONS as exception:
        log_handled_exception(
            logger,
            exception,
            message="Failed to parse URL for proxy bypass evaluation (non-critical).",
            operation=OPERATION,
            details={"url": url},
            level="debug",
        )
        return False


def get_proxy_url(self: WebContentFetcherProtocol) -> str | None:
    if not self.proxy_enabled:
        return None
    proxies = self.proxy_list
    if self.proxy_rotation_enabled and proxies:
        index = self.proxy_sequential_index % len(proxies)
        self.set_proxy_sequential_index(self.proxy_sequential_index + 1)
        proxy = proxies[index]
        return proxy
    if self.proxy_socks5:
        return self.proxy_socks5
    if self.proxy_https:
        return self.proxy_https
    if self.proxy_http:
        return self.proxy_http
    return None


@contextlib.asynccontextmanager
async def get_http_client(
    self: WebContentFetcherProtocol,
    url: str = "",
    pinned: PinnedHost | None = None,
) -> AsyncGenerator[httpx2.AsyncClient]:
    use_proxy = not (url and should_bypass_proxy(self, url))
    proxy_url = get_proxy_url(self) if use_proxy else None
    if not proxy_url and pinned is None:
        yield self.http_client
        return

    def admit_proxy() -> None:
        require_online_mode(self.runtime_flags, source="mcp_rag_scraper.proxy")

    async def request_pinner(request: httpx2.Request) -> PinnedHost | None:
        request_host = request.url.host or ""
        live_addresses = await resolve_outbound_http_request_addresses(
            self.runtime_flags, request, source="mcp_rag_scraper"
        )
        if live_addresses and request_host:
            return PinnedHost(addresses=live_addresses, original_host=request_host)
        if pinned is not None and request_host.lower() == pinned.original_host.lower():
            return pinned
        return None

    def admit_pin(request: httpx2.Request, admitted: PinnedHost) -> None:
        require_runtime_http_pin(
            self.runtime_flags, admitted.addresses, url=str(request.url), source="mcp_rag_scraper"
        )

    transport = PolicyPinnedAsyncHTTPTransport(
        request_pinner=request_pinner,
        proxy=httpx2.Proxy(proxy_url) if proxy_url else None,
        proxy_admission=admit_proxy if proxy_url else None,
        pinned_admission=admit_pin,
    )
    async with httpx2.AsyncClient(
        headers=build_outbound_request_headers(profile_type="service_api"),
        timeout=self.timeout,
        transport=transport,
        trust_env=False,
    ) as client:
        yield client
