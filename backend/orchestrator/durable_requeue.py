"""SoAI - Orchestrator durable task requeue persistence [backend/orchestrator/durable_requeue.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.database.operation_status import DatabaseOperationStatusValue
from core.database.write_acceptance import completed_write_outcome
from core.errors.exception_logging import log_exception
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.state.errors import DatabaseTimeoutError
from core.studio.execution_policy import resolve_task_image_execution
from core.tasks.orchestration_authority import is_current_routing_binding
from core.tasks.task_lock_control import load_task_with_drop_control, task_lock_control
from core.timing.epoch import epoch_ms
from orchestrator.requeue_preparation import is_requeue_blocked_by_delivery

if TYPE_CHECKING:
    from core.logging.protocols import LoggerProtocol
    from core.orchestrator.protocols_queue import OrchestratorQueueProtocol
    from core.tasks.protocols import TaskRegistryProtocol
    from core.tasks.task import Task
    from orchestrator.internal_protocols import OrchestratorTaskOutcomesProtocol

__all__ = (
    "durably_requeue_or_release_after_plugin_purge",
    "durably_requeue_task",
)


async def durably_requeue_task(
    queue: OrchestratorQueueProtocol,
    task_registry: TaskRegistryProtocol,
    task: Task,
    *,
    logger: LoggerProtocol,
    operation: str,
    notify_wakeup: bool = True,
    available_at_ms: int | None = None,
    status_message: str | None = None,
    failure_message: str = "Failed to durably requeue orchestrated task.",
) -> bool:
    resolved_available_at_ms = epoch_ms() if available_at_ms is None else available_at_ms
    try:
        async with task_lock_control(task_registry, task.task_id) as lock_control:
            current = await load_task_with_drop_control(task_registry, lock_control, task.task_id)
            if current is None:
                return False
            if (
                current.status.is_terminal()
                or current.status != task.status
                or not is_current_routing_binding(task, current)
            ):
                return False
            if (
                current.execution_timeout_pending
                or await queue.is_task_cancelled(current)
                or is_requeue_blocked_by_delivery(current.require_orchestration_context())
            ):
                return False
            requeued = await uncancel_then_cleanup(
                _durably_requeue_under_task_lock(
                    queue,
                    task_registry,
                    current,
                    resolved_available_at_ms,
                    status_message,
                ),
                retain_resources_until_complete=True,
                propagate_cancellation=True,
            )
    except RECOVERABLE_EXCEPTIONS as exception:
        log_exception(
            logger,
            exception,
            message=failure_message,
            operation=operation,
            details={"task_id": task.task_id},
            level="warning",
        )
        return False
    if requeued and notify_wakeup:
        queue.notify_durable_queue_wakeup()
    return requeued


async def _durably_requeue_under_task_lock(
    queue: OrchestratorQueueProtocol,
    task_registry: TaskRegistryProtocol,
    task: Task,
    available_at_ms: int,
    status_message: str | None,
) -> bool:
    execution = resolve_task_image_execution(task)
    write_operation = (
        task_registry.database_tasks.requeue_orchestrated_inference_task(
            task.task_id,
            available_at_ms=available_at_ms,
            status_message=status_message,
            expected_image_execution=execution.to_dict(),
        )
        if execution is not None
        else task_registry.database_tasks.requeue_orchestrated_inference_task(
            task.task_id, available_at_ms=available_at_ms, status_message=status_message
        )
    )
    write = create_ephemeral_task(
        write_operation,
        name="orchestrator.durable_requeue.database_write",
        log_exceptions=False,
    )
    try:
        requeued = await write
    except DatabaseTimeoutError:
        outcome = await completed_write_outcome(write, task_registry.database_operation_status)
        if outcome is not DatabaseOperationStatusValue.COMMITTED:
            raise
        requeued = await task_registry.database_tasks.is_orchestrator_queue_item_ready(task.task_id)
    if requeued:
        await task_registry.get(task.task_id, force_refresh=True)
        await queue.tracking.forget_task(task.task_id, expected_task=task)
    return requeued


async def durably_requeue_or_release_after_plugin_purge(
    queue: OrchestratorQueueProtocol,
    task_registry: TaskRegistryProtocol,
    task: Task,
    *,
    outcomes: OrchestratorTaskOutcomesProtocol,
    logger: LoggerProtocol,
    operation: str,
    allow_failover: bool,
    available_at_ms: int,
) -> bool:
    if task.status.is_terminal():
        await queue.tracking.forget_task(task.task_id, expected_task=task)
        return False
    requeued = await durably_requeue_task(
        queue,
        task_registry,
        task,
        logger=logger,
        operation=operation,
        notify_wakeup=False,
        available_at_ms=available_at_ms,
        failure_message="Plugin queue purge failed to durably requeue task.",
    )
    if requeued:
        return True
    try:
        async with task_lock_control(task_registry, task.task_id) as lock_control:
            current = await load_task_with_drop_control(task_registry, lock_control, task.task_id)
            if (
                current is None
                or current.status.is_terminal()
                or current.status != task.status
                or not is_current_routing_binding(task, current)
            ):
                return False
            if (
                current.execution_timeout_pending
                or await queue.is_task_cancelled(current)
                or is_requeue_blocked_by_delivery(current.require_orchestration_context())
            ):
                return False
            released = await uncancel_then_cleanup(
                _release_purged_task_lease(queue, task_registry, current, available_at_ms),
                retain_resources_until_complete=True,
                propagate_cancellation=True,
            )
    except RECOVERABLE_EXCEPTIONS as exception:
        log_exception(
            logger,
            exception,
            message="Plugin queue purge failed to release durable lease for task.",
            operation=operation,
            details={"task_id": task.task_id},
            level="warning",
        )
        released = False
    if released:
        return True
    await outcomes.fail_task(
        task=task,
        reason="Plugin purge could not requeue task (durable requeue and lease release failed).",
        allow_failover=allow_failover,
    )
    return False


async def _release_purged_task_lease(
    queue: OrchestratorQueueProtocol,
    task_registry: TaskRegistryProtocol,
    task: Task,
    available_at_ms: int,
) -> bool:
    try:
        execution = resolve_task_image_execution(task)
        if execution is not None:
            released = await task_registry.database_tasks.release_orchestrator_queue_item_lease(
                task.task_id,
                available_at_ms=available_at_ms,
                expected_image_execution=execution.to_dict(),
            )
        else:
            released = await task_registry.database_tasks.release_orchestrator_queue_item_lease(
                task.task_id, available_at_ms=available_at_ms
            )
    finally:
        await queue.tracking.forget_task(task.task_id, expected_task=task)
    return released
