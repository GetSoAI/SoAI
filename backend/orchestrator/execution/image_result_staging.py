"""SoAI - Owned decoding and durable staging of qualified image results [backend/orchestrator/execution/image_result_staging.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.cancellation import TaskCancelledError, check_cancellation_deadline
from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.context import create_system_cancellation_id
from core.concurrency.deadlines import MonotonicDeadline, deadline_after, earliest_deadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import SoAIError, SoAITimeoutError, StateError
from core.files.commit_receipt import FilePublicationUncertainError
from core.media.image_contracts import ImageGeometry, ImageOperationDescriptor
from core.media.image_runtime_result import ImageProducedOutput
from core.media.qualified_image_result import decode_qualified_image_runtime_result
from core.runtime.soai_identifiers import create_prefixed_hex_id
from core.studio.execution_policy import (
    resolve_task_image_budget,
    resolve_task_image_execution,
    resolve_task_image_tracking_id,
)
from core.studio.image_artifacts import ImageProducedArtifact
from core.studio.image_execution import ImageExecutionPolicy, ImageExecutionSafety
from core.studio.image_file_resources import ImageFileOperationResources
from core.studio.image_output_preparation import prepare_studio_output
from core.studio.image_recipe import ImageRecipeRecord
from core.studio.operation_deadline import IMAGE_OPERATION_EXPIRED_MESSAGE
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.tasks.task import Task
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict
from orchestrator.execution.image_inference_progress import studio_conversion_progress
from orchestrator.execution.image_output_adoption import (
    checkpoint_image_output_stage,
    reconcile_image_output_stage,
)
from orchestrator.execution.image_result_checkpoints import write_image_result_checkpoint
from orchestrator.execution.image_result_dependencies import (
    ImageResultDependencies,
    ImageResultProgress,
    ImageResultSettlement,
)
from orchestrator.execution.image_result_publication import materialize_image_outputs

if TYPE_CHECKING:
    from core.studio.image_artifacts import ImageArtifactOutcome

__all__ = ("start_image_result_processing", "start_image_materialization")


def start_image_result_processing(
    deps: ImageResultDependencies,
    task: Task,
    result: JSONDict,
    *,
    operation: ImageOperationDescriptor,
    expected_geometry: ImageGeometry,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    crop_box: tuple[int, int, int, int] | None = None,
) -> asyncio.Task[ImageResultSettlement]:
    execution = resolve_task_image_execution(task)
    tracking_id = resolve_task_image_tracking_id(task)
    if execution is None or tracking_id is None:
        raise StateError("Qualified image results require their accepted execution authority.")
    if execution.safety is not ImageExecutionSafety.MAY_HAVE_EXECUTED:
        raise StateError("Image runtime results require their current authorized attempt.")
    if execution.pending_output_stages:
        raise StateError("Interrupted image staging cannot adopt another runtime response.")
    progress = ImageResultProgress(task, execution, tracking_id)
    return spawn_tracked_task(
        _retain_image_processing(
            deps,
            progress,
            deadline,
            cancellation,
            partial(
                _process_image_result,
                deps,
                progress,
                result,
                operation,
                expected_geometry,
                crop_box,
                cancellation=cancellation,
            ),
        ),
        name="owned-image-result-processing",
        cancellation_binder=deps.cancellation_binder,
        cancellation_id=create_system_cancellation_id("owned-image-result-processing"),
        owner="owned-image-result-processing",
        finalizer_tracker=deps.finalizers,
        owner_observes_result=True,
    )


def start_image_materialization(
    deps: ImageResultDependencies,
    task: Task,
    *,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    recovery_deadline: MonotonicDeadline | None = None,
) -> asyncio.Task[ImageResultSettlement]:
    execution = resolve_task_image_execution(task)
    tracking_id = resolve_task_image_tracking_id(task)
    if (
        execution is None
        or tracking_id is None
        or execution.safety is not ImageExecutionSafety.OUTPUTS_STAGED
    ):
        raise StateError("Image recovery requires its recorded staged output manifest.")
    progress = ImageResultProgress(task, execution, tracking_id)
    return spawn_tracked_task(
        _retain_image_processing(
            deps,
            progress,
            deadline,
            cancellation,
            partial(
                materialize_image_outputs,
                deps,
                progress,
                cancellation=cancellation,
                recovering=True,
                recovery_deadline=recovery_deadline,
            ),
            recovery_deadline=recovery_deadline,
        ),
        name="owned-image-output-materialization",
        cancellation_binder=deps.cancellation_binder,
        cancellation_id=create_system_cancellation_id("owned-image-output-materialization"),
        owner="owned-image-output-materialization",
        finalizer_tracker=deps.finalizers,
        owner_observes_result=True,
    )


async def _retain_image_processing(
    deps: ImageResultDependencies,
    progress: ImageResultProgress,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    operation: Callable[[MonotonicDeadline], Coroutine[None, None, JSONDict | None]],
    *,
    recovery_deadline: MonotonicDeadline | None = None,
) -> ImageResultSettlement:
    processing = spawn_tracked_task(
        _run_image_processing(progress, deadline, cancellation, operation, recovery_deadline),
        name="owned-image-processing-settlement",
        cancellation_binder=deps.cancellation_binder,
        cancellation_id=create_system_cancellation_id("owned-image-processing-settlement"),
        owner="owned-image-processing-settlement",
        finalizer_tracker=deps.finalizers,
        owner_observes_result=True,
    )
    try:
        return await asyncio.shield(processing)
    except asyncio.CancelledError:
        cancellation.cancel("Image result processing cancelled.")
        try:
            await uncancel_then_cleanup(processing, retain_resources_until_complete=True)
        finally:
            if progress.uncheckpointed_output is not None:
                await uncancel_then_cleanup(
                    reconcile_image_output_stage(
                        deps, progress.task, progress.uncheckpointed_output
                    ),
                    retain_resources_until_complete=True,
                )
        raise


async def _run_image_processing(
    progress: ImageResultProgress,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    operation: Callable[[MonotonicDeadline], Coroutine[None, None, JSONDict | None]],
    recovery_deadline: MonotonicDeadline | None,
) -> ImageResultSettlement:
    try:
        budget = resolve_task_image_budget(progress.task, now_ms=epoch_ms())
        if budget is None:
            raise StateError("Image result processing requires its accepted finite budget.")
        established_deadline = earliest_deadline(deadline, budget.deadline)
        if established_deadline is None:
            raise StateError("Image result processing lost its finite deadline.")
        check_cancellation_deadline(
            cancellation.thread_event,
            recovery_deadline or established_deadline,
            operation="image-result-processing",
        )
        result = await operation(established_deadline)
        return ImageResultSettlement(
            progress.task,
            public_result=result,
            uncheckpointed_output=progress.uncheckpointed_output,
        )
    except TaskCancelledError:
        return ImageResultSettlement(
            progress.task, cancelled=True, uncheckpointed_output=progress.uncheckpointed_output
        )
    except TimeoutError as exception:
        failure = SoAITimeoutError(
            "Image result processing exceeded its deadline.", cause=exception
        )
        failure.public_message = IMAGE_OPERATION_EXPIRED_MESSAGE
        return ImageResultSettlement(
            progress.task, failure=failure, uncheckpointed_output=progress.uncheckpointed_output
        )
    except SoAIError as exception:
        return ImageResultSettlement(
            progress.task, failure=exception, uncheckpointed_output=progress.uncheckpointed_output
        )


async def _process_image_result(
    deps: ImageResultDependencies,
    progress: ImageResultProgress,
    result: JSONDict,
    operation: ImageOperationDescriptor,
    expected_geometry: ImageGeometry,
    crop_box: tuple[int, int, int, int] | None,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> JSONDict | None:
    def cancel_processing() -> None:
        cancellation.cancel("Image result processing cancelled.")

    recipe = ImageRecipeRecord.from_dict(progress.task.metadata["image_recipe"])
    check_cancellation_deadline(
        cancellation.thread_event, deadline, operation="image-result-decoding"
    )
    decoded = await run_joined_thread_call(
        partial(
            decode_qualified_image_runtime_result,
            result,
            execution=progress.execution,
            operation=operation,
            expected_geometry=expected_geometry,
            resources=recipe.resources,
        ),
        task_name="image-result-decode",
        pool=deps.pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        on_cancel=cancel_processing,
    )
    outcomes: list[ImageArtifactOutcome] = []
    spent_bytes = 0
    for outcome in decoded.outcomes:
        if not isinstance(outcome, ImageProducedOutput):
            outcomes.append(outcome)
            continue
        output = outcome
        check_cancellation_deadline(cancellation.thread_event, deadline, operation="image-staging")
        if progress.execution.policy is ImageExecutionPolicy.STUDIO:
            async with studio_conversion_progress(deps, progress, output, recipe):
                prepared = await run_joined_thread_call(
                    prepare_studio_output,
                    output,
                    recipe,
                    operation.outputs,
                    spent_bytes,
                    crop_box,
                    deadline,
                    cancellation,
                    task_name="image-output-delivery",
                    pool=deps.pool,
                    admission_deadline=deadline,
                    retain_resources_until_complete=True,
                    preserve_cancellation_requests=True,
                    on_cancel=cancel_processing,
                )
            if not isinstance(prepared, ImageProducedOutput):
                outcomes.append(prepared)
                continue
            output = prepared
            spent_bytes += len(output.image_bytes)
        check_cancellation_deadline(cancellation.thread_event, deadline, operation="image-staging")
        receipt = await deps.stage_output(
            output,
            resources=ImageFileOperationResources(
                deps.pool, deps.finalizers, deps.cancellation_binder
            ),
            deadline=deadline,
            cancellation=cancellation,
            owner_observes_result=True,
        )
        artifact = ImageProducedArtifact(
            output.index,
            create_prefixed_hex_id("image-output"),
            receipt,
            output.content_type,
            output.geometry,
            output.actual_seed,
        )
        await checkpoint_image_output_stage(
            deps, progress, artifact, cancellation_id=cancellation.cancellation_id
        )
        outcomes.append(artifact)
    async with deps.assets_lease():
        await write_image_result_checkpoint(
            deps,
            progress,
            partial(
                deps.database.complete_image_output_staging,
                progress.task.task_id,
                progress.tracking_id,
                progress.execution,
                tuple(outcomes),
            ),
        )
    try:
        return await materialize_image_outputs(
            deps, progress, deadline=deadline, cancellation=cancellation
        )
    except FilePublicationUncertainError:
        if progress.execution.archived_outputs is None:
            raise
        return await materialize_image_outputs(
            deps,
            progress,
            deadline=deadline,
            cancellation=cancellation,
            recovering=True,
            recovery_deadline=deadline_after(LOCAL_IO_TIMEOUT_SEC),
        )
