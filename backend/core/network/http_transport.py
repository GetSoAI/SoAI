"""SoAI - HTTP transports for network-policy enforced outbound connections [backend/core/network/http_transport.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass
from types import TracebackType
from typing import override

import httpx2

from core.errors.exceptions import ValidationError
from core.network.pinned_connections import (
    PINNED_CONNECTION_EXTENSION,
    AddressPreference,
    PinnedAddressTransport,
    PinnedConnectionTarget,
    PinnedHost,
)
from core.network.urls import format_host_for_url
from core.serialization.json import serialize_json_compact_stable
from core.serialization.json_parsing import parse_json_str_list

__all__ = (
    "PINNED_HOST_EXTENSION",
    "PolicyPinnedAsyncHTTPTransport",
    "build_pinned_host_extensions",
)

PINNED_HOST_EXTENSION = "soai.pinned_host"
_PINNED_HOST_POOL_LIMIT = 32


def build_pinned_host_extensions(addresses: tuple[str, ...], original_host: str) -> dict[str, str]:
    pinned = PinnedHost(addresses=addresses, original_host=original_host)
    return {
        PINNED_HOST_EXTENSION: serialize_json_compact_stable(
            [pinned.original_host, *pinned.addresses]
        )
    }


def _read_pinned_host_extension(request: httpx2.Request) -> PinnedHost | None:
    encoded = request.extensions.get(PINNED_HOST_EXTENSION)
    if encoded is None:
        return None
    if not isinstance(encoded, str):
        raise ValidationError("Pinned HTTP request extension is malformed.")
    values = parse_json_str_list(encoded, field=PINNED_HOST_EXTENSION)
    if len(values) < 2:
        raise ValidationError("Pinned HTTP request extension is malformed.")
    return PinnedHost(addresses=tuple(values[1:]), original_host=values[0])


@dataclass(slots=True)
class _HostPool:
    transport: httpx2.AsyncHTTPTransport
    preference: AddressPreference
    active: int = 0


async def _close_transports(transports: list[httpx2.AsyncHTTPTransport]) -> None:
    async with AsyncExitStack() as stack:
        for transport in transports:
            stack.push_async_callback(transport.aclose)


class _ReleasingStream(httpx2.AsyncByteStream):

    def __init__(self, stream: httpx2.AsyncByteStream, release: Callable[[], None]) -> None:
        self._stream = stream
        self._release = release

    @override
    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for chunk in self._stream:
            yield chunk

    @override
    async def aclose(self) -> None:
        try:
            await self._stream.aclose()
        finally:
            self._release()


class PolicyPinnedAsyncHTTPTransport(httpx2.AsyncHTTPTransport):

    def __init__(
        self,
        *,
        request_pinner: Callable[[httpx2.Request], Awaitable[PinnedHost | None]],
        limits: httpx2.Limits | None = None,
        trust_env: bool = False,
        proxy: httpx2.Proxy | None = None,
        proxy_admission: Callable[[], None] | None = None,
        pinned_admission: Callable[[httpx2.Request, PinnedHost], None] | None = None,
    ) -> None:
        if (proxy is None) != (proxy_admission is None):
            raise ValidationError("A guarded proxy route requires its admission policy.")
        self._ssl_context = httpx2.create_ssl_context(trust_env=trust_env)
        self._limits = limits or httpx2.Limits()
        self._trust_env = trust_env
        self._proxy = proxy
        self._host_pools: dict[str, _HostPool] = {}
        super().__init__(
            verify=self._ssl_context, limits=self._limits, trust_env=trust_env, proxy=proxy
        )
        self._request_pinner = request_pinner
        self._proxy_admission = proxy_admission
        self._pinned_admission = pinned_admission

    @override
    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        if self._proxy_admission is not None:
            self._proxy_admission()
        pinned = _read_pinned_host_extension(request)
        url = request.url
        if pinned is not None and str(url.host or "").lower() != pinned.original_host.lower():
            pinned = None
            request.extensions.pop(PINNED_HOST_EXTENSION, None)
        if pinned is not None and self._pinned_admission is not None:
            self._pinned_admission(request, pinned)
        else:
            pinned = await self._request_pinner(request)
            if self._proxy_admission is not None:
                self._proxy_admission()
        if pinned is None:
            return await super().handle_async_request(request)
        if str(url.host or "").lower() != pinned.original_host.lower():
            raise ValidationError("Pinned HTTP request host does not match the request URL.")
        port = url.port or (443 if str(url.scheme) == "https" else 80)
        default_port = 443 if str(url.scheme) == "https" else 80
        host_header = str(request.headers.get("Host") or "")
        if not host_header:
            host_header = format_host_for_url(pinned.original_host)
            if port != default_port:
                host_header = f"{format_host_for_url(pinned.original_host)}:{port}"
        host = pinned.original_host.lower()
        pool = self._host_pools.pop(host, None) or self._create_host_pool()
        self._host_pools[host] = pool
        address = pool.preference.select(str(url.scheme), port, pinned.addresses)
        new_headers = httpx2.Headers(request.headers)
        new_headers["Host"] = host_header
        extensions = dict(request.extensions)
        extensions["sni_hostname"] = pinned.original_host
        extensions[PINNED_CONNECTION_EXTENSION] = PinnedConnectionTarget(
            pinned=pinned, admit_address=self._build_address_admission(request, pinned)
        )
        rewritten = httpx2.Request(
            method=request.method,
            url=url.copy_with(host=address, port=port),
            headers=new_headers,
            stream=request.stream,
            extensions=extensions,
        )
        pool.active += 1
        released = False

        def release() -> None:
            nonlocal released
            if not released:
                released = True
                pool.active -= 1

        delivered = False
        try:
            await self._evict_idle_host_pools()
            response = await pool.transport.handle_async_request(rewritten)
            delivered = True
        finally:
            if not delivered:
                release()
        if response.is_closed:
            release()
            return response
        if not isinstance(response.stream, httpx2.AsyncByteStream):
            release()
            raise ValidationError("Pinned HTTP response stream is not asynchronous.")
        response.stream = _ReleasingStream(response.stream, release)
        return response

    def _build_address_admission(
        self, request: httpx2.Request, pinned: PinnedHost
    ) -> Callable[[str], None] | None:
        pinned_admission = self._pinned_admission
        if pinned_admission is None:
            return None

        def admit_address(address: str) -> None:
            pinned_admission(
                request, PinnedHost(addresses=(address,), original_host=pinned.original_host)
            )

        return admit_address

    def _create_host_pool(self) -> _HostPool:
        preference = AddressPreference()
        if self._proxy is None:
            return _HostPool(
                PinnedAddressTransport(
                    ssl_context=self._ssl_context, limits=self._limits, preference=preference
                ),
                preference,
            )
        return _HostPool(
            httpx2.AsyncHTTPTransport(
                verify=self._ssl_context,
                limits=self._limits,
                trust_env=self._trust_env,
                proxy=self._proxy,
            ),
            preference,
        )

    async def _evict_idle_host_pools(self) -> None:
        excess = len(self._host_pools) - _PINNED_HOST_POOL_LIMIT
        idle = [host for host, pool in self._host_pools.items() if pool.active == 0][
            : max(0, excess)
        ]
        await _close_transports([self._host_pools.pop(host).transport for host in idle])

    async def _close_host_pools(self) -> None:
        pools, self._host_pools = list(self._host_pools.values()), {}
        await _close_transports([pool.transport for pool in pools])

    @override
    async def __aexit__(
        self,
        exc_type: type[BaseException] | None = None,
        exc_value: BaseException | None = None,
        traceback: TracebackType | None = None,
    ) -> None:
        try:
            await super().__aexit__(exc_type, exc_value, traceback)
        finally:
            await self._close_host_pools()

    @override
    async def aclose(self) -> None:
        try:
            await super().aclose()
        finally:
            await self._close_host_pools()
