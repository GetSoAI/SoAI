"""SoAI - Reconciliation of unusable accepted image deadlines [backend/orchestrator/image_deadline_settlement.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.error_types import ErrorType
from core.errors.exceptions import SoAIError, SoAITimeoutError, StateError, ValidationError
from core.errors.public_projection import project_public_error
from core.studio.execution_policy import resolve_task_image_budget, resolve_task_image_execution
from core.studio.operation_deadline import IMAGE_OPERATION_EXPIRED_MESSAGE
from core.studio.operation_policy import image_execution_replay_expired
from core.tasks.task import Task
from orchestrator.internal_protocols import OrchestratorTaskOutcomesProtocol

__all__ = ("settle_unusable_image_deadline",)


async def settle_unusable_image_deadline(
    outcomes: OrchestratorTaskOutcomesProtocol, task: Task, *, now_ms: int
) -> bool:
    failure: SoAIError
    try:
        budget = resolve_task_image_budget(task, now_ms=now_ms)
    except (ValidationError, StateError) as exception:
        failure = StateError("The accepted image deadline could not be verified.", cause=exception)
        failure.public_message = "The image operation's recorded time could not be verified. Check the system clock and review the operation before submitting new work."
        failure_type = ErrorType.CONFLICT
    else:
        if budget is None or budget.deadline.remaining_seconds() > 0:
            return False
        execution = resolve_task_image_execution(task)
        if execution is not None and not image_execution_replay_expired(execution, now_ms=now_ms):
            return False
        failure = SoAITimeoutError("The accepted image operation expired before dispatch.")
        failure.public_message = IMAGE_OPERATION_EXPIRED_MESSAGE
        failure_type = ErrorType.TIMEOUT_ERROR
    if task.cancellation_requested_at_ms is not None:
        await outcomes.cancel_task(task, "Cancelled")
    else:
        await outcomes.fail_task(
            task,
            failure.public_message,
            allow_failover=False,
            error_type=failure_type,
            public_error=project_public_error(failure),
        )
    return True
