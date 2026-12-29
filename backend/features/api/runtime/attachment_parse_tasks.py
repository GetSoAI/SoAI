"""SoAI - Active direct attachment parse task ownership [backend/features/api/runtime/attachment_parse_tasks.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.di.validation import require_dependencies
from core.errors.exceptions import StateError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.runtime.soai_identifiers import build_soai_id
from core.tasks.awaitable_cleanup import try_close_unawaited
from core.tasks.periodic import wait_for_periodic_tick
from core.tasks.supervised_task_spawner import spawn_supervised_tracked_task

if TYPE_CHECKING:
    from asyncio import Task
    from collections.abc import Awaitable, Callable, Coroutine

    from core.tasks.protocols import TaskCancellationBinderProtocol, TaskFinalizerTrackerProtocol
    from features.api.runtime.internal_protocols import (
        AttachmentParseCoroutineFactory,
        AttachmentParseTaskSpawnerProtocol,
    )

__all__ = (
    "AttachmentParseTaskRegistry",
    "AttachmentParseTaskRegistryDependencies",
)


async def _default_spawner(
    attachment_id: str,
    awaitable: Coroutine[None, None, None],
) -> Task[None]:
    return asyncio.create_task(awaitable, name=f"webui-attachment-parse:{attachment_id}")


@dataclass(frozen=True, slots=True)
class AttachmentParseTaskRegistryDependencies:
    task_spawner: AttachmentParseTaskSpawnerProtocol | None = None
    cancellation_binder: TaskCancellationBinderProtocol | None = None
    finalizer_tracker: TaskFinalizerTrackerProtocol | None = None

    def __post_init__(self) -> None:
        require_dependencies(owner="AttachmentParseTaskRegistryDependencies")


class AttachmentParseTaskRegistry:
    def __init__(self, deps: AttachmentParseTaskRegistryDependencies) -> None:
        self._task_spawner = deps.task_spawner or _default_spawner
        self._tasks: dict[str, Task[None]] = {}
        self._lock = asyncio.Lock()
        self._stop = asyncio.Event()
        self._wake = asyncio.Event()
        self._recovery: Task[None] | None = None
        self._cancellation_binder = deps.cancellation_binder
        self._finalizer_tracker = deps.finalizer_tracker

    @property
    def active_count(self) -> int:
        return sum(not task.done() for task in self._tasks.values())

    def wake_recovery(self) -> None:
        self._wake.set()

    def start_recovery(self, recover_pending: Callable[[], Awaitable[int]]) -> None:
        if self._stop.is_set() or self._recovery is not None:
            raise StateError("Attachment parse recovery lifecycle is already settled.")

        async def drain() -> None:
            while not self._stop.is_set():
                await recover_pending()
                if not await wait_for_periodic_tick(
                    stop_event=self._stop, wake_event=self._wake, interval_seconds=5.0
                ):
                    return

        self._recovery = spawn_supervised_tracked_task(
            drain,
            name="webui-attachment-parse-recovery",
            owner="webui_attachments",
            cancellation_id=build_soai_id(("sys", "attachment_parse", "recovery")),
            cancellation_binder=self._cancellation_binder,
            finalizer_tracker=self._finalizer_tracker,
        )

    async def schedule(
        self,
        attachment_id: str,
        coroutine_factory: AttachmentParseCoroutineFactory,
    ) -> Task[None]:
        async with self._lock:
            if self._stop.is_set():
                raise StateError("Attachment parse admission is closed.")
            existing = self._tasks.get(attachment_id)
            if existing is not None and not existing.done():
                return existing
            if existing is not None:
                self._tasks.pop(attachment_id, None)
            parse_coroutine = self._run_owned(attachment_id, coroutine_factory)
            try:
                task = await self._task_spawner(attachment_id, parse_coroutine)
            except asyncio.CancelledError:
                try_close_unawaited(parse_coroutine)
                raise
            except HANDLED_RUNTIME_EXCEPTIONS:
                try_close_unawaited(parse_coroutine)
                raise
            self._tasks[attachment_id] = task
            return task

    async def _run_owned(
        self,
        attachment_id: str,
        coroutine_factory: AttachmentParseCoroutineFactory,
    ) -> None:
        try:
            await coroutine_factory()
        finally:
            current_task = asyncio.current_task()
            async with self._lock:
                if self._tasks.get(attachment_id) is current_task:
                    self._tasks.pop(attachment_id, None)

    async def cancel_and_wait(self, attachment_id: str) -> bool:
        async with self._lock:
            task = self._tasks.get(attachment_id)
        if task is None:
            return False
        if not task.done():
            task.cancel()
        (result,) = await asyncio.gather(task, return_exceptions=True)
        async with self._lock:
            if self._tasks.get(attachment_id) is task:
                self._tasks.pop(attachment_id, None)
        if isinstance(result, Exception):
            raise result
        return True

    async def shutdown(self) -> None:
        async with self._lock:
            self._stop.set()
            tasks = tuple(self._tasks.values())
            self._tasks.clear()
            if self._recovery is not None:
                tasks = (*tasks, self._recovery)
                self._recovery = None
        for task in tasks:
            if not task.done():
                task.cancel()
        results = await asyncio.gather(*tasks, return_exceptions=True)
        failures = [result for result in results if isinstance(result, Exception)]
        if failures:
            raise ExceptionGroup("Attachment parse task shutdown failed.", failures)
