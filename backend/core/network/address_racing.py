"""SoAI - Staggered connection racing across policy-validated addresses [backend/core/network/address_racing.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ipaddress
from typing import TYPE_CHECKING

import httpcore2
from anyio import CancelScope, Event, create_task_group, move_on_after

from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.timing.constants import ASYNC_POLL_SLICE_SEC

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from anyio.abc import TaskGroup

    from core.concurrency.deadlines import MonotonicDeadline

    type AddressStreamOpener = Callable[
        [str, MonotonicDeadline | None], Awaitable[httpcore2.AsyncNetworkStream]
    ]

__all__ = (
    "ConnectionAttemptBudget",
    "close_network_stream",
    "order_connection_addresses",
    "race_address_connections",
    "remaining_connect_seconds",
)


def order_connection_addresses(addresses: tuple[str, ...], first: str) -> tuple[str, ...]:
    first_version = ipaddress.ip_address(first).version
    same_family = [
        address
        for address in addresses
        if address != first and ipaddress.ip_address(address).version == first_version
    ]
    other_family = [
        address for address in addresses if ipaddress.ip_address(address).version != first_version
    ]
    ordered = [first]
    for index in range(max(len(same_family), len(other_family))):
        ordered.extend(other_family[index : index + 1])
        ordered.extend(same_family[index : index + 1])
    return tuple(ordered)


def remaining_connect_seconds(deadline: MonotonicDeadline | None) -> float | None:
    return None if deadline is None else deadline.remaining_seconds()


async def close_network_stream(stream: httpcore2.AsyncNetworkStream) -> None:
    with CancelScope(shield=True):
        await stream.aclose()


class ConnectionAttemptBudget:
    __slots__ = ("_release_waiters", "_reserved", "_spare_connections")

    def __init__(self, spare_connections: Callable[[], int]) -> None:
        self._spare_connections = spare_connections
        self._reserved = 0
        self._release_waiters: set[Event] = set()

    def try_reserve(self, *, extra: bool) -> bool:
        requested = 1 if extra else 0
        if self._reserved + requested > self._spare_connections():
            return False
        self._reserved += requested
        return True

    def release(self) -> None:
        self._reserved -= 1
        waiters, self._release_waiters = self._release_waiters, set()
        for waiter in waiters:
            waiter.set()

    async def wait_for_release(self, waiter: Event, deadline: MonotonicDeadline | None) -> None:
        self._release_waiters.add(waiter)
        try:
            with move_on_after(remaining_connect_seconds(deadline)):
                await waiter.wait()
        finally:
            self._release_waiters.discard(waiter)

    async def wait_for_base_capacity(self, deadline: MonotonicDeadline | None) -> None:
        while not self.try_reserve(extra=False):
            if deadline is not None and deadline.expired():
                raise httpcore2.ConnectTimeout("Timed out waiting for connection attempt capacity.")
            await self.wait_for_release(Event(), deadline)


async def race_address_connections(
    addresses: tuple[str, ...],
    open_stream: AddressStreamOpener,
    *,
    budget: ConnectionAttemptBudget,
    deadline: MonotonicDeadline | None,
    attempt_delay_sec: float = ASYNC_POLL_SLICE_SEC,
) -> tuple[str, httpcore2.AsyncNetworkStream]:
    winner: tuple[str, httpcore2.AsyncNetworkStream] | None = None
    failures: list[httpcore2.ConnectError | httpcore2.ConnectTimeout] = []
    unexpected: list[Exception] = []
    in_flight = 0
    extra_reservations = 0
    attempt_scopes: list[CancelScope] = []
    settled = Event()

    def settle_attempt() -> None:
        nonlocal in_flight, extra_reservations
        in_flight -= 1
        if extra_reservations > max(in_flight - 1, 0):
            extra_reservations -= 1
            budget.release()
        settled.set()

    async def attempt(address: str, scope: CancelScope, task_group: TaskGroup) -> None:
        nonlocal winner
        try:
            with scope:
                try:
                    stream = await open_stream(address, deadline)
                except (httpcore2.ConnectError, httpcore2.ConnectTimeout) as exception:
                    failures.append(exception)
                    return
                except HANDLED_RUNTIME_EXCEPTIONS as exception:
                    unexpected.append(exception)
                    task_group.cancel_scope.cancel()
                    return
                if winner is None:
                    winner = (address, stream)
                    task_group.cancel_scope.cancel()
                    return
                await close_network_stream(stream)
        finally:
            attempt_scopes.remove(scope)
            settle_attempt()

    async def reserve_attempt(task_group: TaskGroup) -> bool:
        nonlocal settled, in_flight, extra_reservations
        while not budget.try_reserve(extra=in_flight > 0):
            if deadline is not None and deadline.expired():
                return False
            settled = Event()
            if attempt_scopes:
                attempt_scopes[0].cancel()
                await settled.wait()
            else:
                await budget.wait_for_release(settled, deadline)
            if task_group.cancel_scope.cancel_called:
                return False
        if in_flight:
            extra_reservations += 1
        in_flight += 1
        return True

    selected: tuple[str, httpcore2.AsyncNetworkStream] | None = None
    try:
        async with create_task_group() as task_group:
            for index, address in enumerate(addresses):
                if index and in_flight:
                    settled = Event()
                    with move_on_after(attempt_delay_sec):
                        await settled.wait()
                if task_group.cancel_scope.cancel_called:
                    break
                if index and deadline is not None and deadline.expired():
                    break
                if not await reserve_attempt(task_group):
                    break
                scope = CancelScope()
                attempt_scopes.append(scope)
                _ = task_group.start_soon(attempt, address, scope, task_group)
        if not unexpected:
            selected, winner = winner, None
    finally:
        if winner is not None:
            await close_network_stream(winner[1])
    if unexpected:
        raise unexpected[0]
    if selected is not None:
        return selected
    timed_out = (deadline is not None and deadline.expired()) or any(
        isinstance(failure, httpcore2.ConnectTimeout) for failure in failures
    )
    last_failure = failures[-1] if failures else None
    if timed_out or last_failure is None:
        raise httpcore2.ConnectTimeout(
            f"Timed out connecting to {len(addresses)} validated addresses."
        ) from last_failure
    raise httpcore2.ConnectError(
        f"All {len(addresses)} validated addresses failed to connect: {last_failure}"
    ) from last_failure
