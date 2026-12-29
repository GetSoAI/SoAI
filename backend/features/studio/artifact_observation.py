"""SoAI - Conditional Studio receipt observations [backend/features/studio/artifact_observation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
from typing import TYPE_CHECKING

from core.concurrency.cancellation import TaskCancelledError
from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.context import create_system_cancellation_id
from core.database.write_acceptance import completed_write_outcome
from core.errors.exceptions import SecurityError, SoAIError
from core.errors.public_projection import project_public_error
from core.studio.artifact_refresh import (
    StudioArtifactObservation,
    StudioArtifactObservationsWrite,
    StudioArtifactOwner,
    StudioOutputRefresh,
    StudioOutputRefreshOutcome,
    build_studio_verification_timeout,
    classify_receipt_observation,
    missing_artifact,
    studio_artifact_record_changed,
)
from core.studio.execution_policy import (
    resolve_task_image_execution,
    resolve_task_image_tracking_id,
)
from core.studio.image_artifacts import ImageArtifactAvailability
from core.studio.image_publication import validate_image_publication_receipt
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.tasks.task_lock_control import load_task_with_drop_control, task_lock_control
from core.timing.epoch import epoch_ms

if TYPE_CHECKING:
    from core.concurrency.cancellation import CancellationToken
    from core.concurrency.deadlines import MonotonicDeadline
    from core.files.commit_receipt import FileCommitReceipt
    from core.studio.image_artifacts import ImageProducedArtifact
    from features.studio.dependencies import StudioArtifactServiceDependencies

__all__ = ("commit_studio_artifact_observations", "verify_studio_saved_outputs")


async def commit_studio_artifact_observations(
    deps: StudioArtifactServiceDependencies,
    owner: StudioArtifactOwner,
    observations: tuple[StudioArtifactObservation, ...],
    deadline: MonotonicDeadline,
) -> StudioArtifactObservationsWrite:
    expected = owner.execution
    async with AsyncExitStack() as locks:
        control = None
        async with asyncio.timeout_at(deadline.deadline_monotonic):
            if any(
                observation.output.index >= expected.global_output_index(0)
                for observation in observations
            ):
                control = await locks.enter_async_context(
                    task_lock_control(deps.registry, owner.task_id)
                )
                current = await load_task_with_drop_control(deps.registry, control, owner.task_id)
                if expected.archived_outputs is None:
                    if (
                        current is None
                        or current.user_id != owner.user_id
                        or "image_record_rejected" in current.metadata
                    ):
                        raise studio_artifact_record_changed()
                    execution = resolve_task_image_execution(current)
                    if (
                        execution is None
                        or not expected.matches_attempt_authority(execution)
                        or not expected.matches_checkpoint_allowing_availability(execution)
                        or owner.tracking_id != resolve_task_image_tracking_id(current)
                    ):
                        raise studio_artifact_record_changed()
        if deadline.expired():
            raise build_studio_verification_timeout()
        writer = spawn_tracked_task(
            deps.database.record_studio_artifact_observations(
                owner.task_id, owner.user_id, owner.tracking_id, expected, observations, deadline
            ),
            name="studio-artifact-observations",
            cancellation_binder=deps.cancellation_binder,
            cancellation_id=create_system_cancellation_id("studio-artifact-observations"),
            owner="studio-artifact-observations",
            finalizer_tracker=deps.finalizers,
            owner_observes_result=True,
        )
        try:
            committed = await uncancel_then_cleanup(writer, retain_resources_until_complete=True)
        except SoAIError:
            await completed_write_outcome(writer, deps.operation_status)
            raise
        if committed.execution is not None:
            async with asyncio.timeout_at(deadline.deadline_monotonic):
                refreshed = await deps.registry.get(owner.task_id, force_refresh=True)
            if refreshed is None or resolve_task_image_execution(refreshed) != committed.execution:
                raise studio_artifact_record_changed()
            if control is not None and refreshed.status.is_terminal():
                control.request_drop_after_exit()
        return committed


async def verify_studio_saved_outputs(
    deps: StudioArtifactServiceDependencies,
    owner: StudioArtifactOwner,
    outputs: tuple[ImageProducedArtifact, ...],
    deadline: MonotonicDeadline,
    cancellation: CancellationToken,
) -> dict[int, StudioOutputRefresh]:
    results: dict[int, StudioOutputRefresh] = {}
    for output in outputs:
        if deadline.expired():
            results[output.index] = _verification_failure(
                output.index,
                build_studio_verification_timeout(),
                StudioOutputRefreshOutcome.NOT_STARTED,
            )
            continue
        cancellation.raise_if_cancelled()
        receipt = output.receipt
        if receipt is None:
            raise missing_artifact()
        validate_image_publication_receipt(
            owner.task_id, owner.execution.policy, owner.workspace, output, receipt
        )
        try:
            results[output.index] = await _verify_saved_output(
                deps, owner, output, receipt, deadline, cancellation
            )
        except (TaskCancelledError, SecurityError):
            raise
        except TimeoutError:
            results[output.index] = _verification_failure(
                output.index, build_studio_verification_timeout()
            )
        except SoAIError as exception:
            results[output.index] = _verification_failure(output.index, exception)
    return results


async def _verify_saved_output(
    deps: StudioArtifactServiceDependencies,
    owner: StudioArtifactOwner,
    output: ImageProducedArtifact,
    receipt: FileCommitReceipt,
    deadline: MonotonicDeadline,
    cancellation: CancellationToken,
) -> StudioOutputRefresh:
    async with AsyncExitStack() as lock:
        async with asyncio.timeout_at(deadline.deadline_monotonic):
            await lock.enter_async_context(deps.read_locks.lock((owner.task_id, output.index)))
            try:
                await deps.check_receipt(
                    receipt,
                    resources=deps.file_resources,
                    deadline=deadline,
                    cancellation=cancellation,
                )
            except SoAIError as exception:
                availability = classify_receipt_observation(exception)
                if availability is None:
                    raise
            else:
                availability = ImageArtifactAvailability.AVAILABLE
        observation = StudioArtifactObservation(output, availability, epoch_ms())
        committed = await commit_studio_artifact_observations(deps, owner, (observation,), deadline)
    if output.index not in committed.indices:
        raise studio_artifact_record_changed()
    return StudioOutputRefresh(output.index, StudioOutputRefreshOutcome.OBSERVED, receipt=receipt)


def _verification_failure(
    index: int,
    failure: SoAIError,
    outcome: StudioOutputRefreshOutcome = StudioOutputRefreshOutcome.INCONCLUSIVE,
) -> StudioOutputRefresh:
    return StudioOutputRefresh(index, outcome, project_public_error(failure))
