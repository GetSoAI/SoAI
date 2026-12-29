"""SoAI - Orchestrator requeue ownership release [backend/orchestrator/requeue_ownership.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.orchestrator.protocols_queue import QueueCycleType
from core.tasks.orchestration_authority import is_current_routing_binding
from core.tasks.task_lock_control import load_task_with_drop_control, task_lock_control
from orchestrator.prompt_slot_lifecycle import release_prompt_slot_and_update_cache

if TYPE_CHECKING:
    from core.orchestrator.protocols_queue import OrchestratorQueueProtocol
    from core.tasks.protocols import TaskRegistryProtocol
    from core.tasks.task import Task

__all__ = (
    "close_task_queue_cycles",
    "release_task_execution_ownership",
)


async def close_task_queue_cycles(
    queue: OrchestratorQueueProtocol,
    task: Task,
    *,
    close_priority_cycle: bool,
    close_plugin_cycle: bool,
) -> None:
    if close_priority_cycle:
        await queue.cycles.close_cycle(task, QueueCycleType.PRIORITY, for_requeue=True)
    if close_plugin_cycle:
        await queue.cycles.close_cycle(task, QueueCycleType.PLUGIN, for_requeue=True)


async def release_task_execution_ownership(
    queue: OrchestratorQueueProtocol,
    task_registry: TaskRegistryProtocol,
    task: Task,
    *,
    close_priority_cycle: bool,
    close_plugin_cycle: bool,
) -> Task:
    async with task_lock_control(task_registry, task.task_id) as lock_control:
        current = await load_task_with_drop_control(task_registry, lock_control, task.task_id)
        if current is None or not is_current_routing_binding(task, current):
            return task
        if current.status != task.status:
            return task
        return await uncancel_then_cleanup(
            _release_task_execution_ownership_under_lock(
                queue,
                task_registry,
                current,
                close_priority_cycle=close_priority_cycle,
                close_plugin_cycle=close_plugin_cycle,
            ),
            retain_resources_until_complete=True,
            propagate_cancellation=True,
        )


async def _release_task_execution_ownership_under_lock(
    queue: OrchestratorQueueProtocol,
    task_registry: TaskRegistryProtocol,
    task: Task,
    *,
    close_priority_cycle: bool,
    close_plugin_cycle: bool,
) -> Task:
    await close_task_queue_cycles(
        queue,
        task,
        close_priority_cycle=close_priority_cycle,
        close_plugin_cycle=close_plugin_cycle,
    )
    return await release_prompt_slot_and_update_cache(queue.priority, task_registry, task)
