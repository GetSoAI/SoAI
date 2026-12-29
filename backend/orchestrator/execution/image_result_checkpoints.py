"""SoAI - Retained image result writer and cache checkpoints [backend/orchestrator/execution/image_result_checkpoints.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from dataclasses import replace

from core.concurrency.cancellation_cleanup import (
    run_idempotent_current_task_operation,
    uncancel_then_cleanup,
)
from core.concurrency.context import create_system_cancellation_id
from core.database.operation_status import DatabaseOperationStatusValue
from core.database.write_acceptance import completed_write_outcome
from core.errors.error_types import ErrorType
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exceptions import ConcurrencyError, StateError
from core.errors.public_projection import project_public_error
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.logging.trace import get_logger
from core.state.errors import DatabaseTimeoutError, DatabaseWriteAcceptanceUnresolvedError
from core.studio.execution_policy import (
    resolve_task_image_execution,
    resolve_task_image_tracking_id,
)
from core.studio.image_attempt_authority import ImageAttemptAuthority
from core.studio.image_execution import ImageExecutionRecord
from core.studio.image_terminal_result import ImageTerminalResult
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.tasks.orchestration_authority import (
    is_current_execution_attempt,
    is_current_routing_binding,
    is_current_routing_context,
)
from core.tasks.progress_events import emit_task_progress_event_for_task
from core.tasks.task import Task
from core.tasks.task_lock_control import load_task_with_drop_control, task_lock_control
from orchestrator.execution.image_result_dependencies import (
    ImageResultDependencies,
    ImageResultProgress,
)
from orchestrator.execution.invocation_outcome import (
    DeferredExecutionFailure,
    ImageAttemptAuthorization,
    RoutingRejection,
)
from orchestrator.queueing.internal_protocols import QueueServiceView
from orchestrator.scheduling.model_eligibility_result import ModelEligibilityResult

__all__ = (
    "authorize_image_attempt_under_lock",
    "ImageCheckpointRejectedError",
    "write_image_result_checkpoint",
    "reload_image_settlement_owner",
)

LOGGER_NAME = "SoAI.orchestrator.execution.image_result_checkpoints"


class ImageCheckpointRejectedError(ConcurrencyError):
    public_message: str | None = (
        "The image operation changed before its result could be recorded. "
        "Review the task before submitting again."
    )


async def reload_image_settlement_owner(
    deps: ImageResultDependencies, expected_task: Task
) -> Task | None:
    expected = resolve_task_image_execution(expected_task)
    if expected is None:
        return None
    current = await deps.registry.get(expected_task.task_id, force_refresh=True)
    if current is None:
        return None
    actual = resolve_task_image_execution(current)
    if actual is None:
        return None
    if expected.attempt_token is None:
        started = replace(
            expected,
            execution_started_at_ms=actual.execution_started_at_ms,
            clock_observed_at_ms=actual.clock_observed_at_ms,
            update_sequence=actual.update_sequence,
        )
        if actual.execution_started_at_ms is None or actual != started:
            return None
    elif not expected.matches_attempt_authority(actual):
        return None
    if resolve_task_image_tracking_id(expected_task) != resolve_task_image_tracking_id(current):
        return None
    expected_context = expected_task.orchestration_context
    current_context = current.orchestration_context
    if expected_context is not None and current_context is not None:
        if not is_current_routing_context(
            replace(expected_context, image_execution=actual), current_context
        ):
            return None
    if not current.status.is_terminal():
        await deps.tracking.update_task(current, existing_only=True)
    await deps.active_inferences.update_expected_task(current)
    return current


async def write_image_result_checkpoint(
    deps: ImageResultDependencies,
    progress: ImageResultProgress,
    operation: Callable[
        [], Coroutine[None, None, ImageExecutionRecord | ImageTerminalResult | None]
    ],
) -> None:
    checkpoint_owner = spawn_tracked_task(
        _commit_image_result_checkpoint(deps, progress, operation),
        name="image-result-checkpoint-settlement",
        cancellation_binder=deps.cancellation_binder,
        cancellation_id=create_system_cancellation_id("image-result-checkpoint-settlement"),
        owner="image-result-checkpoint-settlement",
        finalizer_tracker=deps.finalizers,
        owner_observes_result=True,
    )
    await uncancel_then_cleanup(checkpoint_owner, retain_resources_until_complete=True)


async def _commit_image_result_checkpoint(
    deps: ImageResultDependencies,
    progress: ImageResultProgress,
    operation: Callable[
        [], Coroutine[None, None, ImageExecutionRecord | ImageTerminalResult | None]
    ],
) -> None:
    progress.write_outcome = None
    async with task_lock_control(deps.registry, progress.task.task_id) as lock_control:
        current = await load_task_with_drop_control(
            deps.registry, lock_control, progress.task.task_id
        )
        if current is None or not is_current_execution_attempt(
            progress.task, current, allow_availability_updates=True
        ):
            raise ImageCheckpointRejectedError(
                "Image result checkpoint lost its current task authority."
            )
        progress.task = current
        writer = spawn_tracked_task(
            operation(),
            name="image-result-checkpoint",
            cancellation_binder=deps.cancellation_binder,
            cancellation_id=create_system_cancellation_id("image-result-checkpoint"),
            owner="image-result-checkpoint",
            finalizer_tracker=deps.finalizers,
            owner_observes_result=True,
        )
        try:
            checkpoint = await uncancel_then_cleanup(writer, retain_resources_until_complete=True)
            progress.write_outcome = DatabaseOperationStatusValue.COMMITTED
        except HANDLED_RUNTIME_EXCEPTIONS as failure:
            progress.write_outcome = await completed_write_outcome(writer, deps.operation_status)
            if progress.write_outcome is not DatabaseOperationStatusValue.COMMITTED:
                raise
            refreshed = await reload_image_settlement_owner(deps, progress.task)
            execution = resolve_task_image_execution(refreshed) if refreshed is not None else None
            if execution is None:
                raise StateError(
                    "Committed image writes require their retained attempt owner.", cause=failure
                ) from failure
            if execution.update_sequence <= progress.execution.update_sequence:
                raise ImageCheckpointRejectedError(
                    "Committed image write did not adopt its proposed checkpoint."
                ) from failure
            checkpoint = (
                ImageTerminalResult.from_dict(refreshed.result)
                if refreshed is not None and refreshed.status.is_terminal()
                else execution
            )
            if refreshed is not None:
                progress.task = refreshed
        if checkpoint is None:
            raise ImageCheckpointRejectedError(
                "Image result checkpoint no longer owns its recorded attempt."
            )
        previous_execution = progress.execution
        progress.execution = (
            checkpoint.execution if isinstance(checkpoint, ImageTerminalResult) else checkpoint
        )
        task = progress.task
        if isinstance(checkpoint, ImageTerminalResult):
            if not task.status.is_terminal():
                raise StateError("Committed image terminal settlement cannot replace active work.")
            task = replace(task, result=checkpoint.to_dict())
        elif task.status.is_terminal():
            terminal = ImageTerminalResult.from_dict(task.result)
            task = replace(task, result=replace(terminal, execution=checkpoint).to_dict())
        else:
            task = task.with_orchestration_context(
                replace(task.require_orchestration_context(), image_execution=checkpoint)
            )
        progress.task = task
        refreshed = await deps.registry.get(task.task_id, force_refresh=True)
        if refreshed is None or not is_current_execution_attempt(
            task, refreshed, allow_availability_updates=True
        ):
            raise StateError(
                "Image result checkpoint requires its current persisted settlement owner."
            )
        progress.task = refreshed
        if refreshed.status.is_terminal():
            lock_control.request_drop_after_exit()
        else:
            await deps.tracking.update_task(refreshed, existing_only=True)
        await deps.active_inferences.update_expected_task(refreshed)
        archived = progress.execution.archived_outputs
        if (
            archived is not None
            and progress.execution.has_settled_studio_output
            and not previous_execution.has_settled_studio_output
        ):
            output_progress = archived.include(progress.execution.outcomes[0])
            await emit_task_progress_event_for_task(
                deps.registry,
                task=refreshed,
                progress_current=output_progress.settled,
                status_message=None,
                details=None,
                percent_override=output_progress.settled * 100 // output_progress.total,
                logger=get_logger(LOGGER_NAME),
            )


async def authorize_image_attempt_under_lock(
    queue: QueueServiceView, task: Task, authorization: ImageAttemptAuthorization
) -> Task | RoutingRejection | DeferredExecutionFailure:
    context = task.require_orchestration_context()
    execution = context.image_execution
    if execution is None:
        return RoutingRejection(task, ModelEligibilityResult("unavailable"))

    proposed_authority = ImageAttemptAuthority.create(authorization.snapshot)

    async def commit_handoff() -> Task | RoutingRejection:
        authorized = await authorization.database.begin_image_attempt(
            task.task_id,
            context.tracking_id,
            execution,
            runtime_snapshot=authorization.snapshot,
            attempt_authority=proposed_authority,
        )
        if authorized is None:
            return RoutingRejection(task, ModelEligibilityResult("unavailable"))
        updated = task.with_orchestration_context(replace(context, image_execution=authorized))
        await queue.task_registry.update_task_cache(updated)
        return updated

    handoff = spawn_tracked_task(
        commit_handoff(),
        name="image-final-invocation-marker",
        cancellation_binder=authorization.cancellation_binder,
        cancellation_id=create_system_cancellation_id("image-final-invocation-marker"),
        owner="image-final-invocation-marker",
        finalizer_tracker=authorization.finalizers,
        owner_observes_result=True,
    )
    try:
        return await run_idempotent_current_task_operation(lambda: asyncio.shield(handoff))
    except HANDLED_RUNTIME_EXCEPTIONS as failure:
        try:
            outcome = await completed_write_outcome(handoff, authorization.operation_status)
        except DatabaseWriteAcceptanceUnresolvedError:
            outcome = None
        if outcome is not None and outcome is not DatabaseOperationStatusValue.COMMITTED:
            raise
        current = await queue.task_registry.get(task.task_id, force_refresh=True)
        actual = resolve_task_image_execution(current) if current is not None else None
        if (
            current is None
            or actual is None
            or actual.attempt_token != proposed_authority.attempt_token
            or actual.snapshot != proposed_authority.snapshot
        ):
            if outcome is None:
                raise
            return RoutingRejection(task, ModelEligibilityResult("unavailable"))
        proposed = task.with_orchestration_context(replace(context, image_execution=actual))
        if not is_current_routing_binding(proposed, current):
            return RoutingRejection(task, ModelEligibilityResult("unavailable"))
        public_error = project_public_error(coerce_to_soai_error(failure))
        return DeferredExecutionFailure(
            current,
            public_error.message,
            allow_failover=False,
            error_type=(
                ErrorType.TIMEOUT_ERROR
                if isinstance(failure, DatabaseTimeoutError)
                else ErrorType.SERVER_ERROR
            ),
            public_error=public_error,
        )
