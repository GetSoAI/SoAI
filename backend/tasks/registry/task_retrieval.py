"""SoAI - Task registry reads and purge-fenced cache admission [backend/tasks/registry/task_retrieval.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import time
from functools import partial
from typing import TYPE_CHECKING

from core.errors.exceptions import ServiceUnavailableError
from core.tasks.eviction import evict_if_needed
from core.tasks.task_registry_cache import resolve_cached_task_locked
from tasks.registry.cache_policy import resolve_incoming_task, store_resolved_task
from tasks.registry.conversion import task_from_row

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from core.database.protocols_tasks import DatabaseTasksProtocol
    from core.tasks.protocols import TaskRegistryLifecycleView
    from core.tasks.task import Task
    from core.types.json import JSONDict
    from tasks.registry.task_completion_events import TaskCompletionEvents

__all__ = ("retrieve_cached_task", "retrieve_task", "retrieve_tasks")

_PURGE_REREAD_LIMIT = 3


async def retrieve_task(
    registry: TaskRegistryLifecycleView,
    database_tasks: DatabaseTasksProtocol,
    task_id: str,
    *,
    completion_events: TaskCompletionEvents,
    force_refresh: bool = False,
) -> Task | None:
    async def read() -> list[JSONDict]:
        row = await database_tasks.get_unified_task(task_id)
        return [] if row is None else [row]

    tasks, _ = await _retrieve(registry, completion_events, (task_id,), read, force_refresh)
    return tasks[0] if tasks else None


async def retrieve_tasks(
    registry: TaskRegistryLifecycleView,
    database_tasks: DatabaseTasksProtocol,
    task_ids: tuple[str, ...],
    *,
    completion_events: TaskCompletionEvents,
    force_refresh: bool = False,
) -> tuple[list[Task], int]:
    if not task_ids:
        return [], registry.cache_purge_generation()
    return await _retrieve(
        registry,
        completion_events,
        task_ids,
        partial(database_tasks.get_unified_tasks_by_ids, task_ids),
        force_refresh,
    )


async def _retrieve(
    registry: TaskRegistryLifecycleView,
    completion_events: TaskCompletionEvents,
    task_ids: tuple[str, ...],
    read: Callable[[], Awaitable[list[JSONDict]]],
    force_refresh: bool,
) -> tuple[list[Task], int]:
    for _ in range(_PURGE_REREAD_LIMIT):
        now = time.monotonic()
        async with registry.tasks_lock:
            generation = registry.cache_purge_generation()
            if not force_refresh:
                cached = [
                    task
                    for task_id in task_ids
                    if (task := resolve_cached_task_locked(registry, task_id, now=now)) is not None
                ]
                if len(cached) == len(task_ids):
                    async with completion_events.lock:
                        for task in cached:
                            if task.status.is_terminal():
                                completion_events.signal_locked(task.task_id)
                    return cached, generation
            previous = {
                task_id: (registry.tasks.get(task_id), registry.terminal_cache.get(task_id))
                for task_id in task_ids
            }
        rows = await read()
        loaded: dict[str, Task] = {}
        for row in rows:
            task = task_from_row(registry.task_catalog, row)
            loaded[task.task_id] = task
        missing = previous.keys() - loaded.keys()
        now = time.monotonic()
        async with registry.tasks_lock:
            if generation != registry.cache_purge_generation() or any(
                registry.tasks.get(task_id) is not previous[task_id][0]
                or registry.terminal_cache.get(task_id) is not previous[task_id][1]
                for task_id in missing
            ):
                continue
            resolved = {
                task_id: resolve_incoming_task(registry, task, now)
                for task_id, task in loaded.items()
            }
            async with completion_events.lock:
                for task_id in missing:
                    registry.tasks.pop(task_id, None)
                    registry.terminal_cache.pop(task_id, None)
                    completion_events.signal_locked(task_id)
                for task, changed in resolved.values():
                    if changed:
                        store_resolved_task(registry, task, now)
                    if task.status.is_terminal():
                        completion_events.signal_locked(task.task_id)
                evicted = evict_if_needed(registry)
                for task_id in evicted:
                    completion_events.signal_locked(task_id)
        for task_id in evicted:
            await registry.drop_task_lock(task_id)
        return [resolved[task_id][0] for task_id in task_ids if task_id in resolved], generation
    raise ServiceUnavailableError("The task cache changed while loading tasks. Retry the request.")


async def retrieve_cached_task(registry: TaskRegistryLifecycleView, task_id: str) -> Task | None:
    now = time.monotonic()
    async with registry.tasks_lock:
        return resolve_cached_task_locked(registry, task_id, now=now)
