"""SoAI - Task registry cache update and clearing operations [backend/tasks/registry/cache_operations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable, Coroutine
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from tasks.registry.cache_policy import update_cache_with_incoming_task

if TYPE_CHECKING:
    from asyncio import Event

    from core.tasks.protocols import TaskRegistryLifecycleView
    from core.tasks.task import Task
    from tasks.registry.task_completion_events import TaskCompletionEvents

__all__ = (
    "clear_tasks_from_caches",
    "update_task_cache",
)


async def clear_tasks_from_caches(
    registry: TaskRegistryLifecycleView,
    completion_events: TaskCompletionEvents,
    task_ids: tuple[str, ...],
) -> None:
    async with registry.tasks_lock, completion_events.lock:
        registry.advance_cache_purge_generation()
        for task_id in task_ids:
            registry.tasks.pop(task_id, None)
            registry.terminal_cache.pop(task_id, None)
            completion_events.signal_locked(task_id)


async def update_task_cache(
    registry: TaskRegistryLifecycleView,
    task: Task,
    ensure_completion_event_fn: Callable[[str, bool], Coroutine[None, None, Event]],
    *,
    admitted_generation: int | None = None,
) -> Task | None:
    try:
        _ = task.task_id
    except AttributeError as exception:
        raise ValidationError("Task instance is required.") from exception
    return await update_cache_with_incoming_task(
        registry,
        task,
        ensure_completion_event_fn=ensure_completion_event_fn,
        admitted_generation=admitted_generation,
    )
