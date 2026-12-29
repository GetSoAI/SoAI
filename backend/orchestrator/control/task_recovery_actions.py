"""SoAI - Shared orchestrated task recovery actions [backend/orchestrator/control/task_recovery_actions.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.error_types import ErrorType
from core.errors.payload import ErrorPublicPayload
from core.errors.status_mapping import error_type_to_status_code
from core.logging.protocols import LoggerProtocol
from core.studio.execution_policy import resolve_task_image_execution
from core.studio.image_execution import ImageExecutionSafety
from core.tasks.enums import TaskStatus
from core.tasks.task import Task
from orchestrator.control.task_recovery_dependencies import (
    OrchestratedTaskRecoveryDependencies,
)
from orchestrator.control.task_recovery_resolver import OrchestratedTaskRecoveryResolver
from orchestrator.durable_requeue import durably_requeue_task

__all__ = (
    "durably_requeue_and_refresh_task",
    "recover_cancelled_task_without_context",
    "recover_failed_task_without_context",
    "recover_interrupted_studio_output",
)


async def recover_interrupted_studio_output(
    deps: OrchestratedTaskRecoveryDependencies, task: Task
) -> bool:
    context = task.orchestration_context
    execution = context.image_execution if context is not None else None
    if (
        task.cancellation_requested_at_ms is not None
        or execution is None
        or execution.archived_outputs is None
        or execution.safety is not ImageExecutionSafety.MAY_HAVE_EXECUTED
    ):
        return False
    resolve_task_image_execution(task)
    message = (
        "Image generation was interrupted. Review the saved outputs before submitting new work."
    )
    await deps.outcomes.fail_task(
        task,
        message,
        allow_failover=False,
        error_type=ErrorType.SERVICE_UNAVAILABLE,
        public_error=ErrorPublicPayload(
            code=ErrorType.SERVICE_UNAVAILABLE.value,
            message=message,
            details={"reason": "image_execution_interrupted"},
        ),
    )
    return True


async def recover_cancelled_task_without_context(
    deps: OrchestratedTaskRecoveryDependencies,
    resolver: OrchestratedTaskRecoveryResolver,
    task: Task,
    reason: str,
) -> bool:
    resolved_task, has_live_ownership = await resolver.resolve_unowned_tracked_task(task)
    if has_live_ownership:
        return False
    if resolved_task is None:
        await resolver.finalize_without_context(
            task,
            TaskStatus.CANCELLED,
            error_message=reason,
            status_message=reason,
        )
        return True
    await deps.outcomes.cancel_task(resolved_task, reason)
    return True


async def recover_failed_task_without_context(
    deps: OrchestratedTaskRecoveryDependencies,
    resolver: OrchestratedTaskRecoveryResolver,
    task: Task,
    *,
    error_message: str,
    status_message: str,
    error_type: ErrorType | None = None,
) -> bool:
    resolved_task, has_live_ownership = await resolver.resolve_unowned_tracked_task(task)
    if has_live_ownership:
        return False
    if resolved_task is None:
        await resolver.finalize_without_context(
            task,
            TaskStatus.FAILED,
            error_code=503 if error_type is None else error_type_to_status_code(error_type),
            error_type=None if error_type is None else error_type.value,
            error_message=error_message,
            status_message=status_message,
        )
        return True
    await deps.outcomes.fail_task(
        resolved_task,
        error_message,
        allow_failover=False,
        error_type=ErrorType.SERVER_ERROR if error_type is None else error_type,
    )
    return True


async def durably_requeue_and_refresh_task(
    deps: OrchestratedTaskRecoveryDependencies,
    task: Task,
    *,
    logger: LoggerProtocol,
    operation: str,
    status_message: str,
    failure_message: str,
) -> bool:
    requeued = await durably_requeue_task(
        deps.queue,
        deps.task_registry,
        task,
        logger=logger,
        operation=operation,
        status_message=status_message,
        failure_message=failure_message,
    )
    if not requeued:
        return False
    refreshed_task = await deps.task_registry.get(task.task_id, force_refresh=True)
    if refreshed_task is not None:
        await deps.task_registry.update_task_cache(refreshed_task)
    return True
