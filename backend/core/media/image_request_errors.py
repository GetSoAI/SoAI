"""SoAI - Safe image request validation causes [backend/core/media/image_request_errors.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from core.errors.exceptions import (
    NotFoundError,
    PayloadTooLargeError,
    ServiceUnavailableError,
    SoAIError,
    ValidationError,
)
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import apply_public_error_payload
from core.media.image_contracts import ImageFixedSizes, image_request_parameter_role
from core.media.image_outcome_fields import is_safe_image_detail_identifier
from core.types.json import JSONValue
from core.validation.strict_integer import is_strict_int

if TYPE_CHECKING:
    from core.media.image_contracts import ImageGeometry, ImageOperation, ImageSizeConstraint

__all__ = (
    "build_image_input_limit_error",
    "build_image_request_unavailable_error",
    "build_image_request_validation_error",
    "build_masked_image_size_error",
    "build_unsupported_image_size_error",
    "build_image_service_unavailable_error",
    "image_request_field_path",
    "image_request_failure_role",
    "image_source_failure_param",
    "select_image_candidate_failure",
    "is_image_direct_delivery_unreachable",
)


_DESCRIBED_SIZE_MAXIMUM = 16


def build_unsupported_image_size_error(constraint: ImageSizeConstraint) -> ValidationError:
    if isinstance(constraint, ImageFixedSizes):
        sizes = constraint.sizes[:_DESCRIBED_SIZE_MAXIMUM]
        return build_image_request_validation_error(
            f"This model supports only these image sizes: {', '.join(f'{size.width}x{size.height}' for size in sizes)}. Choose one of them.",
            param="size",
            reason="image_size_unsupported",
            details={
                "allowed_sizes": [{"width": size.width, "height": size.height} for size in sizes]
            },
        )
    return build_image_request_validation_error(
        f"Image width must be {constraint.minimum.width}-{constraint.maximum.width} in steps of {constraint.alignment.width}, height {constraint.minimum.height}-{constraint.maximum.height} in steps of {constraint.alignment.height}, with at most {constraint.maximum_pixels} pixels. Choose a supported size.",
        param="size",
        reason="image_size_unsupported",
        details={
            "minimum_width": constraint.minimum.width,
            "maximum_width": constraint.maximum.width,
            "width_alignment": constraint.alignment.width,
            "minimum_height": constraint.minimum.height,
            "maximum_height": constraint.maximum.height,
            "height_alignment": constraint.alignment.height,
            "maximum_pixels": constraint.maximum_pixels,
        },
    )


def build_masked_image_size_error(geometry: ImageGeometry, *, supported: bool) -> ValidationError:
    guidance = (
        "Request that output size or edit without a mask."
        if supported
        else "This model does not support that size. Use a reference that fits one of its sizes or edit without a mask."
    )
    return build_image_request_validation_error(
        f"Masked edits keep reference zero's prepared size of {geometry.width}x{geometry.height}. {guidance}",
        param="size",
        reason="image_size_unsupported" if supported else "image_mask_size_unsupported",
        details={"width": geometry.width, "height": geometry.height},
    )


def select_image_candidate_failure(
    current: SoAIError | None, incoming: ValidationError | PayloadTooLargeError
) -> SoAIError:
    if current is None or (
        isinstance(incoming, PayloadTooLargeError) and not isinstance(current, PayloadTooLargeError)
    ):
        return incoming
    return current


def image_request_field_path(container: str, name: str) -> str:
    return f"{container}.{name}" if is_safe_image_detail_identifier(name) else container


def image_request_failure_role(param: str, details: Mapping[str, JSONValue]) -> str | None:
    role = details.get("field") if param == details.get("parameter") else None
    return role if isinstance(role, str) else image_request_parameter_role(param)


def image_source_failure_param(operation: ImageOperation, details: Mapping[str, JSONValue]) -> str:
    if operation == "image_upscale":
        return "source"
    index = details.get("index")
    return f"references[{index}]" if is_strict_int(index) and index >= 0 else "references"


def _with_public_cause[ErrorT: SoAIError](
    error: ErrorT,
    message: str,
    *,
    param: str | None,
    reason: str,
    details: Mapping[str, JSONValue] | None,
) -> ErrorT:
    apply_public_error_payload(
        error,
        ErrorPublicPayload(
            code=error.code,
            message=message,
            param=param,
            details={**(details or {}), "reason": reason},
            http_status=error.http_status,
        ),
    )
    return error


def build_image_request_validation_error(
    message: str,
    *,
    param: str = "model",
    reason: str = "image_request_invalid",
    details: Mapping[str, JSONValue] | None = None,
) -> ValidationError:
    return _with_public_cause(
        ValidationError(message), message, param=param, reason=reason, details=details
    )


def build_image_request_unavailable_error(
    message: str,
    *,
    param: str,
    reason: str,
    details: Mapping[str, JSONValue] | None = None,
) -> NotFoundError:
    return _with_public_cause(
        NotFoundError(message), message, param=param, reason=reason, details=details
    )


def build_image_service_unavailable_error(
    message: str, *, reason: str, param: str | None = None
) -> ServiceUnavailableError:
    return _with_public_cause(
        ServiceUnavailableError(message), message, param=param, reason=reason, details=None
    )


def build_image_input_limit_error(
    message: str,
    *,
    param: str,
    details: Mapping[str, JSONValue],
) -> PayloadTooLargeError:
    return _with_public_cause(
        PayloadTooLargeError(message),
        message,
        param=param,
        reason="image_input_too_large",
        details=details,
    )


def is_image_direct_delivery_unreachable(failure: SoAIError) -> bool:
    return (
        failure.public_param == "output_size"
        and (failure.public_details or {}).get("reason") == "image_output_size_unsupported"
    )
