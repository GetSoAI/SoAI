"""SoAI - Studio follow-up upscale admission rules and linked requests [backend/core/studio/follow_up_upscale.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from core.errors.exceptions import ConflictError, PayloadTooLargeError, ValidationError
from core.media.image_contracts import (
    ImageEditIntent,
    ImageFollowUpUpscale,
    ImageGenerationIntent,
)
from core.media.image_delivery_geometry import (
    fit_image_upscale_source,
    padding_for_image_upscale,
    plan_image_upscale,
)
from core.media.image_request_errors import (
    build_image_request_unavailable_error,
    build_image_request_validation_error,
    select_image_candidate_failure,
)
from core.media.image_source_constraints import resolve_image_input_constraints
from core.models.image_operation_profiles import resolve_image_upscale_factors
from core.models.parameter_request_overrides import is_request_overridable_parameter
from core.models.parameter_schema_contract import resolve_semantic_parameter_name
from core.studio.image_publication import image_receipt_workspace_path
from core.tasks.enums import TaskStatus
from core.types.json import JSONDict
from core.validation.strict_numbers import require_non_negative_int_strict

if TYPE_CHECKING:
    from collections.abc import Callable

    from core.media.image_contracts import ImageGeometry, ImageRequest
    from core.studio.delivery_encoding import StudioDeliveryEncoding
    from core.studio.image_artifacts import ImageProducedArtifact
    from core.studio.image_tool_capability import StudioImageToolCapability
    from core.studio.resource_budget import ImageResourceBudget

    type StudioFollowUpStateName = Literal["pending", "admitted", "failed", "cancelled"]

__all__ = (
    "STUDIO_FOLLOW_UP_ADMITTED_STATE",
    "StudioFollowUpState",
    "StudioFollowUpObsoleteError",
    "studio_follow_up_fields_are_consistent",
    "build_studio_follow_up_request",
    "requested_follow_up_upscale",
    "StudioFollowUpAdmission",
    "validate_studio_follow_up_upscale",
)

_PARAM = "follow_up_upscale.output_size"
STUDIO_FOLLOW_UP_ADMITTED_STATE = "admitted"


class StudioFollowUpObsoleteError(ConflictError):
    def __init__(self) -> None:
        super().__init__("The queued Studio follow-up is no longer eligible.")


def studio_follow_up_fields_are_consistent(
    state: StudioFollowUpStateName, child_task_id: str | None, error: JSONDict | None
) -> bool:
    return (state == STUDIO_FOLLOW_UP_ADMITTED_STATE) == (child_task_id is not None) and (
        (state == "failed") == (error is not None)
    )


@dataclass(frozen=True, slots=True)
class StudioFollowUpState:
    index: int
    state: StudioFollowUpStateName
    child_task_id: str | None
    error: JSONDict | None
    child_status: str | None = None

    def __post_init__(self) -> None:
        require_non_negative_int_strict(self.index, error_message="Follow-up index is invalid.")
        if not studio_follow_up_fields_are_consistent(
            self.state, self.child_task_id, self.error
        ) or (self.child_status is not None and self.child_task_id is None):
            raise ValidationError("Studio follow-up state fields contradict each other.")

    @property
    def delivered(self) -> bool:
        return (
            self.state == STUDIO_FOLLOW_UP_ADMITTED_STATE
            and self.child_status == TaskStatus.COMPLETED.value
        )

    @classmethod
    def from_record(
        cls,
        index: int,
        state: str,
        child_task_id: str | None,
        error: JSONDict | None,
        child_status: str | None = None,
    ) -> StudioFollowUpState:
        if state == "pending":
            return cls(index, "pending", child_task_id, error, child_status)
        if state == STUDIO_FOLLOW_UP_ADMITTED_STATE:
            return cls(index, "admitted", child_task_id, error, child_status)
        if state == "failed":
            return cls(index, "failed", child_task_id, error, child_status)
        if state == "cancelled":
            return cls(index, "cancelled", child_task_id, error, child_status)
        raise ValidationError("Studio follow-up state is invalid.")

    def to_dict(self) -> JSONDict:
        return {
            "state": self.state,
            "task_id": self.child_task_id,
            "error": self.error,
            "delivered": self.delivered,
            "child_status": self.child_status,
        }


def requested_follow_up_upscale(request: ImageRequest) -> ImageFollowUpUpscale | None:
    if isinstance(request, ImageGenerationIntent | ImageEditIntent):
        return request.follow_up_upscale
    return None


@dataclass(frozen=True, slots=True)
class StudioFollowUpAdmission:
    request: ImageFollowUpUpscale
    members: tuple[StudioImageToolCapability, ...]
    transport_bytes: int

    def __post_init__(self) -> None:
        if not self.members:
            raise build_image_request_unavailable_error(
                "The selected upscaler is not available. Choose another upscaler or a smaller size.",
                param="follow_up_upscale.model",
                reason="image_upscaler_unavailable",
            )
        if any(
            member.model != self.request.model or member.operation.operation != "image_upscale"
            for member in self.members
        ):
            raise ValidationError(
                "Studio follow-up capabilities differ from the selected upscaler."
            )


def validate_studio_follow_up_upscale(
    admission: StudioFollowUpAdmission,
    native: ImageGeometry,
    interim: ImageGeometry,
    parent_formats: tuple[str, ...],
    resources: ImageResourceBudget,
    *,
    checkpoint: Callable[[], None] | None = None,
) -> None:
    output = admission.request.output_size
    if output.width <= native.width and output.height <= native.height:
        raise build_image_request_validation_error(
            "This output size needs no upscaler. Request it as output_size instead.", param=_PARAM
        )
    resources.validate_outputs(output, 1)
    failure = None
    outstanding_formats = set(parent_formats)
    for member in admission.members:
        if checkpoint is not None:
            checkpoint()
        try:
            compatible_formats = _validate_follow_up_member(
                member,
                interim,
                output,
                outstanding_formats,
                resources,
                admission.transport_bytes,
                checkpoint,
            )
        except (ValidationError, PayloadTooLargeError) as exception:
            failure = select_image_candidate_failure(failure, exception)
        else:
            outstanding_formats.difference_update(compatible_formats)
            if not outstanding_formats:
                return
    if failure is not None:
        raise failure
    raise _follow_up_format_failure()


def _validate_follow_up_member(
    member: StudioImageToolCapability,
    interim: ImageGeometry,
    output: ImageGeometry,
    outstanding_formats: set[str],
    resources: ImageResourceBudget,
    transport_bytes: int,
    checkpoint: Callable[[], None] | None,
) -> set[str]:
    operation = member.operation
    definitions = member.parameter_definitions
    for role in ("width", "height"):
        name = resolve_semantic_parameter_name(definitions, role)
        if name is None or not is_request_overridable_parameter(definitions[name]):
            raise build_image_request_validation_error(
                "The selected upscaler cannot set its execution size. Choose another upscaler.",
                param="follow_up_upscale.model",
            )
    constraints = resolve_image_input_constraints(operation)
    references = constraints.references
    compatible_formats = outstanding_formats.intersection(references.content_types)
    if not compatible_formats:
        raise _follow_up_format_failure()
    (policy,) = resources.capture_policies(
        (constraints,), transport_bytes=transport_bytes, has_mask=False
    )
    if interim.width * interim.height > policy.maximum_source_pixels:
        raise build_image_request_validation_error(
            f"The upscaler accepts source images of at most {policy.maximum_source_pixels} pixels. Choose another upscaler or a smaller native size.",
            param="follow_up_upscale.model",
            details={"maximum_source_pixels": policy.maximum_source_pixels},
        )
    fitted = fit_image_upscale_source(
        interim,
        operation,
        param=_PARAM,
        maximum_pixels=policy.reference_execution_pixels(
            references.maximum_total_pixels, policy.maximum_total_pixels, binds_mask=False
        ),
        checkpoint=checkpoint,
    )
    if fitted != interim and "image/png" not in references.content_types:
        raise _follow_up_format_failure()
    padding = padding_for_image_upscale(fitted, operation)
    if padding is not None and padding.canvas.width * padding.canvas.height > min(
        references.maximum_pixels, references.maximum_total_pixels
    ):
        raise build_image_request_validation_error(
            "The padded source exceeds the selected upscaler's pixel limit. Choose another upscaler.",
            param="follow_up_upscale.model",
            details={
                "maximum_pixels": min(references.maximum_pixels, references.maximum_total_pixels)
            },
        )
    plan_image_upscale(
        interim,
        fitted,
        operation,
        output,
        eligible_factors=resolve_image_upscale_factors(operation, definitions),
        maximum_pixels=resources.maximum_pixels,
        param=_PARAM,
    )
    return compatible_formats


def _follow_up_format_failure() -> ValidationError:
    return build_image_request_validation_error(
        "The selected upscaler cannot consume the primary model's image format. Choose another upscaler.",
        param="follow_up_upscale.model",
        reason="image_format_unsupported",
    )


def build_studio_follow_up_request(
    follow_up: ImageFollowUpUpscale,
    artifact: ImageProducedArtifact,
    *,
    parent_task_id: str,
    noise_percent: int | None = None,
    delivery_encoding: StudioDeliveryEncoding | None = None,
) -> JSONDict | None:
    if artifact.receipt is None:
        return None
    return {
        "operation": "image_upscale",
        **(delivery_encoding.request_fields() if delivery_encoding is not None else {}),
        **({"noise_percent": noise_percent} if noise_percent is not None else {}),
        "model": follow_up.model,
        "parameters": {},
        "overrides": {},
        "source": {
            "workspace_path": image_receipt_workspace_path(artifact.receipt),
            "expected_sha256": artifact.receipt.sha256_hex,
        },
        "target": {"width": follow_up.output_size.width, "height": follow_up.output_size.height},
        "source_output": {"task_id": parent_task_id, "index": artifact.index},
    }
