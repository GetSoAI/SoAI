"""SoAI - Staged image output adoption and proven rollback [backend/orchestrator/execution/image_output_adoption.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import partial

from core.concurrency.cancellation import CancellationToken
from core.concurrency.deadlines import deadline_after
from core.database.operation_status import DatabaseOperationStatusValue
from core.errors.exceptions import SoAIError, StateError
from core.files.commit_receipt import FileCleanupIncompleteError
from core.studio.execution_policy import (
    resolve_task_image_execution,
    resolve_task_image_tracking_id,
)
from core.studio.image_artifacts import ImageProducedArtifact
from core.tasks.task import Task
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from orchestrator.execution.image_result_checkpoints import (
    ImageCheckpointRejectedError,
    reload_image_settlement_owner,
    write_image_result_checkpoint,
)
from orchestrator.execution.image_result_dependencies import (
    ImageResultDependencies,
    ImageResultProgress,
)

__all__ = ("checkpoint_image_output_stage", "reconcile_image_output_stage")


async def checkpoint_image_output_stage(
    deps: ImageResultDependencies,
    progress: ImageResultProgress,
    output: ImageProducedArtifact,
    *,
    cancellation_id: str,
) -> None:
    progress.uncheckpointed_output = output
    async with deps.assets_lease():
        try:
            await write_image_result_checkpoint(
                deps,
                progress,
                partial(
                    deps.database.stage_image_output,
                    progress.task.task_id,
                    progress.tracking_id,
                    progress.execution,
                    output,
                ),
            )
        except SoAIError as failure:
            if not isinstance(
                failure, ImageCheckpointRejectedError
            ) and progress.write_outcome not in {
                DatabaseOperationStatusValue.FAILED,
                DatabaseOperationStatusValue.SKIPPED,
                DatabaseOperationStatusValue.NOT_COMMITTED,
            }:
                raise
            current = await deps.registry.get(progress.task.task_id, force_refresh=True)
            execution = resolve_task_image_execution(current) if current is not None else None
            if (
                current is not None
                and execution is not None
                and any(
                    recorded.staged == output.staged for recorded in execution.produced_artifacts
                )
            ):
                progress.uncheckpointed_output = None
                owned = await reload_image_settlement_owner(deps, progress.task)
                owned_execution = resolve_task_image_execution(owned) if owned is not None else None
                if owned is not None and owned_execution is not None:
                    progress.task = owned
                    progress.execution = owned_execution
                    return
                raise
            cleanup = await deps.cleanup_private(
                (output.staged,),
                frozenset(),
                pool=deps.pool,
                deadline=deadline_after(LOCAL_IO_TIMEOUT_SEC),
                cancellation=CancellationToken(cancellation_id, owner="image-stage-rollback"),
            )
            if not cleanup.complete:
                raise FileCleanupIncompleteError(
                    "An unadopted image output could not be reclaimed.",
                    cause=cleanup.failure,
                    details={"retained_paths": [output.staged.destination_path]},
                ) from cleanup.failure
            progress.uncheckpointed_output = None
            raise
        if not any(
            recorded.staged == output.staged for recorded in progress.execution.produced_artifacts
        ):
            raise StateError("Image output checkpoint did not retain its staged receipt.")
        progress.uncheckpointed_output = None


async def reconcile_image_output_stage(
    deps: ImageResultDependencies,
    expected_task: Task,
    output: ImageProducedArtifact,
) -> Task:
    async with deps.assets_lease():
        current = await reload_image_settlement_owner(deps, expected_task)
        execution = resolve_task_image_execution(current) if current is not None else None
        tracking_id = resolve_task_image_tracking_id(current) if current is not None else None
        if current is None or execution is None or tracking_id is None:
            raise StateError(
                "Uncheckpointed image output requires its retained settlement owner.",
                details={"retained_output": output.to_dict()},
            )
        if any(recorded.staged == output.staged for recorded in execution.produced_artifacts):
            return current
        progress = ImageResultProgress(current, execution, tracking_id)
        try:
            await checkpoint_image_output_stage(
                deps, progress, output, cancellation_id=current.cancellation_id
            )
        except SoAIError as failure:
            if progress.uncheckpointed_output is not None:
                raise FileCleanupIncompleteError(
                    "Image output adoption still requires writer reconciliation.",
                    cause=failure,
                    details={"retained_output": output.to_dict()},
                ) from failure
        return progress.task
