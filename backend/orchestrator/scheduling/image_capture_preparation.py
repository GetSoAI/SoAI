"""SoAI - Unreserved qualified image capture preparation [backend/orchestrator/scheduling/image_capture_preparation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Literal

from core.concurrency.protocols import AsyncLockRegistryProtocol
from core.errors.exceptions import ServiceUnavailableError, ValidationError
from core.media.image_descriptor_decoding import decode_image_operation
from core.media.image_input_snapshot import validate_image_input_presence
from core.media.image_quantization import (
    image_quantization_allows_operation,
    require_image_model_quantization,
)
from core.media.image_request_delivery import uses_studio_edit_canvas
from core.media.image_request_errors import build_image_request_validation_error
from core.media.image_request_sources import image_request_has_mask, read_image_request_sources
from core.models.reference_validation import validate_active_model_reference
from core.openai.request_fields import require_model_name
from core.orchestrator.routing_config import ConstituentModelConfig
from core.studio.capture_candidate import ImageCaptureCandidate
from core.studio.execution_preparation import ImageCapturePreparation
from core.tasks.orchestration_context import OrchestrationContext
from orchestrator.image_candidate_contracts import (
    resolve_image_capture_candidate,
    resolve_local_image_candidate_contract,
    select_image_candidate_operation,
)
from orchestrator.image_execution_qualification import resolve_image_device_failures
from orchestrator.scheduling.virtual_model_candidate_scoring import (
    EligibleVirtualModelCandidate,
    order_load_balanced_virtual_model_candidates,
)

if TYPE_CHECKING:
    from core.errors.exceptions import SoAIError
    from core.media.image_quantization import ImageQuantizationRequirements
    from orchestrator.scheduling.dependencies import SchedulerPlanningDependencies

__all__ = ("resolve_image_capture_preparation",)


async def resolve_image_capture_preparation(
    deps: SchedulerPlanningDependencies,
    context: OrchestrationContext,
    selection_locks: AsyncLockRegistryProtocol[str],
) -> ImageCapturePreparation:
    payload = context.event.payload if context.event is not None else context.request_payload
    model_name = require_model_name(payload)
    operation = decode_image_operation(payload.get("_request_type"))
    references = read_image_request_sources(payload)
    roles: tuple[tuple[Literal["reference", "mask"], int], ...] = tuple(
        ("reference", index) for index in range(len(references))
    )
    if image_request_has_mask(payload):
        mask_role: tuple[Literal["reference", "mask"], int] = ("mask", 0)
        roles = (*roles, mask_role)
    virtual_models = await deps.lifecycle.startup.get_virtual_model_map()
    validated = await validate_active_model_reference(
        model_name=model_name,
        model_resolution_service=deps.model_resolution_service,
        model_information_service=deps.model_information_service,
        virtual_model_get=virtual_models.get,
        unknown_message=f"Unknown model '{model_name}'.",
        disabled_message=f"Model '{model_name}' is disabled.",
        required_capability=None,
        details={"param": "model"},
    )
    virtual = virtual_models.get(validated.routing_key) if validated.is_virtual else None
    members = (
        tuple(virtual.models)
        if virtual is not None
        else (ConstituentModelConfig(validated.routing_key),)
    )
    candidates: list[ImageCaptureCandidate] = []
    eligible: list[EligibleVirtualModelCandidate] = []
    failures: dict[str, SoAIError] = {}
    quantized: dict[str, tuple[str, ImageQuantizationRequirements]] = {}
    for original_index, member in enumerate(members):
        universal_id = member.universal_id
        decision = await deps.eligibility.evaluate(
            universal_id, set(context.excluded_universal_ids), context.request_requirements
        )
        info = decision.model_info
        if decision.status not in {"eligible", "on_cooldown"} or info is None:
            continue
        try:
            contract = resolve_local_image_candidate_contract(universal_id, info)
            requirements = require_image_model_quantization(info)
            if not image_quantization_allows_operation(requirements, operation):
                raise build_image_request_validation_error(
                    "The image variant is unavailable for the requested operation. Select another image model.",
                    reason="image_operation_unsupported",
                )
            candidate = await resolve_image_capture_candidate(
                deps.queue,
                contract,
                select_image_candidate_operation(contract.descriptor, operation),
            )
            candidate = replace(
                candidate, studio_edit_canvas=uses_studio_edit_canvas(candidate.operation, payload)
            )
            validate_image_input_presence(candidate.operation, roles)
        except ValidationError as exception:
            failures[universal_id] = exception
            continue
        if requirements is not None:
            quantized[universal_id] = (candidate.plugin_name, requirements)
        candidates.append(candidate)
        eligible.append(EligibleVirtualModelCandidate(member, info, original_index))
    device_failures = (
        await resolve_image_device_failures(deps.plugin_manager, quantized) if quantized else {}
    )
    if device_failures:
        failures.update(device_failures)
        candidates = [entry for entry in candidates if entry.universal_id not in device_failures]
        eligible = [
            entry for entry in eligible if entry.model_config.universal_id not in device_failures
        ]
    if not candidates:
        first_failure = next(
            (
                failures[member.universal_id]
                for member in members
                if member.universal_id in failures
            ),
            None,
        )
        if first_failure is not None:
            if first_failure.public_message is None:
                raise build_image_request_validation_error(
                    "The selected image model's declared input contract is invalid. Rediscover the model or select another image model.",
                    reason="image_contract_invalid",
                ) from first_failure
            raise first_failure
        unavailable = ServiceUnavailableError(
            "No qualified image candidates are currently available."
        )
        unavailable.public_message = "No qualified local image model is currently available. Check model and plugin availability, then retry."
        raise unavailable
    if virtual is not None:
        async with selection_locks.lock(validated.routing_key):
            ordered = (
                await order_load_balanced_virtual_model_candidates(
                    deps, validated.routing_key, eligible
                )
                if virtual.strategy == "load_balancing"
                else [entry.model_config for entry in eligible]
            )
        by_identity = {candidate.universal_id: candidate for candidate in candidates}
        candidates = [by_identity[member.universal_id] for member in ordered]
        context = replace(
            context,
            virtual_model_name=validated.routing_key,
            execution_universal_ids=tuple(member.universal_id for member in ordered),
            parameter_overrides={
                member.universal_id: dict(member.parameters)
                for member in ordered
                if member.parameters
            },
        )
    return ImageCapturePreparation(tuple(candidates), context)
