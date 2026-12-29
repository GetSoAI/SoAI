"""SoAI - Scheduler pending task registration [backend/orchestrator/queueing/pending_registration.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.errors.exceptions import ValidationError
from core.tasks.enums import TaskStatus
from core.tasks.orchestration_authority import is_current_routing_binding
from core.tasks.status_transitions import update_status_under_task_lock
from core.tasks.task import Task
from core.tasks.task_lock_control import load_task_with_drop_control, task_lock_control
from orchestrator.prompt_slot_lifecycle import release_prompt_slot_and_update_cache
from orchestrator.queueing.internal_protocols import QueueServiceView

__all__ = ("register_scheduler_pending_task",)


async def register_scheduler_pending_task(
    queue: QueueServiceView,
    task: Task,
    routing_key: str,
    *,
    plugin_name: str | None,
    insert_left: bool,
    refresh_before_transition: bool,
    index_task: bool,
    register_active: bool,
) -> Task:
    if refresh_before_transition:
        await queue.task_registry.get(task.task_id, force_refresh=True)
    async with task_lock_control(queue.task_registry, task.task_id) as lock_control:
        current = await load_task_with_drop_control(queue.task_registry, lock_control, task.task_id)
        if current is None:
            return task
        if (
            current.status.is_terminal()
            or current.status == TaskStatus.DEDUPED
            or current.status != task.status
            or not is_current_routing_binding(task, current)
            or await queue.is_task_cancelled(current)
        ):
            return current
        return await uncancel_then_cleanup(
            _register_pending_under_task_lock(
                queue,
                current,
                routing_key,
                plugin_name=plugin_name,
                insert_left=insert_left,
                index_task=index_task,
                register_active=register_active,
            ),
            retain_resources_until_complete=True,
            propagate_cancellation=True,
        )


async def _register_pending_under_task_lock(
    queue: QueueServiceView,
    task: Task,
    routing_key: str,
    *,
    plugin_name: str | None,
    insert_left: bool,
    index_task: bool,
    register_active: bool,
) -> Task:
    try:
        updated_task = await update_status_under_task_lock(
            queue.task_registry,
            task.task_id,
            TaskStatus.AWAITING_SCHEDULER,
            expected_task=task,
        )
    except ValidationError:
        refreshed_task = await queue.task_registry.get(task.task_id, force_refresh=True)
        if refreshed_task and refreshed_task.status == TaskStatus.DEDUPED:
            return refreshed_task
        raise
    if updated_task is None:
        refreshed_task = await queue.task_registry.get(task.task_id, force_refresh=True)
        if refreshed_task is not None:
            task = refreshed_task
        return await release_prompt_slot_and_update_cache(queue.priority, queue.task_registry, task)
    task = updated_task
    if index_task and register_active:
        await queue.tracking.register_indexed_active_task(task)
    elif index_task:
        await queue.tracking.index_task(task)
    elif register_active:
        await queue.tracking.register_active_task(task)
    await queue.tracking.register_pending_task(
        task,
        routing_key,
        plugin_name=plugin_name,
        insert_left=insert_left,
    )
    return await release_prompt_slot_and_update_cache(queue.priority, queue.task_registry, task)
