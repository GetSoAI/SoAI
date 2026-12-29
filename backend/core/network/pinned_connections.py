"""SoAI - Pinned HTTPCore connections established across policy-validated addresses [backend/core/network/pinned_connections.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ipaddress
import ssl
from contextvars import ContextVar
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, override

import httpcore2
import httpx2

from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.errors.exceptions import ValidationError
from core.network.address_racing import (
    ConnectionAttemptBudget,
    close_network_stream,
    order_connection_addresses,
    race_address_connections,
    remaining_connect_seconds,
)
from core.types.json_value import coerce_json_dict
from core.validation.numbers import coerce_finite_number

if TYPE_CHECKING:
    from collections.abc import Callable

__all__ = (
    "PINNED_CONNECTION_EXTENSION",
    "AddressPreference",
    "PinnedAddressTransport",
    "PinnedConnectionTarget",
    "PinnedHost",
)

PINNED_CONNECTION_EXTENSION = "soai.pinned_connection"


@dataclass(frozen=True, slots=True)
class PinnedHost:
    addresses: tuple[str, ...]
    original_host: str

    def __post_init__(self) -> None:
        if not self.original_host.strip():
            raise ValidationError("Pinned HTTP host requires its original hostname.")
        if not self.addresses or len(set(self.addresses)) != len(self.addresses):
            raise ValidationError("Pinned HTTP host requires unique validated addresses.")
        for address in self.addresses:
            try:
                ipaddress.ip_address(address)
            except ValueError as exception:
                raise ValidationError(
                    "Pinned HTTP host address is not an IP address."
                ) from exception


@dataclass(frozen=True, slots=True)
class _PreferredAddress:
    scheme: str
    port: int
    address: str
    generation: int


@dataclass(slots=True)
class AddressPreference:
    preferred: _PreferredAddress | None = None
    generation: int = 0

    def select(self, scheme: str, port: int, addresses: tuple[str, ...]) -> str:
        preferred = self.preferred
        if (
            preferred is not None
            and preferred.scheme == scheme
            and preferred.port == port
            and preferred.address in addresses
        ):
            return preferred.address
        return addresses[0]

    def begin_attempt(self) -> int:
        self.generation += 1
        return self.generation

    def record(self, scheme: str, port: int, address: str, generation: int) -> None:
        preferred = self.preferred
        if preferred is None or preferred.generation < generation:
            self.preferred = _PreferredAddress(scheme, port, address, generation)


@dataclass(frozen=True, slots=True)
class PinnedConnectionTarget:
    pinned: PinnedHost
    admit_address: Callable[[str], None] | None


@dataclass(frozen=True, slots=True)
class _RequestTarget:
    target: PinnedConnectionTarget
    connect_timeout: float | None


def _read_connect_timeout(request: httpx2.Request) -> float | None:
    raw_timeouts = request.extensions.get("timeout")
    if raw_timeouts is None:
        return None
    timeouts = coerce_json_dict(raw_timeouts)
    if timeouts is None:
        raise ValidationError("HTTP timeout configuration is malformed.")
    raw_timeout = timeouts.get("connect")
    if raw_timeout is None:
        return None
    timeout = coerce_finite_number(raw_timeout)
    if timeout is None or timeout < 0:
        raise ValidationError("HTTP connect timeout must be a nonnegative finite number.")
    return timeout


def _require_request_target(
    request_target: ContextVar[_RequestTarget | None],
) -> _RequestTarget:
    current = request_target.get()
    if current is None:
        raise ValidationError("Pinned HTTP connection requires validated addresses.")
    return current


def _bind_request_host(request: httpcore2.Request, host: bytes) -> None:
    request.url = httpcore2.URL(
        scheme=request.url.scheme, host=host, port=request.url.port, target=request.url.target
    )


class _PinnedAddressConnection(httpcore2.AsyncHTTPConnection):

    def __init__(
        self,
        origin: httpcore2.Origin,
        *,
        preference: AddressPreference,
        attempt_budget: ConnectionAttemptBudget,
        request_target: ContextVar[_RequestTarget | None],
        ssl_context: ssl.SSLContext | None,
        keepalive_expiry: float | None,
        network_backend: httpcore2.AsyncNetworkBackend,
    ) -> None:
        super().__init__(
            origin=origin,
            ssl_context=ssl_context,
            keepalive_expiry=keepalive_expiry,
            http1=True,
            http2=False,
            network_backend=network_backend,
        )
        self._preference = preference
        self._attempt_budget = attempt_budget
        self._request_target = request_target

    @override
    async def handle_async_request(self, request: httpcore2.Request) -> httpcore2.Response:
        target = _require_request_target(self._request_target).target
        address = self._origin.host.decode("ascii")
        if address not in target.pinned.addresses:
            raise ValidationError("Pinned HTTP connection origin is not a validated address.")
        if target.admit_address is not None:
            target.admit_address(address)
        return await super().handle_async_request(request)

    @override
    async def _connect(self, request: httpcore2.Request) -> httpcore2.AsyncNetworkStream:
        request_target = _require_request_target(self._request_target)
        target = request_target.target
        first_address = self._origin.host.decode("ascii")
        deadline = (
            None
            if request_target.connect_timeout is None
            else deadline_after(request_target.connect_timeout)
        )
        if len(target.pinned.addresses) == 1:
            await self._attempt_budget.wait_for_base_capacity(deadline)
            if target.admit_address is not None:
                target.admit_address(first_address)
            return await super()._connect(request)
        scheme = self._origin.scheme.decode("ascii")
        generation = self._preference.begin_attempt()
        address, stream = await race_address_connections(
            order_connection_addresses(target.pinned.addresses, first_address),
            partial(self._open_address_stream, target),
            budget=self._attempt_budget,
            deadline=deadline,
        )
        winning_host = address.encode("ascii")
        self._origin = httpcore2.Origin(self._origin.scheme, winning_host, self._origin.port)
        _bind_request_host(request, winning_host)
        self._preference.record(scheme, self._origin.port, address, generation)
        return stream

    async def _open_address_stream(
        self, target: PinnedConnectionTarget, address: str, deadline: MonotonicDeadline | None
    ) -> httpcore2.AsyncNetworkStream:
        if target.admit_address is not None:
            target.admit_address(address)
        stream = await self._network_backend.connect_tcp(
            host=address,
            port=self._origin.port,
            timeout=remaining_connect_seconds(deadline),
            local_address=self._local_address,
            socket_options=self._socket_options,
        )
        if self._origin.scheme not in (b"https", b"wss"):
            return stream
        ssl_context = self._ssl_context or httpcore2.default_ssl_context()
        ssl_context.set_alpn_protocols(["http/1.1"])
        handed_over = False
        try:
            tls_stream = await stream.start_tls(
                ssl_context=ssl_context,
                server_hostname=target.pinned.original_host,
                timeout=remaining_connect_seconds(deadline),
            )
            handed_over = True
            return tls_stream
        finally:
            if not handed_over:
                await close_network_stream(stream)


class _PinnedConnectionPool(httpcore2.AsyncConnectionPool):

    def __init__(
        self,
        *,
        ssl_context: ssl.SSLContext,
        limits: httpx2.Limits,
        preference: AddressPreference,
        request_target: ContextVar[_RequestTarget | None],
    ) -> None:
        super().__init__(
            ssl_context=ssl_context,
            max_connections=limits.max_connections,
            max_keepalive_connections=limits.max_keepalive_connections,
            keepalive_expiry=limits.keepalive_expiry,
            http1=True,
            http2=False,
        )
        self._preference = preference
        self._request_target = request_target
        self._waiting_targets: dict[httpcore2.Request, PinnedConnectionTarget] = {}
        self._attempt_budget = ConnectionAttemptBudget(self._spare_connections)

    def _spare_connections(self) -> int:
        return self._max_connections - len(self._connections)

    @override
    async def handle_async_request(self, request: httpcore2.Request) -> httpcore2.Response:
        self._waiting_targets[request] = _require_request_target(self._request_target).target
        try:
            return await super().handle_async_request(request)
        finally:
            del self._waiting_targets[request]

    @override
    def create_connection(self, origin: httpcore2.Origin) -> httpcore2.AsyncConnectionInterface:
        return _PinnedAddressConnection(
            origin,
            preference=self._preference,
            attempt_budget=self._attempt_budget,
            request_target=self._request_target,
            ssl_context=self._ssl_context,
            keepalive_expiry=self._keepalive_expiry,
            network_backend=self._network_backend,
        )

    @override
    def _assign_requests_to_connections(self) -> list[httpcore2.AsyncConnectionInterface]:
        available = [connection for connection in self._connections if connection.is_available()]
        assignable = len(available) + max(self._spare_connections(), 0)
        for pool_request in self._requests:
            if assignable <= 0:
                break
            if pool_request.is_queued():
                assignable -= 1
                self._retarget_queued_request(pool_request.request, available)
        return super()._assign_requests_to_connections()

    def _retarget_queued_request(
        self, request: httpcore2.Request, available: list[httpcore2.AsyncConnectionInterface]
    ) -> None:
        target = self._waiting_targets.get(request)
        if target is None or len(target.pinned.addresses) == 1:
            return
        current = request.url.origin
        if current.host.decode("ascii") not in target.pinned.addresses or any(
            connection.can_handle_request(current) for connection in available
        ):
            return
        for connection in available:
            for address in target.pinned.addresses:
                host = address.encode("ascii")
                if connection.can_handle_request(
                    httpcore2.Origin(current.scheme, host, current.port)
                ):
                    _bind_request_host(request, host)
                    return
        preferred = self._preference.select(
            current.scheme.decode("ascii"), current.port, target.pinned.addresses
        ).encode("ascii")
        if preferred != current.host:
            _bind_request_host(request, preferred)


class PinnedAddressTransport(httpx2.AsyncHTTPTransport):

    def __init__(
        self, *, ssl_context: ssl.SSLContext, limits: httpx2.Limits, preference: AddressPreference
    ) -> None:
        super().__init__(verify=ssl_context, limits=limits, trust_env=False)
        self._request_target: ContextVar[_RequestTarget | None] = ContextVar(
            "soai_pinned_request_target", default=None
        )
        self._pool = _PinnedConnectionPool(
            ssl_context=ssl_context,
            limits=limits,
            preference=preference,
            request_target=self._request_target,
        )

    @override
    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        target = request.extensions.get(PINNED_CONNECTION_EXTENSION)
        if not isinstance(target, PinnedConnectionTarget):
            raise ValidationError("Pinned HTTP connection requires validated addresses.")
        token = self._request_target.set(
            _RequestTarget(target=target, connect_timeout=_read_connect_timeout(request))
        )
        try:
            return await super().handle_async_request(request)
        finally:
            self._request_target.reset(token)
