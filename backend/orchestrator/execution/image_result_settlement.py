"""SoAI - Owned image result deadline and terminal settlement [backend/orchestrator/execution/image_result_settlement.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import time

from core.concurrency.cancellation import CancellationToken
from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.errors.exceptions import DatabaseError, StateError
from core.errors.public_projection import project_public_error
from core.studio.execution_policy import resolve_task_image_execution
from core.tasks.enums import TaskStatus
from core.tasks.execution_budget import ExecutionBudget
from core.tasks.execution_timeout_claim import claim_execution_timeout
from core.tasks.orchestration_authority import is_current_routing_binding
from core.tasks.task import Task
from core.timing.constants import RESPONSIVE_TIMEOUT_SEC
from orchestrator.execution.execution_phase_timeouts import (
    ExecutionPhase,
    execution_phase_timeout_error,
)
from orchestrator.execution.failure_classification import classify_execution_failure
from orchestrator.execution.image_invocation_dependencies import ImageInvocationDependencies
from orchestrator.execution.image_result_checkpoints import reload_image_settlement_owner
from orchestrator.execution.image_result_dependencies import (
    ImageResultDependencies,
    ImageResultSettlement,
)
from orchestrator.execution.invocation_outcome import StudioInvocationResult

__all__ = ("await_image_result_settlement", "settle_image_result", "cancel_image_result_processing")


async def await_image_result_settlement(
    deps: ImageResultDependencies,
    task: Task,
    processing: asyncio.Task[ImageResultSettlement],
    budget: ExecutionBudget,
    cancellation: CancellationToken,
) -> ImageResultSettlement:
    started = time.monotonic()
    done, _pending = await asyncio.wait((processing,), timeout=budget.deadline.remaining_seconds())
    if done:
        return processing.result()
    cancellation.cancel("Image operation deadline expired.")
    current = await reload_image_settlement_owner(deps, task)
    if current is None:
        raise asyncio.CancelledError()
    failure = execution_phase_timeout_error(
        budget,
        ExecutionPhase.RESPONSE,
        wait_started_monotonic=started,
        limit_seconds=max(0.0, budget.deadline.deadline_monotonic - started),
    )
    public_error = project_public_error(failure)
    if public_error is None:
        raise StateError("Image timeout settlement requires its public failure guidance.")
    if not await claim_execution_timeout(deps.registry, task.task_id, public_error):
        raise asyncio.CancelledError()
    raise failure


async def settle_image_result(
    deps: ImageInvocationDependencies,
    settlement: ImageResultSettlement,
    budget: ExecutionBudget,
) -> tuple[Task, bool | StudioInvocationResult]:
    task = settlement.task
    if task.status.is_terminal():
        context = task.orchestration_context
        if context is not None and context.execution_timeout_claim is not None:
            await deps.outcomes.fail_task(
                task, context.execution_timeout_claim.public_error.message, allow_failover=False
            )
        return task, False
    if settlement.cancelled:
        await deps.outcomes.cancel_task(task, "Cancelled")
        return task, False
    execution = resolve_task_image_execution(task)
    counted = execution is not None and execution.archived_outputs is not None
    if settlement.failure is not None:
        if counted and isinstance(settlement.failure, DatabaseError):
            return task, StudioInvocationResult(task, settlement.failure)
        failure = classify_execution_failure(
            task.task_id, settlement.failure, budget.budget_seconds
        )
        await deps.outcomes.fail_task(
            task,
            failure.user_message,
            allow_failover=False,
            error_type=failure.error_type,
            public_error=project_public_error(settlement.failure),
        )
        return task, False
    if counted:
        return task, StudioInvocationResult(task)
    await deps.outcomes.succeed_task(task, result=settlement.public_result)
    current = await reload_image_settlement_owner(deps.results, task)
    return current or task, current is not None and current.status is TaskStatus.COMPLETED


async def cancel_image_result_processing(
    deps: ImageInvocationDependencies,
    task: Task,
    processing: asyncio.Task[ImageResultSettlement] | None,
    cancellation: CancellationToken,
) -> None:
    cancellation.cancel("Image execution cancelled.")
    if processing is not None and not processing.done():
        await uncancel_then_cleanup(asyncio.wait((processing,), timeout=RESPONSIVE_TIMEOUT_SEC))
    execution = resolve_task_image_execution(task)
    granted = execution is not None and execution.attempt_token is not None
    current = (
        await uncancel_then_cleanup(reload_image_settlement_owner(deps.results, task))
        if granted
        else await uncancel_then_cleanup(deps.results.registry.get(task.task_id))
    )
    if current is None or not (granted or is_current_routing_binding(task, current)):
        return
    if current.execution_timeout_pending:
        claim = current.require_orchestration_context().execution_timeout_claim
        if claim is not None:
            await uncancel_then_cleanup(
                deps.outcomes.fail_task(current, claim.public_error.message, allow_failover=False)
            )
    elif not current.status.is_terminal():
        await uncancel_then_cleanup(deps.outcomes.cancel_task(current, "Cancelled"))
