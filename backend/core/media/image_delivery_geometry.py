"""SoAI - Aspect-locked image delivery geometry and upscale planning [backend/core/media/image_delivery_geometry.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from core.errors.exceptions import ValidationError
from core.media.image_contracts import ImageGeometry, ImageOperationDescriptor
from core.media.image_geometry import validate_image_geometry
from core.media.image_request_errors import build_image_request_validation_error
from core.media.image_source_constraints import (
    ImageUpscalePadding,
    resolve_image_execution_geometry,
    resolve_image_input_constraints,
    resolve_upscale_padding,
)
from core.validation.strict_numbers import require_positive_int_strict

__all__ = (
    "BUILT_IN_UPSCALE_MAXIMUM_FACTOR",
    "ImageUpscalePlan",
    "built_in_upscale_bound",
    "derive_aspect_locked_geometry",
    "fit_image_upscale_source",
    "is_aspect_locked_geometry",
    "rounds_to_image_geometry",
    "maximum_aspect_locked_geometry",
    "maximum_image_upscale_delivery",
    "plan_image_upscale",
    "padding_for_image_upscale",
    "require_aspect_locked_geometry",
    "validate_image_delivery_geometry",
)


BUILT_IN_UPSCALE_MAXIMUM_FACTOR = 4


@dataclass(frozen=True, slots=True)
class ImageUpscalePlan:
    fitted: ImageGeometry
    factor: int
    execution: ImageGeometry
    delivery: ImageGeometry


def _scaled_side(value: int, numerator: int, denominator: int) -> int:
    return (2 * value * numerator + denominator) // (2 * denominator)


def derive_aspect_locked_geometry(
    reference: ImageGeometry, *, width: int | None = None, height: int | None = None
) -> ImageGeometry:
    if (width is None) == (height is None):
        raise ValidationError("Aspect-locked geometry requires exactly one edited side.")
    if width is not None:
        side = require_positive_int_strict(width, error_message="Image width must be positive.")
        return ImageGeometry(side, max(1, _scaled_side(side, reference.height, reference.width)))
    side = require_positive_int_strict(height, error_message="Image height must be positive.")
    return ImageGeometry(max(1, _scaled_side(side, reference.width, reference.height)), side)


def rounds_to_image_geometry(
    source: ImageGeometry, rounded: ImageGeometry, *, minimum_side: int = 0
) -> bool:
    return rounded.height == max(
        minimum_side, _scaled_side(rounded.width, source.height, source.width)
    ) or rounded.width == max(
        minimum_side, _scaled_side(rounded.height, source.width, source.height)
    )


def is_aspect_locked_geometry(reference: ImageGeometry, candidate: ImageGeometry) -> bool:
    return rounds_to_image_geometry(
        reference, candidate, minimum_side=1
    ) or rounds_to_image_geometry(candidate, reference, minimum_side=1)


def maximum_aspect_locked_geometry(
    reference: ImageGeometry, bounds: ImageGeometry
) -> ImageGeometry:
    by_width = derive_aspect_locked_geometry(reference, width=bounds.width)
    if by_width.height <= bounds.height:
        return by_width
    return derive_aspect_locked_geometry(reference, height=bounds.height)


def _output_size_error(
    message: str, maximum: ImageGeometry, *, param: str, reason: str
) -> ValidationError:
    return build_image_request_validation_error(
        message,
        param=param,
        reason=reason,
        details={"maximum_width": maximum.width, "maximum_height": maximum.height},
    )


def built_in_upscale_bound(execution: ImageGeometry) -> ImageGeometry:
    return ImageGeometry(
        execution.width * BUILT_IN_UPSCALE_MAXIMUM_FACTOR,
        execution.height * BUILT_IN_UPSCALE_MAXIMUM_FACTOR,
    )


def require_aspect_locked_geometry(
    reference: ImageGeometry, bound: ImageGeometry, delivery: ImageGeometry, *, param: str
) -> None:
    if not is_aspect_locked_geometry(reference, delivery):
        raise _output_size_error(
            f"The output size must keep the image proportions of {reference.width}x{reference.height}. Change one side and let the other follow.",
            maximum_aspect_locked_geometry(reference, bound),
            param=param,
            reason="image_output_size_unsupported",
        )


def validate_image_delivery_geometry(
    reference: ImageGeometry,
    bound: ImageGeometry,
    delivery: ImageGeometry,
    *,
    param: str,
    preserve_aspect: bool = True,
) -> None:
    if preserve_aspect:
        require_aspect_locked_geometry(reference, bound, delivery, param=param)
    maximum = maximum_aspect_locked_geometry(reference, bound) if preserve_aspect else bound
    if not _contains(bound, delivery):
        raise _output_size_error(
            f"The output size can be at most {maximum.width}x{maximum.height} for this image. Choose a smaller size.",
            maximum,
            param=param,
            reason="image_output_size_unsupported",
        )


def _upscale_executions(
    fitted: ImageGeometry,
    operation: ImageOperationDescriptor,
    factors: tuple[int, ...],
    maximum_pixels: int | None,
) -> tuple[tuple[int, ImageGeometry], ...]:
    limit = operation.outputs.maximum_pixels
    if maximum_pixels is not None:
        limit = min(limit, maximum_pixels)
    executions: list[tuple[int, ImageGeometry]] = []
    for factor in sorted(factors):
        execution = ImageGeometry(fitted.width * factor, fitted.height * factor)
        if execution.width * execution.height > limit:
            continue
        try:
            validate_image_geometry(operation.size, execution)
        except ValidationError:
            continue
        executions.append((factor, execution))
    return tuple(executions)


def fit_image_upscale_source(
    source: ImageGeometry,
    operation: ImageOperationDescriptor,
    *,
    param: str,
    maximum_pixels: int | None = None,
    checkpoint: Callable[[], None] | None = None,
) -> ImageGeometry:
    constraints = resolve_image_input_constraints(operation)
    limit = min(constraints.references.maximum_pixels, constraints.references.maximum_total_pixels)
    return resolve_image_execution_geometry(
        source,
        constraints.references.preparation,
        maximum_pixels=min(limit, maximum_pixels) if maximum_pixels is not None else limit,
        param=param,
        maximum_geometry=constraints.maximum_execution_geometry,
        allow_upscale_padding=constraints.allow_upscale_padding,
        checkpoint=checkpoint,
    )


def _declared_factors(operation: ImageOperationDescriptor) -> tuple[int, ...]:
    if operation.upscale is None:
        raise build_image_request_validation_error(
            "The selected model does not declare image upscaling. Choose an upscaler.",
            reason="image_upscale_unsupported",
        )
    return operation.upscale.scale_factors


def _contains(bound: ImageGeometry, delivery: ImageGeometry) -> bool:
    return delivery.width <= bound.width and delivery.height <= bound.height


def _scaled_content(content: ImageGeometry, factor: int) -> ImageGeometry:
    return ImageGeometry(content.width * factor, content.height * factor)


def padding_for_image_upscale(
    content: ImageGeometry, operation: ImageOperationDescriptor
) -> ImageUpscalePadding | None:
    constraints = resolve_image_input_constraints(operation)
    return resolve_upscale_padding(
        content,
        constraints.references.preparation.alignment,
        allowed=constraints.allow_upscale_padding,
    )


def _upscale_canvas(content: ImageGeometry, operation: ImageOperationDescriptor) -> ImageGeometry:
    padding = padding_for_image_upscale(content, operation)
    return padding.canvas if padding is not None else content


def _largest_delivery(
    source: ImageGeometry, content: ImageGeometry, executions: tuple[tuple[int, ImageGeometry], ...]
) -> ImageGeometry | None:
    return max(
        (
            maximum_aspect_locked_geometry(
                source, built_in_upscale_bound(_scaled_content(content, factor))
            )
            for factor, _execution in executions
        ),
        key=lambda geometry: geometry.width * geometry.height,
        default=None,
    )


def maximum_image_upscale_delivery(
    source: ImageGeometry,
    fitted: ImageGeometry,
    operation: ImageOperationDescriptor,
    *,
    maximum_pixels: int | None = None,
) -> ImageGeometry | None:
    return _largest_delivery(
        source,
        fitted,
        _upscale_executions(
            _upscale_canvas(fitted, operation),
            operation,
            _declared_factors(operation),
            maximum_pixels,
        ),
    )


def plan_image_upscale(
    source: ImageGeometry,
    fitted: ImageGeometry,
    operation: ImageOperationDescriptor,
    delivery: ImageGeometry,
    *,
    requested_factor: int | None = None,
    eligible_factors: tuple[int, ...] | None = None,
    maximum_pixels: int | None = None,
    param: str = "target",
) -> ImageUpscalePlan:
    declared = _declared_factors(operation)
    supported = (
        declared
        if eligible_factors is None
        else tuple(factor for factor in declared if factor in eligible_factors)
    )
    if requested_factor is not None and requested_factor not in supported:
        raise build_image_request_validation_error(
            "Image upscale scale must be allowed by the selected model. Choose a supported scale.",
            param="scale_factor",
            details={"allowed_values": list(supported)},
        )
    factors = supported if requested_factor is None else (requested_factor,)
    executions = _upscale_executions(
        _upscale_canvas(fitted, operation), operation, factors, maximum_pixels
    )
    for extend, candidates in ((False, executions), (True, executions[::-1])):
        for factor, execution in candidates:
            content = _scaled_content(fitted, factor)
            bound = built_in_upscale_bound(content) if extend else content
            if _contains(bound, delivery):
                validate_image_delivery_geometry(
                    source, built_in_upscale_bound(content), delivery, param=param
                )
                return ImageUpscalePlan(fitted, factor, execution, delivery)
    maximum = _largest_delivery(source, fitted, executions)
    if maximum is None:
        raise build_image_request_validation_error(
            "This upscaler cannot produce a supported size from this image. Choose another upscaler.",
            param=param,
            reason="image_upscale_unreachable",
        )
    raise _output_size_error(
        f"This upscaler can produce at most {maximum.width}x{maximum.height} from this image. Choose a smaller size or another upscaler.",
        maximum,
        param=param,
        reason="image_upscale_unreachable",
    )
