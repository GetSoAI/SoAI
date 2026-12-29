"""SoAI - Studio acceptance preparation and immutable recipes [backend/features/studio/submission_preparation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from core.errors.exceptions import ServiceUnavailableError, ValidationError
from core.media.image_request_errors import is_image_direct_delivery_unreachable
from core.runtime.shutdown_errors import SERVER_SHUTTING_DOWN_MESSAGE, ServerShuttingDownError
from core.studio.follow_up_upscale import StudioFollowUpAdmission, requested_follow_up_upscale
from core.studio.image_execution import ImageExecutionPolicy
from core.studio.recipe_provenance import build_studio_origin
from core.studio.resource_budget import ImageResourceBudget, resolve_image_input_ipc_byte_limit
from core.tasks.admission_authority import TaskAdmissionAuthority
from features.studio.submission_inputs import apply_studio_delivery

if TYPE_CHECKING:
    from core.concurrency.cancellation import CancellationToken
    from core.media.image_contracts import ImageRequest
    from core.orchestrator.protocols_lifecycle import InferenceAdmissionRequest
    from core.studio.delivery_encoding import StudioDeliveryEncoding
    from core.studio.execution_preparation import ImagePreparedExecution
    from core.studio.operation_deadline import ImageOperationDeadline
    from core.studio.original_edit_delivery import OriginalEditDelivery
    from core.studio.submission import StudioSubmissionRecord
    from core.tasks.execution_budget import ExecutionBudget
    from core.tasks.task import Task
    from core.tool_calls.current_tool_call import CurrentToolCallIdentity
    from core.types.json import JSONDict
    from features.studio.dependencies import StudioSubmissionServiceDependencies
    from features.studio.submission_inputs import CapturedStudioInputs

__all__ = (
    "StudioSubmissionContext",
    "StudioSubmissionPreparation",
    "prepare_studio_execution",
    "prepare_studio_submission",
)


@dataclass(frozen=True, slots=True)
class StudioSubmissionContext:
    admission: InferenceAdmissionRequest
    requested: ImageRequest
    user: JSONDict
    submission: StudioSubmissionRecord
    deadline: ImageOperationDeadline
    budget: ExecutionBudget
    cancellation: CancellationToken
    provenance_references: JSONDict
    tool_call_identity: CurrentToolCallIdentity | None
    execution_duration_ms: int
    delivery_encoding: StudioDeliveryEncoding | None = None
    original_delivery: OriginalEditDelivery | None = None


@dataclass(frozen=True, slots=True)
class StudioSubmissionPreparation:
    task: Task
    authority: TaskAdmissionAuthority
    provenance: JSONDict
    resources: ImageResourceBudget


async def prepare_studio_submission(
    deps: StudioSubmissionServiceDependencies,
    context: StudioSubmissionContext,
) -> StudioSubmissionPreparation:
    admission = context.admission
    requested = context.requested
    submission = context.submission
    budget = context.budget
    async with asyncio.timeout_at(budget.deadline.deadline_monotonic):
        runtime = await deps.runtime_instance()
    if runtime is None:
        failure = ServiceUnavailableError(
            "The current server image context is unavailable. Retry after startup."
        )
        failure.public_message = failure.message
        raise failure
    submission.require_current_runtime(runtime.runtime_id)
    authority = TaskAdmissionAuthority(
        runtime.runtime_id, deps.orchestration.shutdown_event, deps.orchestration.quiescent_event
    )
    if authority.shutdown_event.is_set() or authority.quiescent_event.is_set():
        raise ServerShuttingDownError(SERVER_SHUTTING_DOWN_MESSAGE)
    async with asyncio.timeout_at(budget.deadline.deadline_monotonic):
        provenance = (
            await deps.tasks.resolve_studio_recipe_provenance(
                admission.user_id, requested, context.provenance_references
            )
            if context.provenance_references
            else None
        )
        provenance = {
            **(provenance or {"references": {}}),
            "origin": build_studio_origin(
                context.tool_call_identity, tool=submission.namespace == "studio_tool"
            ),
        }
        task = await deps.orchestration.prepare_request(admission)
    task = task.with_orchestration_context(
        replace(task.require_orchestration_context(), execution_budget=budget)
    )
    return StudioSubmissionPreparation(
        task, authority, provenance, ImageResourceBudget.from_config(deps.config)
    )


async def prepare_studio_execution(
    deps: StudioSubmissionServiceDependencies,
    context: StudioSubmissionContext,
    preparation: StudioSubmissionPreparation,
    captured: CapturedStudioInputs,
) -> tuple[ImageRequest, ImagePreparedExecution]:
    original = context.original_delivery
    requested = (
        context.requested
        if original is None
        else original.resolve(context.requested, captured.inputs.assets)
    )

    async def prepare(request: ImageRequest) -> ImagePreparedExecution:
        execution_context = (
            captured.context
            if original is None
            else apply_studio_delivery(captured.context, request)
        )
        follow_up = None
        if (upscale := requested_follow_up_upscale(request)) is not None:
            async with asyncio.timeout_at(context.budget.deadline.deadline_monotonic):
                capabilities = (
                    await deps.orchestration.planner.resolve_studio_image_tool_capabilities(
                        upscale_model=upscale.model
                    )
                )
            follow_up = StudioFollowUpAdmission(
                upscale, capabilities, resolve_image_input_ipc_byte_limit(deps.config)
            )
        return await deps.orchestration.prepare_execution(
            preparation.task.with_orchestration_context(execution_context),
            captured.inputs,
            runtime_id=preparation.authority.runtime_id,
            deadline=context.deadline,
            policy=ImageExecutionPolicy.STUDIO,
            resources=preparation.resources,
            cancellation=context.cancellation,
            follow_up=follow_up,
        )

    try:
        return requested, await prepare(requested)
    except ValidationError as failure:
        if (
            original is None
            or original.upscaler_model is not None
            or not is_image_direct_delivery_unreachable(failure)
        ):
            raise
    requested = original.resolve(context.requested, captured.inputs.assets, use_sharp=True)
    return requested, await prepare(requested)
