"""SoAI - Private image settlement after owned producers stop [backend/orchestrator/execution/image_terminal_cleanup.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
from dataclasses import replace
from functools import partial

from core.concurrency.cancellation import CancellationToken
from core.concurrency.cancellation_cleanup import uncancel_then_cleanup, wait_for_task_completion
from core.concurrency.context import create_system_cancellation_id
from core.concurrency.deadlines import deadline_after
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.exceptions import NotFoundError, SoAIError, SoAITimeoutError, StateError
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import project_public_error
from core.files.commit_preconditions import FilePublicationRecovery
from core.logging.trace import get_logger
from core.media.image_outcome_fields import decode_image_failure, encode_image_failure
from core.studio.execution_policy import (
    resolve_task_image_execution,
    resolve_task_image_tracking_id,
)
from core.studio.image_artifacts import ImageProducedArtifact, ImagePublicationState
from core.studio.image_execution import ImageExecutionPolicy
from core.studio.image_file_resources import ImageFileOperationResources
from core.studio.image_publication import global_image_artifact
from core.studio.image_terminal_result import ImageTerminalResult
from core.studio.task_metadata import resolve_image_task_recipe
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.tasks.orchestration_authority import is_current_execution_attempt
from core.tasks.task import Task
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from orchestrator.execution.image_original_cleanup import reclaim_deleted_studio_original
from orchestrator.execution.image_output_adoption import reconcile_image_output_stage
from orchestrator.execution.image_result_checkpoints import write_image_result_checkpoint
from orchestrator.execution.image_result_dependencies import (
    ImageResultDependencies,
    ImageResultProgress,
    ImageResultSettlement,
)
from orchestrator.execution.image_result_publication import checkpoint_image_publication

__all__ = (
    "settle_image_private_resources",
    "settle_idle_image_private_resources",
    "settle_interrupted_image_task_resources",
)


LOGGER_NAME = "SoAI.orchestrator.execution.image_terminal_cleanup"
OPERATION_ORCHESTRATOR_IMAGE_TERMINAL_CLEANUP = "orchestrator.image_terminal_cleanup"


async def settle_idle_image_private_resources(deps: ImageResultDependencies, task: Task) -> None:
    try:
        if resolve_task_image_execution(task) is None:
            return
        current = task if task.status.is_terminal() else await deps.registry.get(task.task_id)
        if (
            current is None
            or not current.status.is_terminal()
            or not is_current_execution_attempt(task, current, allow_availability_updates=True)
        ):
            return
        terminal = ImageTerminalResult.from_dict(current.result)
        if terminal.owner_settlement_pending or terminal.settled:
            return
        if await deps.active_inferences.get(terminal.tracking_id) is None:
            await settle_image_private_resources(deps, current)
    except SoAIError as failure:
        _report_unresolved_cleanup(failure, task.task_id)


async def settle_interrupted_image_task_resources(
    deps: ImageResultDependencies, task: Task, *, reclaim_deleted_original: bool = False
) -> None:
    tracking_id = resolve_task_image_tracking_id(task)
    if tracking_id is not None and await deps.active_inferences.get(tracking_id) is None:
        await settle_image_private_resources(
            deps, task, reclaim_deleted_original=reclaim_deleted_original
        )


async def settle_image_private_resources(
    deps: ImageResultDependencies,
    expected_task: Task,
    processing: asyncio.Task[ImageResultSettlement] | None = None,
    *,
    reclaim_deleted_original: bool = False,
) -> None:
    if resolve_task_image_execution(expected_task) is None:
        return
    uncheckpointed_output = None
    if processing is not None:
        await wait_for_task_completion(processing, retain_resources_until_complete=True)
        if not processing.cancelled():
            failure = processing.exception()
            if failure is not None:
                _report_unresolved_cleanup(
                    coerce_to_soai_error(
                        failure, operation=OPERATION_ORCHESTRATOR_IMAGE_TERMINAL_CLEANUP
                    ),
                    expected_task.task_id,
                )
                return
            uncheckpointed_output = processing.result().uncheckpointed_output
    cleanup = spawn_tracked_task(
        _settle_image_private_resources(
            deps, expected_task, uncheckpointed_output, reclaim_deleted_original
        ),
        name="owned-image-private-settlement",
        cancellation_binder=deps.cancellation_binder,
        cancellation_id=create_system_cancellation_id("owned-image-private-settlement"),
        owner="owned-image-private-settlement",
        finalizer_tracker=deps.finalizers,
        owner_observes_result=True,
    )
    await uncancel_then_cleanup(cleanup, retain_resources_until_complete=True)


async def _settle_image_private_resources(
    deps: ImageResultDependencies,
    expected_task: Task,
    uncheckpointed_output: ImageProducedArtifact | None,
    reclaim_deleted_original: bool,
) -> None:
    try:
        async with AsyncExitStack() as authority:
            try:
                async with asyncio.timeout(LOCAL_IO_TIMEOUT_SEC):
                    await authority.enter_async_context(deps.assets_lease())
            except TimeoutError as failure:
                raise SoAITimeoutError(
                    "Image cleanup timed out waiting for private storage.", cause=failure
                ) from failure
            current = await deps.registry.get(expected_task.task_id, force_refresh=True)
            if current is None or not current.status.is_terminal():
                return
            terminal = ImageTerminalResult.from_dict(current.result)
            terminal.require_runtime_authority(
                resolve_task_image_tracking_id(expected_task) or "",
                resolve_task_image_execution(expected_task),
            )
            if uncheckpointed_output is not None:
                current = await reconcile_image_output_stage(deps, current, uncheckpointed_output)
                terminal = ImageTerminalResult.from_dict(current.result)
            reclaim_original = (
                reclaim_deleted_original
                and terminal.settled
                and bool(terminal.retained_original_indices)
                and await deps.database.can_reclaim_deleted_studio_original(
                    current.user_id, current.task_id
                )
            )
            if terminal.settled and not reclaim_original:
                return
            cancellation = CancellationToken(
                current.cancellation_id, owner="image-private-settlement"
            )
            progress = ImageResultProgress(current, terminal.execution, terminal.tracking_id)
            publication_failures: tuple[ErrorPublicPayload, ...] = ()
            if terminal.execution.has_workspace_publication_to_reconcile:
                publication_failures = await _reconcile_terminal_publications(
                    deps, progress, cancellation, terminal.cleanup_failures
                )
                terminal = ImageTerminalResult.from_dict(progress.task.result)
            if reclaim_original:
                await reclaim_deleted_studio_original(deps, progress, terminal, cancellation)
                return
            if terminal.resources_settled:
                desired = replace(
                    terminal,
                    owner_settlement_pending=bool(publication_failures),
                    cleanup_failures=publication_failures,
                )
            else:
                desired = await _release_terminal_assets(
                    deps, terminal, current.task_id, cancellation, publication_failures
                )
            await write_image_result_checkpoint(
                deps,
                progress,
                partial(
                    deps.database.record_image_terminal_settlement,
                    current.task_id,
                    terminal,
                    desired,
                ),
            )
    except SoAIError as failure:
        _report_unresolved_cleanup(failure, expected_task.task_id)


async def _release_terminal_assets(
    deps: ImageResultDependencies,
    terminal: ImageTerminalResult,
    task_id: str,
    cancellation: CancellationToken,
    publication_failures: tuple[ErrorPublicPayload, ...],
) -> ImageTerminalResult:
    deadline = deadline_after(LOCAL_IO_TIMEOUT_SEC)
    inputs = await deps.cleanup_inputs(
        terminal.assets,
        pool=deps.pool,
        deadline=deadline,
        cancellation=cancellation,
        retain_originals=terminal.retained_original_indices,
    )
    releasable = tuple(
        (position, output.staged)
        for position, output in enumerate(terminal.execution.produced_artifacts)
        if terminal.execution.policy is not ImageExecutionPolicy.STUDIO
        or output.publication is not ImagePublicationState.UNCERTAIN
    )
    stages = await deps.cleanup_private(
        tuple(receipt for _, receipt in releasable),
        frozenset(
            index
            for index, (position, _) in enumerate(releasable)
            if position in terminal.released_output_stages
        ),
        pool=deps.pool,
        deadline=deadline,
        cancellation=cancellation,
    )
    return replace(
        terminal,
        assets=inputs.assets,
        released_output_stages=terminal.released_output_stages
        | {releasable[index][0] for index in stages.released},
        owner_settlement_pending=not (inputs.complete and stages.complete)
        or terminal.execution.has_workspace_publication_to_reconcile,
        cleanup_failures=publication_failures
        + tuple(
            _cleanup_failure(failure, task_id, terminal.cleanup_failures)
            for failure in (inputs.failure, stages.failure)
            if failure is not None
        ),
    )


async def _reconcile_terminal_publications(
    deps: ImageResultDependencies,
    progress: ImageResultProgress,
    cancellation: CancellationToken,
    previous_failures: tuple[ErrorPublicPayload, ...],
) -> tuple[ErrorPublicPayload, ...]:
    recipe = resolve_image_task_recipe(progress.task.metadata, progress.execution)
    if recipe.publication_workspace is None:
        raise StateError("Studio publication recovery requires its accepted workspace.")
    resources = ImageFileOperationResources(deps.pool, deps.finalizers, deps.cancellation_binder)
    pending = tuple(
        output
        for output in progress.execution.produced_artifacts
        if output.publication is ImagePublicationState.UNCERTAIN
    )
    slot_seconds = LOCAL_IO_TIMEOUT_SEC / len(pending)
    failures: list[ErrorPublicPayload] = []
    for output in pending:
        cancellation.raise_if_cancelled()
        try:
            receipt = await deps.publish_output(
                progress.task.task_id,
                recipe.publication_workspace,
                global_image_artifact(progress.execution, output),
                resources=resources,
                deadline=deadline_after(slot_seconds),
                cancellation=cancellation,
                recovery=FilePublicationRecovery.VERIFY,
                owner_observes_result=True,
            )
        except NotFoundError:
            receipt = None
        except SoAIError as failure:
            failures.append(
                _cleanup_failure(
                    failure,
                    progress.task.task_id,
                    previous_failures,
                    output_index=progress.execution.global_output_index(output.index),
                )
            )
            continue
        await checkpoint_image_publication(deps, progress, output.index, receipt)
    return tuple(failures)


def _cleanup_failure(
    failure: SoAIError,
    task_id: str,
    previous_failures: tuple[ErrorPublicPayload, ...],
    *,
    output_index: int | None = None,
) -> ErrorPublicPayload:
    public_error = project_public_error(failure)
    if output_index is not None:
        public_error = replace(
            public_error, details={**(public_error.details or {}), "index": output_index}
        )
    retained = decode_image_failure(encode_image_failure(public_error))
    if retained not in previous_failures:
        _report_unresolved_cleanup(failure, task_id)
    return retained


def _report_unresolved_cleanup(failure: SoAIError, task_id: str) -> None:
    log_exception(
        get_logger(LOGGER_NAME),
        failure,
        message="Private image cleanup remains unresolved; its ownership records were retained.",
        operation=OPERATION_ORCHESTRATOR_IMAGE_TERMINAL_CLEANUP,
        details={"task_id": task_id},
        level="warning",
    )
