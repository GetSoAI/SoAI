"""SoAI - Durable acceptance of prepared Studio submissions [backend/features/studio/submission_acceptance.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup, wait_for_task_completion
from core.concurrency.context import create_system_cancellation_id
from core.database.operation_status import DatabaseOperationStatusValue
from core.database.write_acceptance import completed_write_outcome
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.logging.trace import get_logger
from core.media.image_request_errors import build_image_request_validation_error
from core.state.errors import DatabaseTimeoutError, DatabaseWriteAcceptanceUnresolvedError
from core.studio.admission_inputs import ImageAdmissionInputs
from core.studio.execution_policy import build_accepted_image_task
from core.studio.image_recipe import ImageRecipeRecord
from core.studio.inference_admission import (
    StudioInferenceAdmissionRequest,
    StudioInferenceAdmissionResult,
)
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.types.dict import freeze_json_dict
from core.validation.strict_numbers import require_positive_int_strict
from core.workspaces.user_workspace_path import (
    require_user_record_workspace_path,
    user_workspace_gate,
)
from features.studio.dependencies import StudioSubmissionServiceDependencies
from features.studio.submission_inputs import capture_studio_inputs
from features.studio.submission_preparation import (
    StudioSubmissionContext,
    prepare_studio_execution,
    prepare_studio_submission,
)
from features.studio.submission_settlement import (
    STUDIO_SUBMISSION_EXPECTED_FAILURES,
    build_studio_acceptance_deadline_error,
    classify_studio_submission_failure,
    publish_studio_acceptance,
    schedule_studio_input_reclamation,
)

__all__ = ("accept_new_studio_submission",)

LOGGER_NAME = "SoAI.features.studio.submission_acceptance"
OPERATION_STUDIO_SUBMISSION_ACCEPT = "studio.submission.accept"


async def accept_new_studio_submission(
    deps: StudioSubmissionServiceDependencies,
    context: StudioSubmissionContext,
) -> StudioInferenceAdmissionResult:
    admission = context.admission
    submission = context.submission
    cancellation = context.cancellation
    budget = context.budget
    inputs: ImageAdmissionInputs | None = None
    writer: asyncio.Task[StudioInferenceAdmissionResult] | None = None
    admission_lease = None
    committed = False
    try:
        preparation = await prepare_studio_submission(deps, context)
        authority = preparation.authority
        captured = await capture_studio_inputs(
            deps,
            preparation.task,
            context.requested,
            context.user,
            context.deadline,
            cancellation,
            preparation.resources,
        )
        inputs = captured.inputs
        admission_lease = captured.admission
        if captured.interruption is not None:
            raise captured.interruption
        cancellation.raise_if_cancelled()
        requested, prepared = await prepare_studio_execution(deps, context, preparation, captured)
        recipe = ImageRecipeRecord(
            requested,
            freeze_json_dict(prepared.task.require_orchestration_context().request_payload),
            prepared.accepted_candidates,
            preparation.resources,
            captured.workspace,
            freeze_json_dict(preparation.provenance),
            requested_delivery_encoding=context.delivery_encoding,
            original_delivery=context.original_delivery,
            default_delivery_format=(
                "image/jpeg"
                if submission.namespace == "studio" and context.delivery_encoding is None
                else None
            ),
        )
        task = build_accepted_image_task(
            prepared.task,
            recipe,
            prepared.assets,
            context.deadline,
            execution_duration_ms=context.execution_duration_ms,
            metadata={"studio_submission": submission.to_dict()},
        )
        assets = prepared.assets
        interruption: asyncio.CancelledError | TimeoutError | None = None
        request = StudioInferenceAdmissionRequest(
            deps.orchestration.build_inference(task),
            require_positive_int_strict(
                context.user.get("identity_revision"),
                error_message="Studio account has no current identity revision.",
            ),
            require_user_record_workspace_path(context.user),
            budget.deadline,
            cancellation,
        )
        async with AsyncExitStack() as adoption:
            await adoption.enter_async_context(
                user_workspace_gate(deps.user_workspace_locks, admission.user_id, budget.deadline)
            )
            if assets.inputs:
                async with asyncio.timeout_at(budget.deadline.deadline_monotonic):
                    await adoption.enter_async_context(deps.files.lease())
            cancellation.raise_if_cancelled()
            if budget.deadline.expired():
                raise build_image_request_validation_error(
                    "The image deadline expired before acceptance. Submit a new request.",
                    reason="image_deadline_expired",
                )
            writer = spawn_tracked_task(
                deps.admissions.accept_studio_inference_task(request, authority),
                name="studio-submission-writer",
                cancellation_binder=deps.cancellation_binder,
                cancellation_id=create_system_cancellation_id("studio-submission-writer"),
                owner="studio-submission-writer",
                finalizer_tracker=deps.finalizers,
                owner_observes_result=True,
            )
            try:
                async with asyncio.timeout_at(budget.deadline.deadline_monotonic):
                    result = await asyncio.shield(writer)
            except DatabaseTimeoutError as exception:
                if (
                    await completed_write_outcome(writer, deps.operation_status)
                    is DatabaseOperationStatusValue.COMMITTED
                ):
                    raise DatabaseWriteAcceptanceUnresolvedError(
                        "The Studio writer committed without its acceptance result.",
                        cause=exception,
                    ) from exception
                raise
            except (asyncio.CancelledError, TimeoutError) as exception:
                cancellation.cancel("Studio acceptance was interrupted.")
                await wait_for_task_completion(writer, retain_resources_until_complete=True)
                if writer.cancelled() or writer.exception() is not None:
                    raise
                result = writer.result()
                interruption = exception
            committed = result.created
        if committed:
            await uncancel_then_cleanup(
                publish_studio_acceptance(deps, task, assets),
                retain_resources_until_complete=True,
                propagate_cancellation=True,
            )
        if interruption is not None:
            raise interruption
        return result
    except asyncio.CancelledError:
        cancellation.cancel("Studio submission cancelled by its owner.")
        raise
    except Exception as exception:
        failure = classify_studio_submission_failure(
            (
                build_studio_acceptance_deadline_error(exception)
                if isinstance(exception, TimeoutError)
                else coerce_to_soai_error(
                    exception,
                    operation=OPERATION_STUDIO_SUBMISSION_ACCEPT,
                    trace_id=admission.request_context.trace_id,
                )
            ),
            context.requested,
        )
        cleanup_incomplete = (failure.details or {}).get("cleanup_incomplete") is True
        if cleanup_incomplete or not isinstance(exception, STUDIO_SUBMISSION_EXPECTED_FAILURES):
            log_exception(
                get_logger(LOGGER_NAME),
                failure,
                message=(
                    "Unaccepted Studio inputs require reconciliation."
                    if cleanup_incomplete
                    else "Studio submission preparation failed."
                ),
                operation=OPERATION_STUDIO_SUBMISSION_ACCEPT,
                details={"task_id": admission.task_id},
                level="warning" if cleanup_incomplete else "error",
            )
        if failure is exception:
            raise
        raise failure from exception
    finally:
        try:
            if inputs is not None and inputs.assets.owned_receipts and not committed:
                schedule_studio_input_reclamation(
                    deps, inputs.assets, writer, cancellation.cancellation_id, admission_lease
                )
        finally:
            if admission_lease is not None:
                admission_lease.release_if_retained()
