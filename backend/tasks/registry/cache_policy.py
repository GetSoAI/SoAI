"""SoAI - Task registry cache policy helpers [backend/tasks/registry/cache_policy.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import time
from collections.abc import Callable, Coroutine
from typing import TYPE_CHECKING

from core.tasks.eviction import cleanup_evicted_events, evict_if_needed
from core.tasks.task_registry_cache import resolve_cached_task_locked
from core.tasks.task_state_merge import merge_task_state

if TYPE_CHECKING:
    import asyncio

    from core.tasks.protocols import TaskRegistryLifecycleView
    from core.tasks.task import Task

__all__ = (
    "prune_terminal_cache_entries",
    "resolve_incoming_task",
    "store_resolved_task",
    "update_cache_with_incoming_task",
)


def resolve_incoming_task(
    registry: TaskRegistryLifecycleView, incoming: Task, now: float
) -> tuple[Task, bool]:
    cached = resolve_cached_task_locked(registry, incoming.task_id, now=now)
    resolved = merge_task_state(cached=cached, incoming=incoming)
    if cached is not None and resolved is cached:
        return resolved, False
    if resolved.status.is_terminal() and not resolved.execution_timeout_pending:
        resolved, _ = resolved.without_reply_queue()
    return resolved, True


def store_resolved_task(registry: TaskRegistryLifecycleView, task: Task, now: float) -> None:
    if task.status.is_terminal():
        registry.tasks.pop(task.task_id, None)
        registry.terminal_cache[task.task_id] = (task, now)
    else:
        registry.terminal_cache.pop(task.task_id, None)
        registry.tasks[task.task_id] = task


async def update_cache_with_incoming_task(
    registry: TaskRegistryLifecycleView,
    incoming: Task,
    *,
    ensure_completion_event_fn: Callable[[str, bool], Coroutine[None, None, asyncio.Event]],
    admitted_generation: int | None = None,
) -> Task | None:
    now = time.monotonic()
    evicted_ids: list[str] = []
    async with registry.tasks_lock:
        if (
            admitted_generation is not None
            and registry.cache_purge_generation() != admitted_generation
        ):
            return None
        if admitted_generation is not None:
            current = resolve_cached_task_locked(registry, incoming.task_id, now=now)
            if current is not None and (
                current.status.is_terminal() or current.cancellation_requested_at_ms is not None
            ):
                return current
        resolved, changed = resolve_incoming_task(registry, incoming, now)
        if changed:
            store_resolved_task(registry, resolved, now)
            if not resolved.status.is_terminal():
                evicted_ids = evict_if_needed(registry)
    if evicted_ids:
        await cleanup_evicted_events(registry, evicted_ids)
    if resolved.status.is_terminal():
        await ensure_completion_event_fn(resolved.task_id, True)
    return resolved


def prune_terminal_cache_entries(
    registry: TaskRegistryLifecycleView,
    *,
    now: float,
    batch_size: int,
) -> list[str]:
    if not registry.terminal_cache:
        return []
    removed_ids: list[str] = []
    candidate_task_ids = tuple(registry.terminal_cache.keys())
    for task_id in candidate_task_ids[: batch_size * 2]:
        entry = registry.terminal_cache.get(task_id)
        if entry is None:
            continue
        task, cached_at = entry
        if task.execution_timeout_pending:
            continue
        if now - cached_at >= registry.terminal_cache_ttl:
            del registry.terminal_cache[task_id]
            removed_ids.append(task_id)
            if len(removed_ids) >= batch_size:
                break
    return removed_ids
