"""SoAI - Counted Studio output settlement after execution cleanup [backend/orchestrator/execution/studio_output_settlement.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from core.concurrency.cancellation import CancellationToken
from core.concurrency.deadlines import deadline_after
from core.errors.error_types import ErrorType
from core.errors.exception_logging import log_exception
from core.errors.exceptions import DatabaseError, SoAIError, StateError
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import project_public_error
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.logging.trace import get_logger
from core.studio.execution_policy import resolve_task_image_execution
from core.studio.image_execution import ImageExecutionRecord, ImageExecutionSafety
from core.studio.output_progress import can_continue_studio_output
from core.tasks.errors import TaskFinalizationPersistenceError
from core.tasks.orchestration_authority import is_current_execution_attempt
from core.tasks.task_lock_control import load_task_with_drop_control, task_lock_control
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from core.types.json import is_json_dict
from orchestrator.execution.image_result_checkpoints import reload_image_settlement_owner
from orchestrator.execution.image_terminal_cleanup import settle_image_private_resources
from orchestrator.execution.invocation_outcome import StudioInvocationResult
from orchestrator.requeue_ownership import release_task_execution_ownership

if TYPE_CHECKING:
    from core.tasks.task import Task
    from orchestrator.execution.image_result_dependencies import ImageResultDependencies
    from orchestrator.execution.internal_protocols import OutcomeManagerProtocol
    from orchestrator.queueing.internal_protocols import QueueServiceView

__all__ = ("settle_studio_output",)

LOGGER_NAME = "SoAI.orchestrator.execution.studio_output_settlement"
OPERATION = "orchestrator.studio_output_settlement"


async def settle_studio_output(
    queue: QueueServiceView,
    outcomes: OutcomeManagerProtocol,
    deps: ImageResultDependencies,
    outcome: StudioInvocationResult,
    *,
    cleanup_complete: bool,
) -> None:
    if outcome.persistence_failure is not None:
        await _defer_studio_output_recovery(queue, outcome.task, outcome.persistence_failure)
        return
    task = await reload_image_settlement_owner(deps, outcome.task)
    if task is None or task.status.is_terminal():
        return
    if task.cancellation_requested_at_ms is not None:
        await outcomes.cancel_task(task, "Cancelled")
        await settle_image_private_resources(deps, task)
        return
    if queue.shutdown_event.is_set():
        return
    execution = resolve_task_image_execution(task)
    if (
        execution is None
        or execution.archived_outputs is None
        or execution.safety is not ImageExecutionSafety.OUTPUTS_STAGED
        or not can_continue_studio_output(execution.outcomes[0])
    ):
        raise StateError("Studio continuation requires its settled output.")
    progress = execution.archived_outputs.include(execution.outcomes[0])
    if not cleanup_complete:
        await outcomes.fail_task(
            task,
            "The image backend could not finish cleanup. Review the saved outputs before submitting new work.",
            allow_failover=False,
            reason_is_public=True,
            error_type=ErrorType.SERVICE_UNAVAILABLE,
        )
        return
    try:
        if progress.settled < progress.total:
            await _advance_studio_output(queue, deps, task, execution)
        elif progress.saved == progress.total:
            await outcomes.succeed_task(task)
        else:
            await outcomes.fail_task(
                task,
                "Some images could not be saved. Review the output list for details.",
                allow_failover=False,
                error_type=ErrorType.INFERENCE_ERROR,
                public_error=ErrorPublicPayload(
                    code=ErrorType.INFERENCE_ERROR.value,
                    message="Some images could not be saved. Review the output list for details.",
                    details={"reason": "studio_partial_results"},
                ),
            )
    except TaskFinalizationPersistenceError as failure:
        current = await reload_image_settlement_owner(deps, task)
        if current is None or current.status.is_terminal():
            return
        if current.cancellation_requested_at_ms is None:
            await _defer_studio_output_recovery(queue, task, failure)
            return
    except DatabaseError as failure:
        await _defer_studio_output_recovery(queue, task, failure)
        return
    except SoAIError as failure:
        public_error = project_public_error(failure)
        await outcomes.fail_task(
            task, public_error.message, public_error=public_error, allow_failover=False
        )
    finally:
        await settle_image_private_resources(deps, task)
    current = await reload_image_settlement_owner(deps, task)
    if current is not None and not current.status.is_terminal():
        if current.cancellation_requested_at_ms is not None:
            await outcomes.cancel_task(current, "Cancelled")
            await settle_image_private_resources(deps, current)


async def _defer_studio_output_recovery(
    queue: QueueServiceView, task: Task, failure: DatabaseError
) -> None:
    await queue.tracking.forget_task(task.task_id, expected_task=task)
    log_exception(
        get_logger(LOGGER_NAME),
        failure,
        message="Studio output settlement is awaiting durable recovery.",
        operation=OPERATION,
        details={"task_id": task.task_id},
        level="warning",
    )


async def _advance_studio_output(
    queue: QueueServiceView,
    deps: ImageResultDependencies,
    task: Task,
    execution: ImageExecutionRecord,
) -> None:
    if execution.produced_artifacts:
        try:
            async with asyncio.timeout(LOCAL_IO_TIMEOUT_SEC):
                async with deps.assets_lease():
                    cleanup = await deps.cleanup_private(
                        tuple(output.staged for output in execution.produced_artifacts),
                        frozenset(),
                        pool=deps.pool,
                        deadline=deadline_after(LOCAL_IO_TIMEOUT_SEC),
                        cancellation=CancellationToken(
                            task.cancellation_id, owner="studio-output-settlement"
                        ),
                    )
        except TimeoutError as failure:
            raise StateError("Timed out reclaiming the current Studio output stage.") from failure
        if not cleanup.complete:
            if cleanup.failure is None:
                raise StateError("Incomplete Studio output cleanup requires a cause.")
            raise cleanup.failure
    task = await release_task_execution_ownership(
        queue, deps.registry, task, close_priority_cycle=True, close_plugin_cycle=False
    )
    context = task.require_orchestration_context()
    priority = await queue.assign_request_priority(
        {"service_tier": context.priority_assignment.priority.value}
    )
    async with task_lock_control(deps.registry, task.task_id) as lock_control:
        current = await load_task_with_drop_control(deps.registry, lock_control, task.task_id)
        if (
            current is None
            or current.status.is_terminal()
            or not is_current_execution_attempt(task, current, allow_availability_updates=True)
            or current.cancellation_requested_at_ms is not None
        ):
            return
        try:
            committed = await deps.database.advance_studio_output(
                task.task_id, context.tracking_id, execution, priority
            )
        except HANDLED_RUNTIME_EXCEPTIONS:
            persisted = await deps.registry.database_tasks.get_unified_task(task.task_id)
            if persisted is None:
                raise
            state = persisted.get("orchestration_state") or persisted.get("result")
            if not is_json_dict(state):
                raise
            observed = ImageExecutionRecord.from_dict(state.get("image_execution"))
            if observed.global_output_index(0) <= execution.global_output_index(0):
                raise
            committed = True
        await queue.tracking.forget_task(task.task_id, expected_task=current)
        if committed:
            await deps.registry.get(task.task_id, force_refresh=True)
    if committed:
        queue.notify_durable_queue_wakeup()
