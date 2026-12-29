"""SoAI - Materialization recovery for recorded image outputs [backend/orchestrator/execution/image_output_recovery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import replace

from core.concurrency.cancellation import CancellationToken
from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.deadlines import deadline_after
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.exceptions import StateError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.logging.trace import get_logger
from core.orchestrator.protocols_queue import QueueCycleType
from core.studio.execution_policy import resolve_task_image_budget, resolve_task_image_execution
from core.studio.image_execution import ImageExecutionPolicy, ImageExecutionSafety
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.tasks.enums import TaskStatus
from core.tasks.protocols import TaskCancellationBinderProtocol
from core.tasks.status_transitions import update_status
from core.tasks.task import Task
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from core.timing.epoch import epoch_ms
from orchestrator.execution.accepted_inference_failure import (
    terminalize_unexpected_accepted_inference,
)
from orchestrator.execution.execution_phase_timeouts import ExecutionPhaseTimeoutError
from orchestrator.execution.image_invocation_dependencies import ImageInvocationDependencies
from orchestrator.execution.image_result_checkpoints import reload_image_settlement_owner
from orchestrator.execution.image_result_dependencies import ImageResultSettlement
from orchestrator.execution.image_result_settlement import (
    await_image_result_settlement,
    cancel_image_result_processing,
    settle_image_result,
)
from orchestrator.execution.image_result_staging import start_image_materialization
from orchestrator.execution.image_terminal_cleanup import settle_image_private_resources
from orchestrator.execution.invocation_outcome import StudioInvocationResult
from orchestrator.execution.studio_output_settlement import settle_studio_output

__all__ = ("recover_image_outputs",)


LOGGER_NAME = "SoAI.orchestrator.execution.image_output_recovery"
OPERATION_ORCHESTRATOR_IMAGE_OUTPUT_RECOVERY = "orchestrator.image_output_recovery"


async def recover_image_outputs(
    deps: ImageInvocationDependencies,
    task: Task,
    *,
    cancellation_binder: TaskCancellationBinderProtocol,
) -> None:
    processing: asyncio.Task[ImageResultSettlement] | None = None
    cancellation = CancellationToken(task.cancellation_id, owner="image-output-recovery")

    async def recover() -> None:
        nonlocal task, processing
        logger = get_logger(LOGGER_NAME)
        try:
            execution = resolve_task_image_execution(task)
            if execution is None or execution.safety is not ImageExecutionSafety.OUTPUTS_STAGED:
                raise StateError("Image recovery requires its complete immutable output manifest.")
            budget = resolve_task_image_budget(task, now_ms=epoch_ms())
            if budget is None:
                raise StateError("Image recovery requires its original accepted deadline.")
            current = await update_status(
                deps.results.registry, task.task_id, TaskStatus.PROCESSING, expected_task=task
            )
            if current is None:
                return
            task = current
            recovery_deadline = None
            if execution.policy is ImageExecutionPolicy.STUDIO:
                verification_window = deadline_after(LOCAL_IO_TIMEOUT_SEC)
                recovery_deadline = max(
                    budget.deadline, verification_window, key=lambda value: value.deadline_monotonic
                )
            processing = start_image_materialization(
                deps.results,
                task,
                deadline=budget.deadline,
                recovery_deadline=recovery_deadline,
                cancellation=cancellation,
            )
            settlement = await await_image_result_settlement(
                deps.results,
                task,
                processing,
                replace(budget, deadline=recovery_deadline or budget.deadline),
                cancellation,
            )
            task = settlement.task
            task, outcome = await settle_image_result(deps, settlement, budget)
            if isinstance(outcome, StudioInvocationResult):
                await deps.queue.cycles.close_cycle(task, QueueCycleType.PLUGIN)
                await uncancel_then_cleanup(
                    settle_studio_output(
                        deps.queue, deps.outcomes, deps.results, outcome, cleanup_complete=True
                    ),
                    retain_resources_until_complete=True,
                )
        except ExecutionPhaseTimeoutError:
            current = await reload_image_settlement_owner(deps.results, task)
            if current is not None and current.execution_timeout_pending:
                claim = current.require_orchestration_context().execution_timeout_claim
                if claim is not None:
                    await deps.outcomes.fail_task(
                        current, claim.public_error.message, allow_failover=False
                    )
        except HANDLED_RUNTIME_EXCEPTIONS as exception:
            failure = coerce_to_soai_error(
                exception, operation=OPERATION_ORCHESTRATOR_IMAGE_OUTPUT_RECOVERY
            )
            log_exception(
                logger,
                failure,
                message="Recorded image outputs could not be recovered.",
                operation=OPERATION_ORCHESTRATOR_IMAGE_OUTPUT_RECOVERY,
                details={"task_id": task.task_id},
            )
            current = await reload_image_settlement_owner(deps.results, task)
            if current is not None:
                task = current
            if task.execution_timeout_pending:
                claim = task.require_orchestration_context().execution_timeout_claim
                if claim is not None:
                    await deps.outcomes.fail_task(
                        task, claim.public_error.message, allow_failover=False
                    )
                    return
            await terminalize_unexpected_accepted_inference(
                task_registry=deps.results.registry,
                outcomes=deps.outcomes,
                task=task,
                logger=logger,
                operation=OPERATION_ORCHESTRATOR_IMAGE_OUTPUT_RECOVERY,
            )

    recovery = spawn_tracked_task(
        recover(),
        name="owned-image-recovery",
        cancellation_binder=cancellation_binder,
        cancellation_id=task.cancellation_id,
        owner="inference",
        finalizer_tracker=deps.results.finalizers,
        owner_observes_result=True,
    )
    try:
        await recovery
    except asyncio.CancelledError:
        await cancel_image_result_processing(deps, task, processing, cancellation)
        raise
    finally:
        await settle_image_private_resources(deps.results, task, processing)
