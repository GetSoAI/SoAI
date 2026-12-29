"""SoAI - Verified qualified local image runtime results [backend/core/media/qualified_image_result.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ModelOutputContractError, ValidationError
from core.media.image_contracts import ImageGeometry, ImageOperationDescriptor
from core.media.image_result_codec import decode_image_runtime_result
from core.media.image_runtime_result import ImageRuntimeResult
from core.studio.image_attempt_authority import ImageAttemptAuthority
from core.studio.image_execution import ImageExecutionRecord
from core.studio.resource_budget import ImageResourceBudget
from core.types.json import JSONValue

__all__ = ("decode_qualified_image_runtime_result",)


def decode_qualified_image_runtime_result(
    value: JSONValue,
    *,
    execution: ImageExecutionRecord,
    operation: ImageOperationDescriptor,
    expected_geometry: ImageGeometry,
    resources: ImageResourceBudget,
) -> ImageRuntimeResult:
    expected = ImageAttemptAuthority.from_execution(execution)
    try:
        result = expected.require_completed_response(value)
        if (
            operation.operation != execution.snapshot.binding.operation
            or operation.parameter_profile_id != execution.snapshot.binding.parameter_profile_id
        ):
            raise ValidationError(
                "Image runtime result operation differs from its accepted binding."
            )
        return decode_image_runtime_result(
            result,
            operation=operation,
            requested_count=execution.output_count,
            expected_geometry=expected_geometry,
            maximum_total_bytes=resources.maximum_bytes,
            maximum_total_pixels=resources.maximum_pixels,
            expected_model=execution.snapshot.source_model_id,
        )
    except (ValidationError, ModelOutputContractError) as exception:
        failure = ModelOutputContractError("Qualified image runtime result failed verification.")
        failure.public_message = "The image backend returned a result that could not be verified for this operation. Review the operation before submitting new work."
        raise failure from exception
