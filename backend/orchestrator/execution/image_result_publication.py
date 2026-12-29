"""SoAI - Sequential materialization of recorded image output bytes [backend/orchestrator/execution/image_result_publication.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from contextlib import AsyncExitStack
from functools import partial

from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import SoAITimeoutError, StateError
from core.files.commit_preconditions import FilePublicationRecovery
from core.files.commit_receipt import FileCommitReceipt, FilePublicationUncertainError
from core.files.move_errors import DestinationExistsError
from core.serialization.base64_values import encode_base64_ascii
from core.studio.execution_policy import resolve_task_image_execution
from core.studio.image_artifacts import ImageProducedArtifact, ImagePublicationState
from core.studio.image_execution import (
    ImageExecutionPolicy,
    ImageExecutionRecord,
    ImageExecutionSafety,
)
from core.studio.image_file_resources import ImageFileOperationResources
from core.studio.image_outcome_classification import build_incomplete_image_failure
from core.studio.image_publication import global_image_artifact
from core.studio.image_recipe import ImageRecipeRecord
from core.studio.output_progress import can_continue_studio_output
from core.timing.epoch import epoch_seconds
from core.types.json import JSONDict, JSONValue
from core.workspaces.user_workspace_path import user_workspace_gate
from orchestrator.execution.image_result_checkpoints import write_image_result_checkpoint
from orchestrator.execution.image_result_dependencies import (
    ImageResultDependencies,
    ImageResultProgress,
)

__all__ = ("materialize_image_outputs", "checkpoint_image_publication")


async def checkpoint_image_publication(
    deps: ImageResultDependencies,
    progress: ImageResultProgress,
    index: int,
    receipt: FileCommitReceipt | None,
) -> None:
    terminal_owner = progress.task.status.is_terminal()

    async def record() -> ImageExecutionRecord | None:
        expected = progress.execution
        if terminal_owner:
            current = resolve_task_image_execution(progress.task)
            if current is None or not expected.matches_checkpoint_allowing_availability(current):
                raise StateError("Image publication verification lost its terminal attempt.")
            expected = current
        return await deps.database.record_image_publication(
            progress.task.task_id,
            progress.tracking_id,
            expected,
            index,
            receipt,
        )

    await write_image_result_checkpoint(deps, progress, record)


async def materialize_image_outputs(
    deps: ImageResultDependencies,
    progress: ImageResultProgress,
    deadline: MonotonicDeadline,
    *,
    cancellation: CancellationTokenProtocol,
    recovering: bool = False,
    recovery_deadline: MonotonicDeadline | None = None,
) -> JSONDict | None:
    if progress.execution.safety is not ImageExecutionSafety.OUTPUTS_STAGED:
        raise StateError("Image materialization requires its complete staged output manifest.")
    recipe = ImageRecipeRecord.from_dict(progress.task.metadata["image_recipe"])
    uncertainty: FilePublicationUncertainError | None = None
    writer_timeout: SoAITimeoutError | None = None
    for index in range(progress.execution.output_count):
        output = progress.execution.outcomes[index]
        if not isinstance(output, ImageProducedArtifact):
            continue
        if output.publication is ImagePublicationState.SAVED:
            continue
        reconcile = recovering and output.publication is ImagePublicationState.UNCERTAIN
        check_cancellation_deadline(
            cancellation.thread_event,
            recovery_deadline or deadline,
            operation="image-publication",
        )
        if not reconcile and (
            writer_timeout is not None or (recovery_deadline is not None and deadline.expired())
        ):
            continue
        async with AsyncExitStack() as publication:
            if progress.execution.policy is ImageExecutionPolicy.STUDIO:
                await publication.enter_async_context(
                    user_workspace_gate(
                        deps.user_workspace_locks,
                        progress.task.user_id,
                        recovery_deadline or deadline,
                    )
                )
            try:
                await write_image_result_checkpoint(
                    deps,
                    progress,
                    partial(
                        deps.database.begin_image_publication,
                        progress.task.task_id,
                        progress.tracking_id,
                        progress.execution,
                        index,
                        recovering=recovering or uncertainty is not None,
                    ),
                )
            except SoAITimeoutError as failure:
                if recovery_deadline is None or reconcile:
                    raise
                writer_timeout = failure
                continue
            output = progress.execution.outcomes[index]
            if not isinstance(output, ImageProducedArtifact):
                raise StateError("Image publication lost its produced output intent.")
            if progress.execution.policy is ImageExecutionPolicy.STUDIO:
                if recipe.publication_workspace is None:
                    raise StateError(
                        "Studio publication requires its accepted workspace authority."
                    )
                try:
                    receipt = await deps.publish_output(
                        progress.task.task_id,
                        recipe.publication_workspace,
                        global_image_artifact(progress.execution, output),
                        resources=ImageFileOperationResources(
                            deps.pool, deps.finalizers, deps.cancellation_binder
                        ),
                        deadline=deadline,
                        cancellation=cancellation,
                        recovery=(
                            FilePublicationRecovery.RESUME
                            if reconcile
                            else FilePublicationRecovery.NEW
                        ),
                        recovery_deadline=recovery_deadline if reconcile else None,
                        owner_observes_result=True,
                    )
                except SoAITimeoutError:
                    if recovery_deadline is None or not deadline.expired():
                        raise
                    continue
                except (FilePublicationUncertainError, DestinationExistsError) as failure:
                    if uncertainty is None:
                        uncertainty = (
                            failure
                            if isinstance(failure, FilePublicationUncertainError)
                            else FilePublicationUncertainError(
                                "An occupied image destination prevented publication.",
                                cause=failure,
                            )
                        )
                    continue
            else:
                receipt = output.staged
            await checkpoint_image_publication(deps, progress, index, receipt)
    check_cancellation_deadline(
        cancellation.thread_event,
        (
            recovery_deadline
            if progress.execution.has_settled_studio_output and recovery_deadline
            else deadline
        ),
        operation="image-result-delivery",
    )
    if writer_timeout is not None:
        raise writer_timeout
    if uncertainty is not None:
        raise uncertainty
    if progress.execution.archived_outputs is not None and can_continue_studio_output(
        progress.execution.outcomes[0]
    ):
        return None
    incomplete = build_incomplete_image_failure(
        progress.execution.outcomes, progress.execution.output_count
    )
    if incomplete is not None:
        raise incomplete
    if progress.execution.policy is ImageExecutionPolicy.STUDIO:
        return None
    images: list[JSONValue] = []
    for output in progress.execution.produced_artifacts:
        if output.receipt is None:
            raise StateError("Public image delivery requires its saved private receipt.")
        image_bytes = await deps.read_receipt(
            output.receipt,
            resources=ImageFileOperationResources(
                deps.pool, deps.finalizers, deps.cancellation_binder
            ),
            maximum_bytes=recipe.resources.maximum_bytes,
            deadline=deadline,
            cancellation=cancellation,
            owner_observes_result=True,
        )
        images.append({"b64_json": encode_base64_ascii(image_bytes)})
    return {"created": int(epoch_seconds()), "data": images}
