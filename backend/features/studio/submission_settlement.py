"""SoAI - Submission writer reconciliation and private loser reclamation [backend/features/studio/submission_settlement.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from core.concurrency.cancellation import CancellationToken, TaskCancelledError
from core.concurrency.cancellation_cleanup import wait_for_task_completion
from core.concurrency.context import create_system_cancellation_id
from core.concurrency.deadlines import deadline_after
from core.database.write_acceptance import completed_write_outcome
from core.errors.exception_logging import log_exception
from core.errors.exceptions import (
    ConfigurationError,
    ConflictError,
    DatabaseError,
    NotFoundError,
    PayloadTooLargeError,
    SecurityError,
    ServiceUnavailableError,
    SoAIError,
    SoAITimeoutError,
    ValidationError,
)
from core.errors.external_service_exception import ExternalServiceError
from core.errors.model_reference_error import ModelReferenceNotFoundError
from core.logging.trace import get_logger
from core.media.image_contracts import ImageUpscaleIntent
from core.media.image_request_errors import (
    build_image_request_validation_error,
    image_request_failure_role,
    image_source_failure_param,
)
from core.runtime.shutdown_errors import ServerShuttingDownError
from core.studio.admission_allowance import ImageAdmissionLease
from core.studio.inference_admission import StudioInferenceAdmissionResult
from core.studio.input_assets import ImageTaskAssets
from core.studio.lifecycle_logging import log_studio_lifecycle
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from features.studio.dependencies import StudioSubmissionServiceDependencies

if TYPE_CHECKING:
    from core.media.image_contracts import ImageRequest
    from core.tasks.task import Task

__all__ = (
    "build_studio_acceptance_deadline_error",
    "STUDIO_SUBMISSION_EXPECTED_FAILURES",
    "classify_studio_submission_failure",
    "reclaim_submission_inputs",
    "schedule_studio_input_reclamation",
    "settle_studio_submission_cancellation",
    "publish_studio_acceptance",
)


LOGGER_NAME = "SoAI.features.studio.submission_settlement"
OPERATION_STUDIO_SUBMISSION_CLEANUP = "studio.submission.cleanup"

STUDIO_SUBMISSION_EXPECTED_FAILURES = (
    ValidationError,
    NotFoundError,
    ConflictError,
    SecurityError,
    ConfigurationError,
    DatabaseError,
    PayloadTooLargeError,
    ExternalServiceError,
    SoAITimeoutError,
    ServiceUnavailableError,
    TimeoutError,
    TaskCancelledError,
    ServerShuttingDownError,
)


def build_studio_acceptance_deadline_error(exception: BaseException) -> SoAITimeoutError:
    failure = SoAITimeoutError("Studio acceptance exceeded its original deadline.", cause=exception)
    failure.public_message = "The image operation deadline expired. Retry with the same submission identity to check whether it was accepted."
    return failure


def _project_studio_failure_param(failure: SoAIError, requested: ImageRequest) -> None:
    param, details = failure.public_param, failure.public_details or {}
    if param is None:
        return
    role = image_request_failure_role(param, details)
    if param == "image":
        failure.public_param = image_source_failure_param(requested.operation, details)
    elif param == "size":
        failure.public_param = (
            "target" if isinstance(requested, ImageUpscaleIntent) else "parameters.width"
        )
    elif role is not None and role in requested.parameters:
        failure.public_param = f"parameters.{role}"
    elif param in requested.overrides:
        failure.public_param = f"overrides.{param}"


def classify_studio_submission_failure(exception: SoAIError, requested: ImageRequest) -> SoAIError:
    failure = exception
    if isinstance(failure, ModelReferenceNotFoundError):
        failure = build_image_request_validation_error(
            "The selected image model is not installed or available. Choose one of the image models listed in the Studio image context.",
            reason="image_model_unavailable",
        )
    _project_studio_failure_param(failure, requested)
    return failure


async def publish_studio_acceptance(
    deps: StudioSubmissionServiceDependencies, task: Task, assets: ImageTaskAssets
) -> None:
    try:
        log_studio_lifecycle(task, "accepted", get_logger(LOGGER_NAME))
        await deps.orchestration.notify_created(task)
    finally:
        if assets.inputs:
            await deps.files.inputs.acknowledge_image_capture(
                assets, pool=deps.files.pool, deadline=deadline_after(LOCAL_IO_TIMEOUT_SEC)
            )


async def reclaim_submission_inputs(
    deps: StudioSubmissionServiceDependencies,
    assets: ImageTaskAssets,
    writer: asyncio.Task[StudioInferenceAdmissionResult] | None,
    cancellation_id: str,
    admission: ImageAdmissionLease | None,
) -> None:
    try:
        await _reclaim_submission_inputs(deps, assets, writer, cancellation_id)
    finally:
        if admission is not None:
            admission.release()


async def _reclaim_submission_inputs(
    deps: StudioSubmissionServiceDependencies,
    assets: ImageTaskAssets,
    writer: asyncio.Task[StudioInferenceAdmissionResult] | None,
    cancellation_id: str,
) -> None:
    if not assets.inputs:
        return
    logger = get_logger(LOGGER_NAME)
    settled = False
    try:
        if writer is not None:
            await wait_for_task_completion(writer, retain_resources_until_complete=True)
            await completed_write_outcome(writer, deps.operation_status)
        async with deps.files.lease():
            if await deps.admissions.image_input_assets_are_adopted(assets):
                await deps.files.inputs.acknowledge_image_capture(
                    assets, pool=deps.files.pool, deadline=deadline_after(LOCAL_IO_TIMEOUT_SEC)
                )
                settled = True
                return
            result = await deps.files.cleanup(
                assets,
                pool=deps.files.pool,
                deadline=deadline_after(LOCAL_IO_TIMEOUT_SEC),
                cancellation=CancellationToken(cancellation_id),
            )
            settled = result.complete
            if result.failure is not None:
                log_exception(
                    logger,
                    result.failure,
                    message="Private Studio input cleanup remains unresolved.",
                    operation=OPERATION_STUDIO_SUBMISSION_CLEANUP,
                    details={
                        "cancellation_id": cancellation_id,
                        "remaining_assets": result.assets.to_dict(),
                    },
                    level="warning",
                )
    except (SoAIError, OSError) as exception:
        log_exception(
            logger,
            exception,
            message="Studio inputs were retained because non-adoption could not be established.",
            operation=OPERATION_STUDIO_SUBMISSION_CLEANUP,
            details={"cancellation_id": cancellation_id, "retained_assets": assets.to_dict()},
            level="warning",
        )
    finally:
        if not settled:
            deps.files.inputs.defer_image_capture_recovery(assets)


def schedule_studio_input_reclamation(
    deps: StudioSubmissionServiceDependencies,
    assets: ImageTaskAssets,
    writer: asyncio.Task[StudioInferenceAdmissionResult] | None,
    cancellation_id: str,
    admission: ImageAdmissionLease | None = None,
) -> None:
    started = False

    async def reclaim() -> None:
        nonlocal started
        started = True
        await reclaim_submission_inputs(deps, assets, writer, cancellation_id, admission)

    def release_unstarted() -> None:
        if not started:
            try:
                deps.files.inputs.defer_image_capture_recovery(assets)
            finally:
                if admission is not None:
                    admission.release()

    def finished(_task: asyncio.Task[None]) -> None:
        release_unstarted()

    if admission is not None:
        admission.hand_off()
    try:
        _ = spawn_tracked_task(
            reclaim(),
            name="studio-submission-input-settlement",
            logger=get_logger(LOGGER_NAME),
            cancellation_binder=deps.cancellation_binder,
            cancellation_id=create_system_cancellation_id("studio-submission-input-settlement"),
            owner="studio-submission-input-settlement",
            finalizer_tracker=deps.finalizers,
            done_callback=finished,
        )
    except (RuntimeError, SoAIError):
        release_unstarted()
        raise


async def settle_studio_submission_cancellation(
    deps: StudioSubmissionServiceDependencies,
    owner: asyncio.Task[StudioInferenceAdmissionResult],
    cancellation_id: str,
    *,
    deadline_expired: bool,
) -> None:
    await wait_for_task_completion(owner, retain_resources_until_complete=True)
    orchestration = deps.orchestration
    if (
        deadline_expired
        or orchestration.shutdown_event.is_set()
        or orchestration.quiescent_event.is_set()
    ):
        await orchestration.interrupt_scope(
            cancellation_id, "Image tool admission expired or was interrupted by the server."
        )
        return
    await orchestration.cancel_scope(cancellation_id, "Image tool admission was cancelled.")
