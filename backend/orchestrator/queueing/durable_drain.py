"""SoAI - Durable queue drain loop for orchestrated inference [backend/orchestrator/queueing/durable_drain.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable

from core.concurrency.cancellation_cleanup import cancellation_cleanup
from core.concurrency.deadlines import deadline_after
from core.database.task_requests import (
    DurableQueueClaim,
    DurableQueueRejection,
    durable_queue_claim_scheduling_key,
)
from core.errors.error_types import ErrorType
from core.errors.exception_logging import log_exception
from core.errors.exceptions import ServiceUnavailableError, StateError
from core.errors.payload import ErrorPublicPayload
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.logging.trace import get_logger
from core.orchestrator.queue_decisions import QueueDecision, QueueDecisionType
from core.orchestrator.request_priority import RequestPriority
from core.studio.execution_policy import resolve_task_image_execution
from core.studio.operation_deadline import IMAGE_OPERATION_EXPIRED_MESSAGE
from core.studio.rejected_record import IMAGE_RECORD_REJECTION_MESSAGE
from core.tasks.enums import TaskStatus
from core.tasks.failure_events import send_error_event
from core.tasks.finalization import finalize
from core.tasks.finalization_notifications import publish_terminal_notifications
from core.tasks.orchestration_authority import is_current_routing_binding
from core.tasks.task import Task
from core.timing.epoch import epoch_ms
from orchestrator.queueing.durable_replay import restore_durable_inference_event
from orchestrator.queueing.internal_protocols import QueueServiceView

__all__ = ("durable_queue_drain_loop",)

LOGGER_NAME = "SoAI.orchestrator.queueing.durable_drain"
OPERATION_ORCHESTRATOR_DURABLE_QUEUE_DRAIN_LOOP = "orchestrator.durable_queue.drain_loop"
OPERATION_ORCHESTRATOR_DURABLE_QUEUE_ENQUEUE_CLAIMED_TASK = (
    "orchestrator.durable_queue.enqueue_claimed_task"
)
OPERATION_ORCHESTRATOR_DURABLE_QUEUE_REPLAY = "orchestrator.durable_queue.replay"
DURABLE_QUEUE_CANCEL_REASON = "Task was cancelled while queued."


OPERATION_ORCHESTRATOR_DURABLE_QUEUE_REJECTED_RECORD_NOTIFICATION = (
    "orchestrator.durable_queue.rejected_record_notification"
)


async def durable_queue_drain_loop(
    queue: QueueServiceView, decision_handler: Callable[[QueueDecision], Awaitable[None]]
) -> None:
    logger = get_logger(LOGGER_NAME)
    config = queue.config
    lease_ttl_ms = int(config.durable_queue_lease_ttl_sec * 1000.0)
    wake_timeout = float(config.durable_queue_recovery_sweep_sec)
    prefetch_window = int(config.plugin_prefetch_window_default)
    database_tasks = queue.task_registry.database_tasks
    next_sweep = deadline_after(0.0)
    while not queue.shutdown_event.is_set():
        try:
            lease_owner = f"orchestrator:{uuid.uuid4().hex}"
            sweep_ready = next_sweep.expired()
            recovery = await database_tasks.recover_expired_orchestrator_queue_items(
                now_ms=epoch_ms(), sweep_ready=sweep_ready
            )
            if sweep_ready:
                next_sweep = deadline_after(wake_timeout)
            await _publish_rejected_queue_records(queue, recovery.rejected, decision_handler)
            priority_counts = await queue.get_prefetched_priority_counts()
            parallel_plugins = queue.routing_config.max_concurrent_plugins
            claimed_items: list[DurableQueueClaim] = []
            for request_priority in RequestPriority:
                claim_limit, represented, reserved = recovery.claim_window(
                    request_priority, priority_counts, prefetch_window, parallel_plugins
                )
                if claim_limit <= 0:
                    continue
                claim_result = await database_tasks.claim_orchestrator_queue_items(
                    now_ms=epoch_ms(),
                    lease_owner=lease_owner,
                    lease_ttl_ms=lease_ttl_ms,
                    limit=claim_limit,
                    request_priority=request_priority,
                    represented_plugins=represented,
                    unrepresented_only=reserved,
                )
                await _publish_rejected_queue_records(
                    queue, claim_result.rejected, decision_handler
                )
                claimed_items.extend(claim_result.claims)
            if claimed_items:
                claimed_items.sort(key=durable_queue_claim_scheduling_key)
                ordered_task_ids = [claim.task_id for claim in claimed_items]
                await _enqueue_claimed_tasks(queue, ordered_task_ids, lease_owner=lease_owner)
            else:
                await _await_durable_wakeup(queue, next_sweep.remaining_seconds())
        except asyncio.CancelledError:
            break
        except RECOVERABLE_EXCEPTIONS as exception:
            log_exception(
                logger,
                exception,
                message="Durable queue drain pass failed.",
                operation=OPERATION_ORCHESTRATOR_DURABLE_QUEUE_DRAIN_LOOP,
                level="warning",
            )
            await asyncio.sleep(wake_timeout)


async def _publish_rejected_queue_records(
    queue: QueueServiceView,
    rejected_records: tuple[DurableQueueRejection, ...],
    decision_handler: Callable[[QueueDecision], Awaitable[None]],
) -> None:
    for receipt in rejected_records:
        try:
            cached = await queue.task_registry.get(receipt.task_id)
            task = await queue.task_registry.get(receipt.task_id, force_refresh=True)
            if task is None:
                raise StateError("Committed image rejection lost its retained task record.")
            await queue.task_registry.update_task_cache(task)
            reply_queue = cached.reply_queue if cached is not None else task.reply_queue
            message = task.public_error_message or (
                IMAGE_OPERATION_EXPIRED_MESSAGE
                if receipt.deadline_expired
                else IMAGE_RECORD_REJECTION_MESSAGE
            )
            try:
                await publish_terminal_notifications(
                    queue.task_registry,
                    task,
                    old_status=TaskStatus(receipt.previous_status),
                    final_message=message,
                    reply_queue=None,
                    emit_reply_completion_event=False,
                )
                await send_error_event(
                    reply_queue,
                    message,
                    public_error=ErrorPublicPayload(
                        code=(
                            ErrorType.TIMEOUT_ERROR
                            if receipt.deadline_expired
                            else ErrorType.SERVER_ERROR
                        ).value,
                        message=message,
                        http_status=504 if receipt.deadline_expired else 503,
                    ),
                )
            finally:
                if receipt.deadline_expired:
                    await decision_handler(
                        QueueDecision(QueueDecisionType.SETTLE_EXPIRED_IMAGE, task=task)
                    )
        except RECOVERABLE_EXCEPTIONS as exception:
            log_exception(
                get_logger(LOGGER_NAME),
                exception,
                message="Committed image rejection notification could not complete.",
                operation=OPERATION_ORCHESTRATOR_DURABLE_QUEUE_REJECTED_RECORD_NOTIFICATION,
                details={"task_id": receipt.task_id},
                level="warning",
            )


async def _await_durable_wakeup(queue: QueueServiceView, wake_timeout: float) -> None:
    try:
        await asyncio.wait_for(queue.durable_queue_wakeup.wait(), timeout=wake_timeout)
    except TimeoutError:
        return
    finally:
        queue.clear_durable_queue_wakeup()


async def _enqueue_claimed_tasks(
    queue: QueueServiceView,
    claimed_task_ids: list[str],
    *,
    lease_owner: str,
) -> None:
    registry = queue.task_registry
    database_tasks = registry.database_tasks
    next_index = 0
    try:
        for _ in range(3):
            remaining = claimed_task_ids[next_index:]
            if not remaining:
                return
            loaded_tasks, generation = await registry.get_many(tuple(remaining), force_refresh=True)
            loaded_tasks_by_id = {task.task_id: task for task in loaded_tasks}
            for task_id in remaining:
                if registry.cache_purge_generation() != generation:
                    break
                task = loaded_tasks_by_id.get(task_id)
                if task is not None:
                    await _enqueue_claimed_task(
                        queue, task, lease_owner=lease_owner, admitted_generation=generation
                    )
                else:
                    get_logger(LOGGER_NAME).warning(
                        "Durable queue item references missing task [%s]. Finalizing queue item as failed.",
                        task_id,
                    )
                    await database_tasks.finalize_orchestrator_queue_item(task_id, "failed")
                    await queue.tracking.forget_task(task_id)
                next_index += 1
            if next_index == len(claimed_task_ids):
                return
        raise ServiceUnavailableError("Durable task claims changed during prefetch.")
    finally:
        if next_index < len(claimed_task_ids):
            await cancellation_cleanup(
                _release_unprocessed_claims(queue, claimed_task_ids[next_index:], lease_owner),
                retain_resources_until_complete=True,
            )


async def _release_unprocessed_claims(
    queue: QueueServiceView, task_ids: list[str], lease_owner: str
) -> None:
    available_at_ms = epoch_ms()
    for task_id in task_ids:
        await queue.task_registry.database_tasks.release_orchestrator_queue_item_lease(
            task_id, available_at_ms=available_at_ms, expected_lease_owner=lease_owner
        )


async def _enqueue_claimed_task(
    queue: QueueServiceView, task: Task, *, lease_owner: str, admitted_generation: int
) -> None:
    logger = get_logger(LOGGER_NAME)
    database_tasks = queue.task_registry.database_tasks
    task_id = task.task_id
    if task.status.is_terminal():
        await database_tasks.finalize_orchestrator_queue_item(task.task_id, task.status.value)
        await _cleanup_failed_claim(queue, task)
        return
    if await _cancel_claimed_task_if_requested(queue, task):
        return
    try:
        task = restore_durable_inference_event(task)
    except RECOVERABLE_EXCEPTIONS as exception:
        log_exception(
            logger,
            exception,
            message="Accepted task could not be replayed from durable orchestration state.",
            operation=OPERATION_ORCHESTRATOR_DURABLE_QUEUE_REPLAY,
            details={"task_id": task_id},
            level="error",
        )
        await finalize(
            queue.task_registry,
            task_id,
            TaskStatus.FAILED,
            error_code=503,
            error_message="Durable orchestration replay failed.",
            status_message="Durable orchestration replay failed.",
        )
        await _cleanup_failed_claim(queue, task)
        return
    if await queue.tracking.has_task_ownership(task):
        running = await database_tasks.mark_orchestrator_queue_item_running_if_leased(
            task.task_id,
            lease_owner=lease_owner,
        )
        if running:
            await queue.task_registry.update_task_cache(
                task, admitted_generation=admitted_generation
            )
        return
    try:
        marked = await database_tasks.mark_orchestrator_queue_item_prefetched_if_leased(
            task.task_id,
            lease_owner=lease_owner,
        )
        if not marked:
            await _cleanup_failed_claim(queue, task)
            return
        admitted = await queue.task_registry.update_task_cache(
            task, admitted_generation=admitted_generation
        )
        if (
            admitted is None
            or admitted.status.is_terminal()
            or not is_current_routing_binding(task, admitted)
        ):
            await _cleanup_failed_claim(queue, task)
            await _release_failed_claim(queue, task)
            return
        if (
            admitted.cancellation_requested_at_ms is not None
            and await _cancel_claimed_task_if_requested(queue, admitted)
        ):
            return
        await queue.tracking.register_indexed_active_task(admitted)
        await queue.priority.enqueue_task(admitted)
    except asyncio.CancelledError:
        await _cleanup_failed_claim(queue, task)
        await _release_failed_claim(queue, task)
        raise
    except ServiceUnavailableError:
        await _cleanup_failed_claim(queue, task)
        await _release_failed_claim(queue, task)
    except RECOVERABLE_EXCEPTIONS as exception:
        log_exception(
            logger,
            exception,
            message="Failed to move durable task into in-memory prefetch queue.",
            operation=OPERATION_ORCHESTRATOR_DURABLE_QUEUE_ENQUEUE_CLAIMED_TASK,
            details={"task_id": task.task_id},
            level="warning",
        )
        await _cleanup_failed_claim(queue, task)
        await _release_failed_claim(queue, task)


async def _release_failed_claim(queue: QueueServiceView, task: Task) -> None:
    execution = resolve_task_image_execution(task)
    await queue.task_registry.database_tasks.release_orchestrator_queue_item_lease(
        task.task_id,
        available_at_ms=epoch_ms(),
        expected_image_execution=execution.to_dict() if execution is not None else None,
    )


async def _cleanup_failed_claim(queue: QueueServiceView, task: Task) -> None:
    await queue.tracking.forget_task(task.task_id, expected_task=task)


async def _cancel_claimed_task_if_requested(queue: QueueServiceView, task: Task) -> bool:
    decision = await queue.cancel_if_cancelled(task, reason=DURABLE_QUEUE_CANCEL_REASON)
    if decision is None:
        return False
    reason = decision.reason or DURABLE_QUEUE_CANCEL_REASON
    await finalize(
        queue.task_registry,
        task.task_id,
        TaskStatus.CANCELLED,
        error_message=reason,
        status_message=reason,
    )
    await _cleanup_failed_claim(queue, task)
    return True
