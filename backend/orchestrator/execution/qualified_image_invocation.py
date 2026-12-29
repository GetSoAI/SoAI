"""SoAI - Qualified local image invocation and owned result settlement [backend/orchestrator/execution/qualified_image_invocation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import TYPE_CHECKING

import httpx2

from core.concurrency.cancellation import (
    CancellationToken,
    TaskCancelledError,
    check_cancellation_deadline,
)
from core.concurrency.cancellation_cleanup import (
    current_task_has_pending_cancellation,
    uncancel_then_cleanup,
)
from core.errors.error_types import ErrorType
from core.errors.exceptions import (
    SoAITimeoutError,
    StateError,
)
from core.errors.public_projection import project_public_error
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.events.types_models_requests import InferenceRequestReceived
from core.media.image_request_errors import build_image_request_validation_error
from core.models.model_context import ModelContext
from core.plugins.protocols_instance import PluginInstanceProtocol
from core.studio.execution_policy import resolve_task_image_execution
from core.studio.image_attempt_authority import ImageAttemptAuthority
from core.studio.image_execution import ImageExecutionPolicy
from core.tasks.execution_budget import ExecutionLimit
from core.tasks.task import Task
from core.types.json import JSONDict
from core.validation.strict_numbers import require_non_negative_int_strict
from orchestrator.execution.engine_failure_handling import handle_execution_failure
from orchestrator.execution.execution_budget_admission import admit_inference_execution_budget
from orchestrator.execution.execution_phase_timeouts import (
    ExecutionPhase,
    await_within_execution_budget,
)
from orchestrator.execution.image_inference_progress import ImageInferenceProgress
from orchestrator.execution.image_invocation_dependencies import ImageInvocationDependencies
from orchestrator.execution.image_processing_admission import admit_image_processing
from orchestrator.execution.image_request_preparation import prepare_qualified_image_request
from orchestrator.execution.image_result_checkpoints import (
    reload_image_settlement_owner,
    write_image_result_checkpoint,
)
from orchestrator.execution.image_result_dependencies import (
    ImageResultProgress,
    ImageResultSettlement,
)
from orchestrator.execution.image_result_settlement import (
    await_image_result_settlement,
    cancel_image_result_processing,
    settle_image_result,
)
from orchestrator.execution.image_result_staging import start_image_result_processing
from orchestrator.execution.image_runtime_call import (
    ImageRuntimeCallState,
    await_image_runtime_call,
    invoke_qualified_image_plugin,
    read_native_image_response,
    settle_image_runtime_call,
)
from orchestrator.execution.image_terminal_cleanup import settle_image_private_resources
from orchestrator.execution.invocation_outcome import (
    DeferredExecutionFailure,
    ImageAttemptAuthorization,
    RoutingRejection,
)

if TYPE_CHECKING:
    from orchestrator.execution.invocation_outcome import InferenceExecutionOutcome

__all__ = ("execute_qualified_image_request",)

_IMAGE_INVOCATION_FAILURES: tuple[type[Exception], ...] = (
    *HANDLED_RUNTIME_EXCEPTIONS,
    httpx2.HTTPError,
)


async def execute_qualified_image_request(
    deps: ImageInvocationDependencies,
    task: Task,
    plugin: PluginInstanceProtocol,
    model_info: JSONDict,
    model_context: ModelContext,
    event: InferenceRequestReceived,
    *,
    request_limit: ExecutionLimit,
    health_check_config: JSONDict,
) -> tuple[Task, InferenceExecutionOutcome]:
    execution = resolve_task_image_execution(task)
    if execution is None:
        raise StateError("Image execution lost its accepted authority.")
    progress = ImageResultProgress(
        task, execution, task.require_orchestration_context().tracking_id
    )
    await write_image_result_checkpoint(
        deps.results,
        progress,
        lambda: deps.results.database.begin_image_execution(
            task.task_id, progress.tracking_id, progress.execution
        ),
    )
    task, budget = await admit_inference_execution_budget(
        task_registry=deps.results.registry,
        active_inferences=deps.results.active_inferences,
        task=progress.task,
        limit=request_limit,
        health_check_config=health_check_config,
    )
    if budget is None:
        return task, False
    cancellation = CancellationToken(task.cancellation_id, owner="qualified-image-execution")
    processing: asyncio.Task[ImageResultSettlement] | None = None
    granted = False
    native: ImageRuntimeCallState | None = None
    inference_progress: ImageInferenceProgress | None = None
    cleanup_cause: Exception = StateError(
        "Image runtime work requires owned cancellation settlement."
    )
    try:
        generation = require_non_negative_int_strict(
            deps.plugin_manager.describe_worker_ownership(model_context.plugin).get(
                "worker_generation"
            ),
            error_message="Qualified image invocation requires its current worker generation.",
        )
        ownership = await await_within_execution_budget(
            deps.plugin_manager.acquire_image_runtime_ownership(
                model_context.plugin,
                expected_instance=plugin,
                expected_worker_generation=generation,
            ),
            budget=budget,
            phase=ExecutionPhase.RESPONSE,
            task_registry=deps.results.registry,
            task=task,
        )
        native = ImageRuntimeCallState(ownership)
        runtime = await await_within_execution_budget(
            deps.runtime_instance(),
            budget=budget,
            phase=ExecutionPhase.RESPONSE,
            task_registry=deps.results.registry,
            task=task,
        )
        if runtime is None:
            raise build_image_request_validation_error(
                "The current image runtime identity is unavailable. Wait for startup to finish and submit again."
            )
        execution = resolve_task_image_execution(task)
        if execution is None:
            raise StateError("Qualified image invocation lost its accepted execution record.")
        snapshot = replace(
            execution.snapshot,
            runtime_id=runtime.runtime_id,
            lifecycle_epoch=ownership.worker_generation,
        )
        prepared = await prepare_qualified_image_request(
            deps.results,
            task,
            plugin,
            model_info,
            queue=deps.queue,
            model_context=model_context,
            request_context=event.context,
            budget=budget,
            cancellation=cancellation,
            runtime=native,
            runtime_authority=ImageAttemptAuthority.create(snapshot),
        )

        previous_attempt_token = execution.attempt_token

        async def retain_admission() -> Task | RoutingRejection | DeferredExecutionFailure:
            nonlocal task
            admission = await deps.admit_invocation(
                task,
                plugin,
                model_info,
                image_attempt=ImageAttemptAuthorization(
                    snapshot,
                    deps.results.database,
                    deps.results.finalizers,
                    deps.results.cancellation_binder,
                    operation_status=deps.results.operation_status,
                ),
            )
            task = admission if isinstance(admission, Task) else admission.task
            admitted_execution = resolve_task_image_execution(task)
            if (
                admitted_execution is not None
                and admitted_execution.attempt_token != previous_attempt_token
            ):
                if not task.status.is_terminal():
                    await deps.results.tracking.update_task(task)
                await deps.results.active_inferences.update_expected_task(task)
            return admission

        admission = await uncancel_then_cleanup(
            retain_admission(), retain_resources_until_complete=True
        )
        if not isinstance(admission, Task):
            if current_task_has_pending_cancellation():
                raise asyncio.CancelledError()
            if isinstance(admission, DeferredExecutionFailure):
                return task, admission
            admitted_execution = resolve_task_image_execution(task)
            if (
                admitted_execution is not None
                and admitted_execution.attempt_token != execution.attempt_token
            ):
                failure = SoAITimeoutError("Image invocation expired after authorization.")
                failure.public_message = "The image operation could not start before its invocation deadline. Review the operation before submitting a new request."
                return task, DeferredExecutionFailure(
                    task,
                    failure.public_message,
                    allow_failover=False,
                    error_type=ErrorType.TIMEOUT_ERROR,
                    public_error=project_public_error(failure),
                )
            return task, admission
        execution = resolve_task_image_execution(task)
        if execution is None:
            raise StateError("Image invocation has no committed attempt authority.")
        authority = ImageAttemptAuthority.from_execution(execution)
        granted = True
        if current_task_has_pending_cancellation():
            raise asyncio.CancelledError()
        processing_task = await admit_image_processing(deps, task)
        if processing_task is None:
            return task, False
        task = processing_task
        check_cancellation_deadline(
            cancellation.thread_event, budget.deadline, operation="image-invocation"
        )
        payload = dict(prepared.payload)
        payload["_image_execution"] = authority.to_dict()
        request_context = event.context
        if execution.output_count == 1 and execution.policy is ImageExecutionPolicy.STUDIO:
            inference_progress = ImageInferenceProgress(
                deps.results, task, execution.global_output_index(0), cancellation, ownership
            )
            request_context = replace(
                request_context, image_step_reporter=inference_progress.report
            )
        response = await await_image_runtime_call(
            deps.results,
            native,
            invoke_qualified_image_plugin(
                plugin, payload, request_context, prepared.model_context, task, budget=budget
            ),
            budget=budget,
            task=task,
        )
        result, proof = read_native_image_response(response, authority)
        native.unsettled = False
        if inference_progress is not None:
            await inference_progress.close()
        if proof is not None:
            progress = ImageResultProgress(
                task, execution, task.require_orchestration_context().tracking_id
            )
            await write_image_result_checkpoint(
                deps.results,
                progress,
                lambda: deps.results.database.confirm_image_non_execution(
                    task.task_id, progress.tracking_id, proof
                ),
            )
            task = progress.task
            return task, DeferredExecutionFailure(
                task,
                "The image backend confirmed that execution did not start.",
                allow_failover=True,
                error_type=ErrorType.SERVICE_UNAVAILABLE,
            )
        processing = start_image_result_processing(
            deps.results,
            task,
            result,
            operation=prepared.operation,
            expected_geometry=prepared.expected_geometry,
            crop_box=prepared.crop_box,
            deadline=budget.deadline,
            cancellation=cancellation,
        )
        settlement = await await_image_result_settlement(
            deps.results, task, processing, budget, cancellation
        )
        if (
            settlement.public_result is not None
            and not settlement.task.status.is_terminal()
            and not settlement.cancelled
            and settlement.failure is None
        ):
            settlement = replace(
                settlement,
                public_result=deps.response_processor.handle_unary_result(
                    settlement.task,
                    model_info,
                    settlement.public_result,
                    plugin_name=model_context.plugin,
                ),
            )
        return await settle_image_result(deps, settlement, budget)
    except asyncio.CancelledError:
        cleanup_cause = TaskCancelledError(task.cancellation_id, "Image execution cancelled.")
        await settle_image_runtime_call(deps.results, native, task, cleanup_cause)
        await cancel_image_result_processing(deps, task, processing, cancellation)
        raise
    except _IMAGE_INVOCATION_FAILURES as exception:
        await settle_image_runtime_call(deps.results, native, task, exception)
        if granted:
            current = await reload_image_settlement_owner(deps.results, task)
            if current is None:
                return task, False
            task = current
        if task.status.is_terminal() and not task.execution_timeout_pending:
            return task, False
        outcome = await handle_execution_failure(
            queue=deps.queue,
            lifecycle=deps.lifecycle,
            state_aggregator=deps.state_aggregator,
            outcomes=deps.outcomes,
            task=task,
            plugin_instance=plugin,
            plugin_name=model_context.plugin,
            provider_id=None,
            exception=exception,
            request_timeout=budget.budget_seconds,
        )
        return task, outcome
    finally:
        try:
            if inference_progress is not None:
                await inference_progress.close()
        finally:
            await settle_image_runtime_call(deps.results, native, task, cleanup_cause)
            await settle_image_private_resources(deps.results, task, processing)
