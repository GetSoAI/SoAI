"""SoAI - Exact image prompt budgets before durable acceptance [backend/orchestrator/control/image_prompt_preflight.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Coroutine, Mapping
from dataclasses import dataclass, replace

from core.concurrency.cancellation_cleanup import wait_for_task_completion
from core.concurrency.context import create_system_cancellation_id
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import (
    PayloadTooLargeError,
    ServiceUnavailableError,
    SoAIError,
    StateError,
    ValidationError,
)
from core.media import image_request_delivery
from core.media.image_contracts import ImageGeometry
from core.media.image_delivery_geometry import padding_for_image_upscale
from core.media.image_request_errors import (
    build_image_request_validation_error,
    build_image_service_unavailable_error,
)
from core.models.model_context import ModelContext, image_artifact_evidence
from core.models.model_info_fields import coerce_plugin_name
from core.models.source_identifier import resolve_source_model_id
from core.runtime.request_context import RequestContext
from core.studio.accepted_candidate import ImageAcceptedCandidate
from core.studio.admission_allowance import ImageAdmissionAllowance
from core.studio.execution_preparation import ImagePreparedExecution
from core.studio.image_attempt_authority import ImageAttemptAuthority
from core.studio.image_file_resources import ImageFileOperationResources
from core.studio.resource_budget import ImageResourceBudget
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.strict_integer import is_strict_int
from core.validation.strict_numbers import require_non_negative_int_strict
from orchestrator.control.image_submission_preparation import (
    ImageSubmissionPreparationDependencies,
)
from orchestrator.execution.image_prompt_budgets import (
    build_image_prompt_counts,
    validate_image_prompt_count,
)
from orchestrator.image_candidate_contracts import (
    ImageCandidateDescriptor,
    resolve_image_candidate_descriptor,
    resolve_image_candidate_profile,
)
from orchestrator.image_execution_qualification import (
    borrow_unchanged_image_worker,
    require_local_image_execution_declaration,
)
from orchestrator.image_request_payload import build_image_role_payload, prepare_image_input_payload

__all__ = ("ImagePromptPreflight", "preflight_image_prompts")


@dataclass(frozen=True, slots=True)
class ImagePromptPreflight:
    passing: tuple[str, ...]
    failure: SoAIError | None


def _contract_changed() -> SoAIError:
    return build_image_request_validation_error(
        "The image model changed while its prompt was checked. Rediscover models and submit again.",
        reason="image_contract_changed",
    )


def _require_current(
    candidate: ImageAcceptedCandidate, info: JSONDict | None
) -> tuple[JSONDict, ImageCandidateDescriptor]:
    snapshot = candidate.snapshot
    if info is None:
        raise _contract_changed()
    if (
        info.get("universal_id") != snapshot.universal_id
        or coerce_plugin_name(info) != candidate.plugin_name
        or resolve_source_model_id(info) != snapshot.source_model_id
    ):
        raise _contract_changed()
    descriptor = resolve_image_candidate_descriptor(info, snapshot.binding.operation)
    declaration = require_local_image_execution_declaration(info)
    if (
        descriptor.fingerprint != snapshot.binding.descriptor_fingerprint
        or declaration.artifact_revision != snapshot.artifact_revision
        or declaration.artifact_checksums != snapshot.artifact_checksums
        or declaration.pipeline_implementation != snapshot.pipeline_implementation
    ):
        raise _contract_changed()
    return info, descriptor


async def _count(
    operation: Coroutine[None, None, JSONDict],
    resources: ImageFileOperationResources,
    deadline: MonotonicDeadline,
) -> JSONDict:
    call = spawn_tracked_task(
        operation,
        name="image-prompt-preflight",
        cancellation_binder=resources.cancellation_binder,
        cancellation_id=create_system_cancellation_id("image-prompt-preflight"),
        owner="image-prompt-preflight",
        finalizer_tracker=resources.finalizers,
        owner_observes_result=True,
    )
    try:
        async with asyncio.timeout_at(deadline.deadline_monotonic):
            return await asyncio.shield(call)
    except (TimeoutError, asyncio.CancelledError):
        call.cancel()
        await wait_for_task_completion(call, retain_resources_until_complete=True)
        raise


async def _preflight_candidate(
    deps: ImageSubmissionPreparationDependencies,
    candidate: ImageAcceptedCandidate,
    payload: JSONDict,
    input_payload: JSONDict,
    request_context: RequestContext,
    *,
    info: JSONDict,
    descriptor: ImageCandidateDescriptor,
    resources: ImageFileOperationResources,
    allowance: ImageAdmissionAllowance,
    deadline: MonotonicDeadline,
) -> None:
    snapshot = candidate.snapshot
    if candidate.resolved_parameters is None:
        raise StateError("Image prompt preflight lost its resolved parameter roles.")
    bound_payload = build_image_role_payload(
        payload, candidate.resolved_parameters, snapshot.source_model_id
    )
    bound_payload.update(input_payload)
    counts = build_image_prompt_counts(descriptor.operation, bound_payload)
    candidate_transport = bool(input_payload) and (
        descriptor.operation.upscale is not None
        or image_request_delivery.uses_studio_edit_canvas(descriptor.operation, payload)
    )
    if not counts and not candidate_transport:
        return
    async with borrow_unchanged_image_worker(deps.plugin_manager, candidate.plugin_name) as (
        plugin,
        worker,
    ):
        path = info.get("path")
        model_context = ModelContext(
            universal_id=snapshot.universal_id,
            source_model_id=snapshot.source_model_id,
            plugin=candidate.plugin_name,
            model_path=path if isinstance(path, str) else None,
            parameters=dict(candidate.parameters),
            artifact_evidence=image_artifact_evidence(info),
        )
        if candidate_transport:
            generation = require_non_negative_int_strict(
                worker,
                error_message="The qualified image plugin has no current worker generation.",
            )
            authority = ImageAttemptAuthority.create(replace(snapshot, lifecycle_epoch=generation))
            bound_payload["_image_execution"] = authority.to_dict()
            await run_joined_thread_call(
                plugin.validate_image_request_size,
                bound_payload,
                request_context,
                model_context,
                pool=resources.pool,
                admission_deadline=deadline,
                task_name="image-input-transport-preflight",
                retain_resources_until_complete=True,
            )
        if not counts or descriptor.operation.upscale is not None:
            return
        if not plugin.SUPPORTS_PROMPT_TOKEN_COUNTING:
            raise build_image_service_unavailable_error(
                "The image backend cannot verify prompts with its declared tokenizer. Update the plugin or select another qualified image model.",
                param="prompt",
                reason="image_tokenizer_unavailable",
            )
        for count in counts:
            lease = await allowance.acquire(deadline)
            try:
                warm_lease = (
                    deps.capacity.try_acquire_plugin_slot(candidate.plugin_name, model_info=info)
                    if info.get("execution_concurrency_limit") == 1
                    else None
                )
                try:
                    response = await _count(
                        plugin.count_prompt_tokens(
                            count.to_payload(
                                descriptor.operation,
                                snapshot.source_model_id,
                                runtime="warm" if warm_lease is not None else "cold",
                                inputs=bound_payload,
                            ),
                            request_context,
                            model_context,
                        ),
                        resources,
                        deadline,
                    )
                finally:
                    if warm_lease is not None:
                        warm_lease.release()
                if (
                    warm_lease is not None
                    and is_json_dict(response)
                    and response.get("precision") == "unsupported"
                    and response.get("reason") == "image_warm_runtime_unavailable"
                ):
                    response = await _count(
                        plugin.count_prompt_tokens(
                            count.to_payload(
                                descriptor.operation,
                                snapshot.source_model_id,
                                runtime="cold",
                                inputs=bound_payload,
                            ),
                            request_context,
                            model_context,
                        ),
                        resources,
                        deadline,
                    )
            finally:
                lease.release()
            validate_image_prompt_count(count, response)


async def preflight_image_prompts(
    deps: ImageSubmissionPreparationDependencies,
    prepared: ImagePreparedExecution,
    *,
    resources: ImageFileOperationResources,
    allowance: ImageAdmissionAllowance,
    deadline: MonotonicDeadline,
    input_budget: ImageResourceBudget,
    cancellation: CancellationTokenProtocol,
) -> ImagePromptPreflight:
    context = prepared.task.require_orchestration_context()
    if context.event is None:
        raise StateError("Image prompt preflight requires its inference event.")
    payload = dict(context.request_payload)
    unframed_inputs: JSONDict | None = None
    passing: list[str] = []
    failure: SoAIError | None = None
    information = deps.queue.orchestrator_deps.model_information_service
    for candidate in prepared.accepted_candidates:
        cancellation.raise_if_cancelled()
        if deadline.expired():
            raise TimeoutError("Image prompt preflight exceeded its admission deadline.")
        async with asyncio.timeout_at(deadline.deadline_monotonic):
            info, descriptor = _require_current(
                candidate, await information.model_get_info(candidate.snapshot.universal_id)
            )
            try:
                candidate_inputs: JSONDict = {}
                operation = descriptor.operation
                canvas = edit_geometry = None
                if image_request_delivery.uses_studio_edit_canvas(operation, payload):
                    parameters: Mapping[str, JSONValue] = candidate.resolved_parameters or {}
                    width, height = parameters.get("width"), parameters.get("height")
                    if not is_strict_int(width) or not is_strict_int(height):
                        raise StateError("Image transport preflight lost its accepted dimensions.")
                    edit_geometry = ImageGeometry(width, height)
                    canvas = image_request_delivery.plan_studio_edit_canvas(
                        operation,
                        payload,
                        edit_geometry,
                        len(prepared.assets.inputs),
                        input_budget.maximum_pixels,
                    )
                if edit_geometry is not None or (
                    operation.upscale is not None
                    and padding_for_image_upscale(
                        prepared.assets.inputs[0].execution_geometry, operation
                    )
                    is not None
                ):
                    candidate_inputs = await prepare_image_input_payload(
                        deps.read_receipt,
                        prepared.assets,
                        resources=resources,
                        budget=input_budget,
                        deadline=deadline,
                        cancellation=cancellation,
                        operation=operation,
                        edit_canvas=canvas.reference if canvas is not None else None,
                        edit_geometry=edit_geometry,
                    )
                elif operation.upscale is None:
                    if unframed_inputs is None:
                        unframed_inputs = await prepare_image_input_payload(
                            deps.read_receipt,
                            prepared.assets,
                            resources=resources,
                            budget=input_budget,
                            deadline=deadline,
                            cancellation=cancellation,
                        )
                    candidate_inputs = unframed_inputs
                await _preflight_candidate(
                    deps,
                    candidate,
                    payload,
                    candidate_inputs,
                    context.event.context,
                    info=info,
                    descriptor=descriptor,
                    resources=resources,
                    allowance=allowance,
                    deadline=deadline,
                )
            except (PayloadTooLargeError, ServiceUnavailableError, ValidationError) as exception:
                if (
                    isinstance(exception, ValidationError)
                    and (exception.public_details or {}).get("reason") != "image_prompt_too_long"
                ):
                    raise
                if deadline.expired():
                    raise TimeoutError(
                        "Image prompt preflight exceeded its admission deadline."
                    ) from exception
                failure = failure or exception
                continue
            profile = await resolve_image_candidate_profile(
                deps.queue, candidate.plugin_name, descriptor.operation
            )
            _require_current(
                candidate, await information.model_get_info(candidate.snapshot.universal_id)
            )
            if profile.fingerprint != candidate.snapshot.binding.parameter_fingerprint:
                raise _contract_changed()
            cancellation.raise_if_cancelled()
            if deadline.expired():
                raise TimeoutError("Image prompt preflight exceeded its admission deadline.")
        passing.append(candidate.snapshot.universal_id)
    return ImagePromptPreflight(tuple(passing), failure)
