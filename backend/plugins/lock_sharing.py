"""SoAI - Plugin lock sharing during model downloads [backend/plugins/lock_sharing.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.lock_registry import (
    TTLAsyncLockRegistry,
    TTLAsyncLockRegistryDependencies,
)
from core.concurrency.lock_types import BoundedLockResult

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from core.plugins.protocols_lifecycle import PluginLifecycleLocksProtocol

__all__ = ("PluginLockSharing",)


class PluginLockSharing:
    def __init__(self, plugin_locks: PluginLifecycleLocksProtocol) -> None:
        self._plugin_locks = plugin_locks
        self._shared_locks: TTLAsyncLockRegistry[str] = TTLAsyncLockRegistry(
            TTLAsyncLockRegistryDependencies()
        )
        self._shared_with_engine: dict[str, bool] = {}
        self._waiting: dict[str, dict[asyncio.Timeout, bool]] = {}

    def is_shared(self, plugin_name: str) -> bool:
        return plugin_name in self._shared_with_engine

    def keeps_engine_running(self, plugin_name: str) -> bool:
        return self._shared_with_engine.get(plugin_name) is False

    def is_locked(self, plugin_name: str, *, with_engine: bool) -> bool:
        shared = self._is_shared_with(plugin_name, with_engine=with_engine)
        return (self._shared_locks if shared else self._plugin_locks).is_locked(plugin_name)

    def is_owned_by_current_task(self, plugin_name: str) -> bool:
        return self.nested_locks(plugin_name).is_owned_by_current_task(plugin_name)

    def nested_locks(self, plugin_name: str) -> PluginLifecycleLocksProtocol:
        if self._shared_locks.is_owned_by_current_task(plugin_name):
            return self._shared_locks
        return self._plugin_locks

    @asynccontextmanager
    async def share(self, plugin_name: str) -> AsyncGenerator[None]:
        self._shared_with_engine[plugin_name] = False
        self._reconsider_waiting(plugin_name, with_engine=False)
        try:
            yield
        finally:
            await uncancel_then_cleanup(self._stop_sharing(plugin_name))

    def share_with_engine(self, plugin_name: str) -> None:
        self._shared_with_engine[plugin_name] = True
        self._reconsider_waiting(plugin_name, with_engine=True)

    @asynccontextmanager
    async def scope(
        self, plugin_name: str, *, with_engine: bool, timeout_seconds: float | None
    ) -> AsyncGenerator[BoundedLockResult]:
        loop = asyncio.get_running_loop()
        deadline = None if timeout_seconds is None else loop.time() + timeout_seconds
        nested = self._shared_locks.is_owned_by_current_task(plugin_name)
        while True:
            shared = nested or self._is_shared_with(plugin_name, with_engine=with_engine)
            locks = self._shared_locks if shared else self._plugin_locks
            async with AsyncExitStack() as held:
                acquired = await self._acquire(
                    held, locks, plugin_name, with_engine=with_engine, deadline=deadline
                )
                still_shared = nested or self._is_shared_with(plugin_name, with_engine=with_engine)
                if acquired and shared is still_shared:
                    yield BoundedLockResult(acquired=True)
                    return
                if not acquired and deadline is not None and loop.time() >= deadline:
                    yield BoundedLockResult(acquired=False)
                    return

    def _is_shared_with(self, plugin_name: str, *, with_engine: bool) -> bool:
        return self.is_shared(plugin_name) and not (
            with_engine and self.keeps_engine_running(plugin_name)
        )

    async def _acquire(
        self,
        held: AsyncExitStack[bool | None],
        locks: PluginLifecycleLocksProtocol,
        plugin_name: str,
        *,
        with_engine: bool,
        deadline: float | None,
    ) -> bool:
        if plugin_name not in self._waiting:
            self._waiting[plugin_name] = {}
        waiting = self._waiting[plugin_name]
        try:
            async with asyncio.timeout_at(deadline) as attempt:
                waiting[attempt] = with_engine
                try:
                    await held.enter_async_context(locks[plugin_name])
                finally:
                    del waiting[attempt]
        except TimeoutError:
            return False
        return True

    def _reconsider_waiting(self, plugin_name: str, *, with_engine: bool) -> None:
        now = asyncio.get_running_loop().time()
        for attempt, needs_engine in self._waiting.get(plugin_name, {}).items():
            if needs_engine is with_engine and not attempt.expired():
                attempt.reschedule(now)

    async def _stop_sharing(self, plugin_name: str) -> None:
        async with self._shared_locks[plugin_name]:
            del self._shared_with_engine[plugin_name]
