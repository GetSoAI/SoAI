"""SoAI - Guarded runtime HTTP client construction [backend/core/runtime/network_http_client.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from http.cookiejar import Cookie, CookieJar, DefaultCookiePolicy
from typing import override
from urllib.request import Request

import httpx2
from httpx2._utils import get_environment_proxies

from core.network.dns_cache import DnsResolutionCache
from core.network.http_transport import PolicyPinnedAsyncHTTPTransport
from core.network.outbound_http_profiles import build_outbound_request_headers
from core.network.pinned_connections import PinnedHost
from core.runtime.network_policy import (
    require_online_mode,
    require_runtime_http_pin,
    resolve_outbound_http_request_addresses,
)
from core.runtime.protocols import RuntimeFlagsViewProtocol

__all__ = ("create_guarded_async_http_client",)


class _RejectAmbientCookiesPolicy(DefaultCookiePolicy):
    @override
    def set_ok(self, cookie: Cookie, request: Request) -> bool:
        _ = cookie, request
        return False


def create_guarded_async_http_client(
    flags: RuntimeFlagsViewProtocol,
    *,
    source: str,
    timeout: httpx2.Timeout | float | None = None,
    limits: httpx2.Limits | None = None,
    trust_env: bool = False,
    dns_cache: DnsResolutionCache | None = None,
    default_headers: dict[str, str] | None = None,
) -> httpx2.AsyncClient:
    effective_dns_cache = dns_cache or DnsResolutionCache(ttl_seconds=60.0, max_entries=1024)
    effective_limits = limits or httpx2.Limits()

    async def request_pinner(request: httpx2.Request) -> PinnedHost | None:
        addresses = await resolve_outbound_http_request_addresses(
            flags,
            request,
            source=source,
            dns_cache=effective_dns_cache,
        )
        original_host = request.url.host or ""
        if not addresses or not original_host:
            return None
        return PinnedHost(addresses=addresses, original_host=original_host)

    def admit_pin(request: httpx2.Request, pinned: PinnedHost) -> None:
        require_runtime_http_pin(flags, pinned.addresses, url=str(request.url), source=source)

    transport = PolicyPinnedAsyncHTTPTransport(
        request_pinner=request_pinner,
        limits=effective_limits,
        trust_env=trust_env,
        pinned_admission=admit_pin,
    )

    def admit_environment_proxy() -> None:
        require_online_mode(flags, source=f"{source}.environment_proxy")

    proxy_mounts: dict[str, httpx2.AsyncBaseTransport | None] = {}
    if trust_env:
        for pattern, proxy_url in get_environment_proxies().items():
            proxy_mounts[pattern] = (
                PolicyPinnedAsyncHTTPTransport(
                    request_pinner=request_pinner,
                    limits=effective_limits,
                    trust_env=True,
                    proxy=httpx2.Proxy(proxy_url),
                    proxy_admission=admit_environment_proxy,
                    pinned_admission=admit_pin,
                )
                if proxy_url is not None
                else None
            )
    return httpx2.AsyncClient(
        headers=(
            default_headers
            if default_headers is not None
            else build_outbound_request_headers(profile_type="neutral_runtime")
        ),
        timeout=timeout,
        limits=effective_limits,
        cookies=CookieJar(policy=_RejectAmbientCookiesPolicy()),
        transport=transport,
        mounts=proxy_mounts,
        trust_env=trust_env,
    )
