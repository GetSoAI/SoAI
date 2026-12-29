"""SoAI - Orchestrator requeue attempt lifecycle [backend/orchestrator/requeue_attempts.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.errors.exception_logging import log_exception
from core.errors.exceptions import StateError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.tasks.enums import TaskStatus
from core.tasks.errors import TASK_STATE_PERSISTENCE_FAILED_MESSAGE
from core.tasks.orchestration_authority import is_current_routing_binding
from core.tasks.orchestration_persistence import persist_orchestration_snapshot_under_lock
from core.tasks.status_transitions import update_status_under_task_lock
from core.tasks.task import Task
from core.tasks.task_lock_control import load_task_with_drop_control, task_lock_control
from orchestrator.durable_requeue import durably_requeue_task
from orchestrator.prompt_slot_lifecycle import release_prompt_slot_and_update_cache
from orchestrator.requeue_ownership import (
    close_task_queue_cycles,
    release_task_execution_ownership,
)
from orchestrator.requeue_preparation import (
    REQUEUE_BLOCKED_BY_DELIVERY_MESSAGE,
    RequeueAttemptResult,
    is_requeue_blocked_by_delivery,
    prepare_task_for_requeue,
    resolve_current_requeue_task,
)

if TYPE_CHECKING:
    from core.logging.protocols import LoggerProtocol
    from core.orchestrator.protocols_queue import OrchestratorQueueProtocol
    from core.tasks.protocols import TaskRegistryProtocol
    from orchestrator.internal_protocols import OrchestratorTaskOutcomesProtocol

__all__ = (
    "RequeueAttemptSpec",
    "build_scheduler_requeue_attempt_spec",
    "execute_requeue_attempt",
)

OPERATION_PERSIST_REQUEUE_STATE = "orchestrator.requeue.persist_state"


@dataclass(frozen=True, slots=True)
class RequeueAttemptSpec:
    logger: LoggerProtocol
    operation: str
    close_priority_cycle: bool
    close_plugin_cycle: bool
    prepare_task: bool = False
    clear_parameter_snapshot: bool = False
    fail_on_failure: bool = False


def build_scheduler_requeue_attempt_spec(
    *,
    logger: LoggerProtocol,
    operation: str,
) -> RequeueAttemptSpec:
    return RequeueAttemptSpec(
        logger=logger,
        operation=operation,
        close_priority_cycle=True,
        close_plugin_cycle=True,
        prepare_task=True,
        fail_on_failure=True,
    )


async def execute_requeue_attempt(
    queue: OrchestratorQueueProtocol,
    task_registry: TaskRegistryProtocol,
    task: Task,
    *,
    spec: RequeueAttemptSpec,
    outcomes: OrchestratorTaskOutcomesProtocol | None = None,
) -> RequeueAttemptResult:
    resolution = await resolve_current_requeue_task(task_registry, task)
    if resolution.rejection is not None:
        return resolution.rejection
    task = resolution.task
    prepared_task = (
        prepare_task_for_requeue(
            task,
            clear_parameter_snapshot=spec.clear_parameter_snapshot,
        )
        if spec.prepare_task
        else task
    )
    result = await _persist_and_enqueue_requeue(
        queue,
        task_registry,
        prepared_task,
        expected_task=task,
        spec=spec,
    )
    if (
        result.requeued
        or result.superseded
        or not spec.fail_on_failure
        or result.task.status.is_terminal()
    ):
        return result
    if outcomes is None:
        raise StateError("Requeue attempt failure handling requires outcomes.")
    task_for_failure = result.task
    if result.blocked_by_delivery:
        task_for_failure = await release_task_execution_ownership(
            queue,
            task_registry,
            task_for_failure,
            close_priority_cycle=spec.close_priority_cycle,
            close_plugin_cycle=spec.close_plugin_cycle,
        )
        result = RequeueAttemptResult(
            task=task_for_failure,
            requeued=False,
            blocked_by_delivery=True,
        )
    failure_message = (
        REQUEUE_BLOCKED_BY_DELIVERY_MESSAGE
        if result.blocked_by_delivery
        else TASK_STATE_PERSISTENCE_FAILED_MESSAGE
    )
    await outcomes.fail_task(task_for_failure, failure_message, allow_failover=False)
    return result


async def _persist_and_enqueue_requeue(
    queue: OrchestratorQueueProtocol,
    task_registry: TaskRegistryProtocol,
    task: Task,
    *,
    expected_task: Task,
    spec: RequeueAttemptSpec,
) -> RequeueAttemptResult:
    context = task.orchestration_context
    if context is not None and is_requeue_blocked_by_delivery(context):
        return RequeueAttemptResult(task=task, requeued=False, blocked_by_delivery=True)
    task, enqueue_ready = await _persist_task_for_requeue(
        queue,
        task_registry,
        task,
        expected_task=expected_task,
        spec=spec,
    )
    if not enqueue_ready:
        current = await task_registry.get(task.task_id)
        superseded = (
            current is None
            or not is_current_routing_binding(expected_task, current)
            or current.status.is_terminal()
            or await queue.is_task_cancelled(current)
        )
        return RequeueAttemptResult(
            task=task, requeued=False, blocked_by_delivery=False, superseded=superseded
        )
    requeued = await durably_requeue_task(
        queue,
        task_registry,
        task,
        logger=spec.logger,
        operation=spec.operation,
    )
    current = await task_registry.get(task.task_id)
    superseded = (
        current is None
        or not is_current_routing_binding(task, current)
        or current.status.is_terminal()
        or await queue.is_task_cancelled(current)
    )
    return RequeueAttemptResult(
        task=task, requeued=requeued, blocked_by_delivery=False, superseded=superseded
    )


async def _persist_task_for_requeue(
    queue: OrchestratorQueueProtocol,
    task_registry: TaskRegistryProtocol,
    task: Task,
    *,
    expected_task: Task,
    spec: RequeueAttemptSpec,
) -> tuple[Task, bool]:
    async with task_lock_control(task_registry, task.task_id) as lock_control:
        current = await load_task_with_drop_control(task_registry, lock_control, task.task_id)
        if current is None:
            return (task, False)
        if (
            current.status.is_terminal()
            or current.status != expected_task.status
            or not is_current_routing_binding(expected_task, current)
            or current.execution_timeout_pending
            or await queue.is_task_cancelled(current)
        ):
            return (task, False)
        context = current.require_orchestration_context()
        if is_requeue_blocked_by_delivery(context):
            return (current, False)
        prepared = task.require_orchestration_context()
        parameter_context = prepared if spec.clear_parameter_snapshot else context
        task = current.with_orchestration_context(
            replace(
                context,
                is_requeued=prepared.is_requeued,
                parameter_snapshot=parameter_context.parameter_snapshot,
                startup_params=parameter_context.startup_params,
                inference_params=parameter_context.inference_params,
                parameter_version=parameter_context.parameter_version,
                startup_param_fingerprint=parameter_context.startup_param_fingerprint,
                execution_generation=parameter_context.execution_generation,
            )
        )
        return await uncancel_then_cleanup(
            _persist_locked_requeue(queue, task_registry, task, spec),
            retain_resources_until_complete=True,
            propagate_cancellation=True,
        )


async def _persist_locked_requeue(
    queue: OrchestratorQueueProtocol,
    task_registry: TaskRegistryProtocol,
    task: Task,
    spec: RequeueAttemptSpec,
) -> tuple[Task, bool]:
    await close_task_queue_cycles(
        queue,
        task,
        close_priority_cycle=spec.close_priority_cycle,
        close_plugin_cycle=spec.close_plugin_cycle,
    )
    try:
        success = await persist_orchestration_snapshot_under_lock(
            task_registry, task, reject_cancelled=True
        )
    except RECOVERABLE_EXCEPTIONS as exception:
        log_exception(
            spec.logger,
            exception,
            message="Failed to persist requeue state.",
            operation=OPERATION_PERSIST_REQUEUE_STATE,
        )
        return (task, False)
    if not success:
        current = await task_registry.get(task.task_id, force_refresh=True)
        return (current or task, False)
    await task_registry.update_task_cache(task)
    updated = await update_status_under_task_lock(task_registry, task.task_id, TaskStatus.QUEUED)
    if updated is None:
        refreshed = await task_registry.get(task.task_id, force_refresh=True)
        return (refreshed or task, False)
    updated = await release_prompt_slot_and_update_cache(queue.priority, task_registry, updated)
    return (updated, not updated.status.is_terminal())
