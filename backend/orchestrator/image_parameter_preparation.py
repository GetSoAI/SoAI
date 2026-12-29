"""SoAI - Effective parameter preparation before image work is accepted [backend/orchestrator/image_parameter_preparation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.media.image_request_delivery import plan_captured_image_upscale, read_image_delivery_field
from core.media.image_request_errors import build_image_request_validation_error
from core.media.image_request_sources import image_request_has_mask
from core.models.image_operation_profiles import resolve_image_upscale_factors
from core.models.image_request_parameters import resolve_image_request_parameters
from core.models.parameter_schema_contract import resolve_semantic_parameter_name
from core.studio.image_execution import ImageExecutionPolicy
from core.types.json import JSONDict, is_json_dict

if TYPE_CHECKING:
    from core.media.image_contracts import ImageGeometry, ImageOperationDescriptor
    from core.media.image_input_snapshot import ImageInputSnapshot
    from core.models.image_parameter_profile import ImageParameterProfile
    from core.orchestrator.protocols_queue import OrchestratorQueueProtocol
    from core.studio.resource_budget import ImageResourceBudget

__all__ = ("resolve_unaccepted_image_parameters",)


async def resolve_unaccepted_image_parameters(
    queue: OrchestratorQueueProtocol,
    universal_id: str,
    profile: ImageParameterProfile,
    selected: ImageOperationDescriptor,
    payload: JSONDict,
    member_values: JSONDict,
    *,
    captured_inputs: tuple[ImageInputSnapshot, ...] | None,
    source_geometry: ImageGeometry | None,
    resources: ImageResourceBudget | None,
    policy: ImageExecutionPolicy | None,
    total_count: int | None,
) -> tuple[JSONDict, int]:
    schema = dict(profile.definitions)
    saved, version = (
        await queue.orchestrator_deps.model_parameter_service.model_get_parameters_and_version(
            universal_id, image_profile=profile
        )
    )
    explicit = None
    if policy is ImageExecutionPolicy.STUDIO and "_image_parameter_overrides" in payload:
        raw_explicit = payload["_image_parameter_overrides"]
        if not is_json_dict(raw_explicit):
            raise build_image_request_validation_error(
                "Image parameter overrides must be an object. Correct the request fields and retry."
            )
        explicit = raw_explicit
    invocation_payload = payload
    if total_count is not None:
        count_name = resolve_semantic_parameter_name(schema, "image_count")
        if "n" in payload or (
            count_name is not None and explicit is not None and count_name in explicit
        ):
            raise build_image_request_validation_error(
                "Total images cannot be combined with an invocation output count.",
                param="total_count",
                reason="image_request_field_invalid",
            )
        if count_name is not None:
            invocation_payload = {**payload, "n": 1}
    if selected.operation == "image_upscale":
        plan = plan_captured_image_upscale(
            selected,
            payload,
            captured_inputs,
            maximum_pixels=None if resources is None else resources.maximum_pixels,
            eligible_factors=resolve_image_upscale_factors(selected, schema),
        )
        invocation_payload = {
            **invocation_payload,
            "width": plan.execution.width,
            "height": plan.execution.height,
        }
        if resolve_semantic_parameter_name(schema, "scale_factor") is not None:
            invocation_payload["scale_factor"] = plan.factor
    values = resolve_image_request_parameters(
        schema,
        saved_values=saved,
        member_values=member_values,
        payload=invocation_payload,
        request_values=explicit,
        masked_native=(
            source_geometry
            if policy is ImageExecutionPolicy.STUDIO
            and selected.operation == "image_edit"
            and image_request_has_mask(payload)
            and read_image_delivery_field(payload) is not None
            else None
        ),
    )
    return values, version
