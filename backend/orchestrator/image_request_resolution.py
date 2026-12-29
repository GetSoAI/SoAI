"""SoAI - Complete image request resolution for physical candidates [backend/orchestrator/image_request_resolution.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ConflictError, ValidationError
from core.media.image_contracts import (
    ImageGeometry,
    is_image_operation,
)
from core.media.image_execution_binding import (
    ImageExecutionBinding,
    ImageRequestParameterSnapshot,
)
from core.media.image_input_snapshot import ImageInputSnapshot
from core.media.image_input_validation import validate_image_input_constraints
from core.media.image_request_delivery import (
    validate_payload_image_delivery,
)
from core.media.image_request_errors import build_image_request_validation_error
from core.media.image_request_sources import image_request_has_mask, read_image_request_sources
from core.models.image_operation_profiles import resolve_image_parameter_values
from core.models.image_request_parameters import (
    resolve_image_output_count,
    validate_image_operation_parameters,
    validate_image_seed_range,
)
from core.models.model_info_fields import coerce_plugin_name
from core.openai.image_request_support import (
    build_image_request_requirements,
    image_request_support_error,
)
from core.orchestrator.protocols_queue import OrchestratorQueueProtocol
from core.studio.accepted_parameters import require_accepted_image_parameters
from core.studio.image_execution import ImageExecutionPolicy
from core.studio.image_recipe import ImageRecipeRecord
from core.studio.output_count import STUDIO_TOTAL_COUNT_FIELD, require_studio_total_count
from core.studio.resource_budget import ImageResourceBudget
from core.tasks.orchestration_context import OrchestrationContext
from core.types.dict import freeze_json_dict
from core.types.json import JSONDict
from orchestrator.image_candidate_contracts import (
    resolve_image_candidate_descriptor,
    resolve_image_candidate_profile,
)
from orchestrator.image_execution_qualification import require_local_image_execution_declaration
from orchestrator.image_parameter_preparation import resolve_unaccepted_image_parameters

__all__ = ("resolve_candidate_image_request",)


async def resolve_candidate_image_request(
    queue: OrchestratorQueueProtocol,
    universal_id: str,
    model_info: JSONDict,
    context: OrchestrationContext,
    member_values: JSONDict,
    *,
    source_geometry: ImageGeometry | None = None,
    captured_inputs: tuple[ImageInputSnapshot, ...] | None = None,
    execution_policy: ImageExecutionPolicy | None = None,
    image_recipe: ImageRecipeRecord | None = None,
    resources: ImageResourceBudget | None = None,
) -> ImageRequestParameterSnapshot | None:
    payload = context.event.payload if context.event is not None else context.request_payload
    operation_value = payload.get("_request_type")
    operation = operation_value if is_image_operation(operation_value) else None
    execution = context.image_execution
    if execution is not None:
        require_accepted_image_parameters(context)
        if image_recipe is None:
            raise build_image_request_validation_error(
                "The accepted image recipe is missing. Review the operation before submitting new work.",
                reason="image_contract_changed",
            )
        if resources is not None and resources != image_recipe.resources:
            raise build_image_request_validation_error(
                "The accepted image resource budget changed. Submit a new operation.",
                reason="image_contract_changed",
            )
        resources = image_recipe.resources
    policy = execution.policy if execution is not None else execution_policy
    total_count = (
        require_studio_total_count(payload[STUDIO_TOTAL_COUNT_FIELD])
        if policy is ImageExecutionPolicy.STUDIO and STUDIO_TOTAL_COUNT_FIELD in payload
        else None
    )
    accepted_candidate = None
    if execution is not None and image_recipe is not None:
        accepted_candidate = next(
            (
                candidate
                for candidate in image_recipe.accepted_candidates
                if candidate.snapshot.universal_id == universal_id
            ),
            None,
        )
        if accepted_candidate is None:
            raise build_image_request_validation_error(
                "The image model was not part of the accepted operation. Submit a new request using the current pool.",
                reason="image_contract_changed",
            )
        if universal_id != execution.snapshot.universal_id and not execution.can_authorize_attempt:
            raise build_image_request_validation_error(
                "The recorded image attempt cannot be regenerated on another model. Check the operation result before submitting new work.",
                reason="image_contract_changed",
            )
    if policy is not None:
        require_local_image_execution_declaration(
            model_info,
            (
                accepted_candidate.snapshot
                if accepted_candidate is not None
                else execution.snapshot if execution is not None else None
            ),
        )
        if operation is None or (
            execution is not None and operation != execution.snapshot.binding.operation
        ):
            raise build_image_request_validation_error(
                "The image request differs from its accepted operation. Submit a new request.",
                reason="image_contract_changed",
            )
    if operation is None:
        return None
    requirements = build_image_request_requirements(payload)
    if (
        requirements is not None
        and (failure := image_request_support_error(model_info, requirements)) is not None
    ):
        raise failure
    if "image_descriptor" not in model_info:
        if context.image_binding is not None or policy is not None:
            raise build_image_request_validation_error(
                "The selected model no longer declares its accepted image contract. Rediscover the model and submit the request again.",
                reason="image_contract_changed",
            )
        return None
    candidate = resolve_image_candidate_descriptor(model_info, operation)
    selected = candidate.operation
    if captured_inputs is not None:
        captured_geometry = validate_image_input_constraints(selected, captured_inputs, payload)
        if source_geometry is not None and source_geometry != captured_geometry:
            raise ValidationError("Image source geometry differs from its captured inputs.")
        source_geometry = captured_geometry
    plugin_name = coerce_plugin_name(model_info)
    if plugin_name is None:
        raise build_image_request_validation_error(
            "The image model has no plugin identity. Rediscover the model."
        )
    manager = queue.orchestrator_deps.param_manager
    profile = await resolve_image_candidate_profile(queue, plugin_name, selected)
    binding = ImageExecutionBinding(
        operation, profile.profile_id, candidate.fingerprint, profile.fingerprint
    )
    same_accepted_member = bool(
        context.image_binding is not None
        and context.execution_universal_ids[:1] == (universal_id,)
        and context.parameter_snapshot is not None
    )
    schema = dict(profile.definitions)
    if accepted_candidate is not None or same_accepted_member:
        accepted_binding = (
            accepted_candidate.snapshot.binding
            if accepted_candidate is not None
            else context.image_binding
        )
        if accepted_binding != binding or (
            accepted_candidate is not None and accepted_candidate.plugin_name != plugin_name
        ):
            raise build_image_request_validation_error(
                "The accepted image contract changed. Submit the request again.",
                reason="image_contract_changed",
            )
        if accepted_candidate is not None:
            parameters, version = (
                dict(accepted_candidate.parameters),
                accepted_candidate.parameter_version,
            )
        elif context.parameter_snapshot is not None:
            parameters, version = context.parameter_snapshot
        else:
            raise build_image_request_validation_error(
                "The accepted image parameters are missing. Submit the request again."
            )
        values = resolve_image_parameter_values(
            schema, saved_values=parameters, member_values={}, request_values={}
        )
        if values != parameters:
            raise build_image_request_validation_error(
                "The accepted image parameter snapshot is incomplete. Submit the request again."
            )
    else:
        values, version = await resolve_unaccepted_image_parameters(
            queue,
            universal_id,
            profile,
            selected,
            payload,
            member_values,
            captured_inputs=captured_inputs,
            source_geometry=source_geometry,
            resources=resources,
            policy=policy,
            total_count=total_count,
        )
    if not manager.is_current_image_parameter_profile(
        plugin_name, profile.profile_id, profile.fingerprint
    ):
        raise ConflictError(
            "The image parameter profile changed during resolution. Retry the request."
        )
    prompt = payload.get("prompt")
    if operation != "image_upscale" and (
        not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 32000
    ):
        raise build_image_request_validation_error(
            "Image generation and editing require a nonempty bounded prompt. Supply a prompt of at most 32,000 characters.",
            param="prompt",
        )
    references = read_image_request_sources(payload)
    if captured_inputs is not None and len(references) != sum(
        snapshot.role == "reference" for snapshot in captured_inputs
    ):
        raise build_image_request_validation_error(
            "Image references differ from the accepted captured inputs. Submit the request again.",
            param="image",
        )
    if (
        not selected.references.minimum_count
        <= len(references)
        <= selected.references.maximum_count
    ):
        raise build_image_request_validation_error(
            "Image reference count exceeds the operation constraints. Adjust the number of input images or select another model.",
            param="image",
        )
    has_mask = image_request_has_mask(payload)
    if operation == "image_upscale" and ("prompt" in payload or has_mask):
        raise build_image_request_validation_error(
            "Image upscaling does not accept prompts or masks. Remove these fields.",
            param="prompt" if "prompt" in payload else "mask",
        )
    if (has_mask and selected.mask.mode == "forbidden") or (
        not has_mask and selected.mask.mode == "required"
    ):
        raise build_image_request_validation_error(
            "Image mask presence does not match the operation constraints. Add or remove the mask as required by the selected model.",
            param="mask",
        )
    output_format = payload.get("output_format")
    if output_format is not None and f"image/{output_format}" not in selected.outputs.content_types:
        raise build_image_request_validation_error(
            "The requested output encoding is not supported by the image profile. Select one of the model's declared output formats.",
            param="output_format",
        )
    geometry = validate_image_operation_parameters(
        selected,
        schema,
        values,
        source_geometry=source_geometry,
        expected_output_count=(
            execution.output_count
            if execution is not None
            else 1 if total_count is not None else None
        ),
        masked=has_mask,
    )
    delivery = validate_payload_image_delivery(
        selected,
        payload,
        geometry,
        captured_inputs,
        resources.maximum_pixels if resources else None,
    )
    if resources is not None:
        resources.validate_outputs(
            max(geometry, delivery, key=lambda size: size.width * size.height),
            resolve_image_output_count(selected, schema, values),
        )
    if execution is None and total_count is not None:
        validate_image_seed_range(schema, values, total_count)
    return ImageRequestParameterSnapshot(
        binding, freeze_json_dict(values), version, profile.definitions, geometry, delivery
    )
