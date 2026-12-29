"""SoAI - Studio request preparation and workspace-owned input capture [backend/features/studio/submission_inputs.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import StateError
from core.events.types_models_requests import InferenceRequestReceived
from core.media.image_contracts import (
    IMAGE_REQUEST_PARAMETER_ROLES,
    ImageEditIntent,
    ImageUpscaleIntent,
)
from core.media.image_request_delivery import (
    IMAGE_DELIVERY_FRAMING_FIELD,
    IMAGE_DELIVERY_PADDED_COVER,
    encode_image_delivery_field,
)
from core.openai.capability_requirements import resolve_image_operation_requirements
from core.orchestrator.protocols_lifecycle import InferenceAdmissionRequest
from core.runtime.request_context import RequestContext
from core.runtime.soai_identifiers import build_soai_id
from core.studio.admission_allowance import ImageAdmissionLease
from core.studio.admission_inputs import ImageAdmissionInputs, await_image_input_capture
from core.studio.image_capture import ImageInputCaptureRequest, ImageInputCaptureSource
from core.studio.image_file_resources import ImageFileOperationResources
from core.studio.input_assets import ImageTaskAssets
from core.studio.operation_deadline import ImageOperationDeadline
from core.studio.output_count import STUDIO_TOTAL_COUNT_FIELD
from core.studio.resource_budget import ImageResourceBudget, resolve_image_input_ipc_byte_limit
from core.studio.workspace_binding import ImageWorkspaceBinding
from core.tasks.execution_budget import earliest_execution_budget
from core.tasks.orchestration_context import OrchestrationContext
from core.tasks.task import Task
from core.tasks.type_catalog import TASK_TYPE_STUDIO_JOB
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict
from features.studio.dependencies import StudioSubmissionServiceDependencies

if TYPE_CHECKING:
    from core.media.image_contracts import ImageRequest
    from core.studio.original_edit_delivery import OriginalEditDelivery

__all__ = (
    "CapturedStudioInputs",
    "build_studio_admission_request",
    "capture_studio_inputs",
    "apply_studio_delivery",
)


@dataclass(frozen=True, slots=True)
class CapturedStudioInputs:
    workspace: ImageWorkspaceBinding
    inputs: ImageAdmissionInputs
    context: OrchestrationContext
    admission: ImageAdmissionLease | None = None
    interruption: asyncio.CancelledError | None = None


def build_studio_admission_request(
    requested: ImageRequest,
    context: RequestContext,
    *,
    task_id: str,
    cancellation_id: str,
    total_count: int | None = None,
    original_delivery: OriginalEditDelivery | None = None,
) -> InferenceAdmissionRequest:
    payload: JSONDict = {"_image_parameter_overrides": dict(requested.overrides)}
    if total_count is not None:
        payload[STUDIO_TOTAL_COUNT_FIELD] = total_count
    payload.update(
        {
            "model": requested.model,
            "_request_type": requested.operation,
            "stream": False,
            "response_format": "b64_json",
        }
    )
    for field, role in IMAGE_REQUEST_PARAMETER_ROLES:
        if role in requested.parameters:
            payload[field] = requested.parameters[role]
    delivery = encode_image_delivery_field(requested)
    payload.update(delivery)
    if isinstance(requested, ImageEditIntent) and (delivery or original_delivery is not None):
        payload[IMAGE_DELIVERY_FRAMING_FIELD] = (
            IMAGE_DELIVERY_PADDED_COVER if requested.mask is None else "cover"
        )
    if isinstance(requested, ImageUpscaleIntent):
        payload["images"] = [{"owned_input_index": 0}]
    else:
        payload["prompt"] = requested.prompt
        if isinstance(requested, ImageEditIntent):
            payload["images"] = [
                {"owned_input_index": index} for index in range(len(requested.references))
            ]
            if requested.mask is not None:
                payload["mask"] = {"owned_input_index": 0}
    capabilities, modalities = resolve_image_operation_requirements(requested.operation)
    return InferenceAdmissionRequest(
        request_context=context,
        payload=payload,
        task_type=TASK_TYPE_STUDIO_JOB,
        user_id=context.user_id,
        owner_type="http_request",
        owner_id=build_soai_id(("studio", "user", str(context.user_id))),
        cancellation_id=cancellation_id,
        metadata={},
        required_capabilities=capabilities,
        required_modalities=modalities,
        request_event_class=InferenceRequestReceived,
        request_source="webui_ws",
        delivery_mode="async",
        task_id=task_id,
        attach_reply_queue=False,
    )


def apply_studio_delivery(
    context: OrchestrationContext, requested: ImageRequest
) -> OrchestrationContext:
    if context.event is None:
        raise StateError("Studio delivery requires its inference event.")
    payload = {**context.request_payload, **encode_image_delivery_field(requested)}
    return replace(context, request_payload=payload, event=replace(context.event, payload=payload))


async def capture_studio_inputs(
    deps: StudioSubmissionServiceDependencies,
    task: Task,
    requested: ImageRequest,
    user: JSONDict,
    deadline: ImageOperationDeadline,
    cancellation: CancellationTokenProtocol,
    resources: ImageResourceBudget,
) -> CapturedStudioInputs:
    restored = deadline.restore_execution_budget(now_ms=epoch_ms())
    budget = earliest_execution_budget(
        task.require_orchestration_context().execution_budget, restored
    )
    if budget is None:
        raise StateError("Studio input preparation requires its original finite execution budget.")
    cancellation.raise_if_cancelled()
    if budget.deadline.expired():
        raise TimeoutError("Image preparation exceeded its accepted deadline.")
    async with asyncio.timeout_at(budget.deadline.deadline_monotonic):
        workspace = await deps.files.workspace(
            user, pool=deps.files.pool, deadline=budget.deadline, cancellation=cancellation
        )
        preparation = await deps.orchestration.planner.resolve_image_capture_preparation(
            task, task.require_orchestration_context()
        )
    policies = resources.capture_policies(
        preparation.policies,
        transport_bytes=resolve_image_input_ipc_byte_limit(deps.config),
        has_mask=isinstance(requested, ImageEditIntent) and requested.mask is not None,
    )
    if isinstance(requested, ImageEditIntent):
        references = requested.references
    elif isinstance(requested, ImageUpscaleIntent):
        references = (requested.source,)
    else:
        return CapturedStudioInputs(
            workspace.binding,
            ImageAdmissionInputs(preparation.candidates, policies, ImageTaskAssets(()), 0),
            preparation.context,
        )
    sources = tuple(
        ImageInputCaptureSource(
            workspace.scope,
            reference.workspace_path,
            "reference",
            index,
            expected_sha256=reference.expected_sha256,
            expected_root=workspace.binding.identity,
        )
        for index, reference in enumerate(references)
    )
    if isinstance(requested, ImageEditIntent) and requested.mask is not None:
        sources += (
            ImageInputCaptureSource(
                workspace.scope,
                requested.mask.workspace_path,
                "mask",
                0,
                expected_sha256=requested.mask.expected_sha256,
                expected_root=workspace.binding.identity,
            ),
        )
    admission = await deps.files.admission.acquire(budget.deadline)
    captured = False
    try:
        capture = deps.files.inputs.start_image_input_capture(
            ImageInputCaptureRequest(sources, policies),
            paths=deps.files.paths,
            resources=ImageFileOperationResources(
                deps.files.pool, deps.finalizers, deps.cancellation_binder
            ),
            owner_observes_result=True,
            deadline=budget.deadline,
            cancellation=cancellation,
        )
        outcome, interruption = await await_image_input_capture(capture, cancellation)
        inputs = ImageAdmissionInputs.from_capture(
            preparation.candidates,
            policies,
            outcome,
            deps.files.inputs.defer_image_capture_recovery,
        )
        captured = True
    finally:
        if not captured:
            admission.release()
    return CapturedStudioInputs(
        workspace.binding,
        inputs,
        preparation.context,
        admission,
        interruption,
    )
