"""SoAI - Image source preparation and upscale constraints [backend/core/media/image_source_constraints.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from math import isqrt

from core.errors.exceptions import ValidationError
from core.media.image_contracts import (
    ImageDimensionGrid,
    ImageGeometry,
    ImageInputConstraints,
    ImageOperationDescriptor,
    ImageSourcePreparation,
    ImageUpscaleConstraint,
)
from core.media.image_geometry import (
    fit_aligned_image_content,
    fit_narrow_upscale_content,
    fits_image_source_geometry,
    validate_image_fitting_geometry,
)
from core.media.image_request_errors import build_image_request_validation_error
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.javascript_integer import JAVASCRIPT_SAFE_INTEGER_MAX
from core.validation.object_fields import require_exact_json_fields
from core.validation.strict_numbers import require_int_in_range_strict

__all__ = (
    "MAXIMUM_FITTED_SOURCE_PIXELS",
    "ImageUpscalePadding",
    "resolve_upscale_padding",
    "decode_image_source_preparation",
    "decode_image_upscale_constraint",
    "encode_image_source_preparation",
    "encode_image_upscale_constraint",
    "preserved_image_source_preparation",
    "require_complete_image_record",
    "resolve_image_execution_geometry",
    "resolve_image_input_constraints",
    "validate_image_source_preparation",
)

MAXIMUM_FITTED_SOURCE_PIXELS = 16_384 * 16_384


def require_complete_image_record(
    value: JSONValue,
    fields: frozenset[str],
    label: str,
    *,
    optional_fields: frozenset[str] = frozenset(),
) -> JSONDict:
    if not is_json_dict(value):
        raise ValidationError(f"{label} must be an object.")
    require_exact_json_fields(value, allowed_fields=fields | optional_fields, label=label)
    if not fields <= value.keys():
        raise ValidationError(f"{label} has missing fields.")
    return value


def decode_image_upscale_constraint(value: JSONValue) -> ImageUpscaleConstraint | None:
    if value is None:
        return None
    record = require_complete_image_record(
        value,
        frozenset(
            {"scale_factors", "preserve_aspect_ratio", "maximum_source_pixels", "source_alignment"}
        ),
        "Image upscale",
    )
    factors = record["scale_factors"]
    if not isinstance(factors, list) or not factors:
        raise ValidationError("Image upscale factors must be a nonempty array.")
    decoded = tuple(
        require_int_in_range_strict(
            factor,
            minimum=1,
            maximum=JAVASCRIPT_SAFE_INTEGER_MAX,
            error_message="Image upscale factor is invalid.",
        )
        for factor in factors
    )
    if len(set(decoded)) != len(decoded):
        raise ValidationError("Image upscale factors must be unique positive integers.")
    preserve = record["preserve_aspect_ratio"]
    if not isinstance(preserve, bool):
        raise ValidationError("Image upscale aspect-ratio policy must be boolean.")
    return ImageUpscaleConstraint(
        decoded,
        preserve,
        require_int_in_range_strict(
            record["maximum_source_pixels"],
            minimum=1,
            maximum=JAVASCRIPT_SAFE_INTEGER_MAX,
            error_message="Image upscale source pixel limit is invalid.",
        ),
        require_int_in_range_strict(
            record["source_alignment"],
            minimum=1,
            maximum=4096,
            error_message="Image upscale source alignment is invalid.",
        ),
    )


def encode_image_upscale_constraint(value: ImageUpscaleConstraint | None) -> JSONValue:
    if value is None:
        return None
    return {
        "scale_factors": list(value.scale_factors),
        "preserve_aspect_ratio": value.preserve_aspect_ratio,
        "maximum_source_pixels": value.maximum_source_pixels,
        "source_alignment": value.source_alignment,
    }


def decode_image_source_preparation(value: JSONValue) -> ImageSourcePreparation:
    record = require_complete_image_record(
        value,
        frozenset({"policy", "maximum_source_pixels", "alignment", "aspect_tolerance_permille"}),
        "Image source preparation",
        optional_fields=frozenset({"maximum_aspect_ratio"}),
    )
    policy = record["policy"]
    if policy not in ("preserve", "fit"):
        raise ValidationError("Image source preparation policy is invalid.")
    preparation = ImageSourcePreparation(
        "preserve" if policy == "preserve" else "fit",
        require_int_in_range_strict(
            record["maximum_source_pixels"],
            minimum=1,
            maximum=JAVASCRIPT_SAFE_INTEGER_MAX,
            error_message="Image source pixel limit is invalid.",
        ),
        require_int_in_range_strict(
            record["alignment"],
            minimum=1,
            maximum=4096,
            error_message="Image source preparation alignment is invalid.",
        ),
        require_int_in_range_strict(
            record["aspect_tolerance_permille"],
            minimum=0,
            maximum=1000,
            error_message="Image source aspect tolerance is invalid.",
        ),
        (
            require_int_in_range_strict(
                record["maximum_aspect_ratio"],
                minimum=1,
                maximum=JAVASCRIPT_SAFE_INTEGER_MAX,
                error_message="Image source maximum aspect ratio is invalid.",
            )
            if "maximum_aspect_ratio" in record
            else None
        ),
    )
    if preparation.policy == "preserve" and (
        preparation.alignment != 1
        or preparation.aspect_tolerance_permille != 0
        or preparation.maximum_aspect_ratio is not None
    ):
        raise ValidationError("Preserved image sources cannot declare a fitting transform.")
    return preparation


def validate_image_source_preparation(
    preparation: ImageSourcePreparation, *, maximum_pixels: int
) -> None:
    if preparation.policy == "preserve" and preparation.maximum_source_pixels != maximum_pixels:
        raise ValidationError("Preserved image sources must use their execution limits unchanged.")
    if preparation.policy == "fit" and (
        preparation.maximum_source_pixels < maximum_pixels
        or preparation.alignment * preparation.alignment > maximum_pixels
    ):
        raise ValidationError("Fitted image sources contradict their execution limits.")


def preserved_image_source_preparation(maximum_pixels: int) -> ImageSourcePreparation:
    return ImageSourcePreparation("preserve", maximum_pixels, 1, 0)


def encode_image_source_preparation(value: ImageSourcePreparation) -> JSONDict:
    return {
        "policy": value.policy,
        "maximum_source_pixels": value.maximum_source_pixels,
        "alignment": value.alignment,
        "aspect_tolerance_permille": value.aspect_tolerance_permille,
        **(
            {"maximum_aspect_ratio": value.maximum_aspect_ratio}
            if value.maximum_aspect_ratio is not None
            else {}
        ),
    }


def _upscale_source_bound(
    operation: ImageOperationDescriptor, upscale: ImageUpscaleConstraint
) -> tuple[ImageGeometry, int]:
    factor = min(upscale.scale_factors)
    size = operation.size
    if isinstance(size, ImageDimensionGrid):
        side, pixels = size.maximum, size.maximum_pixels
    else:
        side = ImageGeometry(
            max(fixed.width for fixed in size.sizes), max(fixed.height for fixed in size.sizes)
        )
        pixels = max(fixed.width * fixed.height for fixed in size.sizes)
    output_pixels = min(pixels, operation.outputs.maximum_pixels) // (factor * factor)
    return (
        ImageGeometry(side.width // factor, side.height // factor),
        min(upscale.maximum_source_pixels, output_pixels),
    )


def resolve_image_input_constraints(
    operation: ImageOperationDescriptor, *, studio_edit_canvas: bool = False
) -> ImageInputConstraints:
    references = operation.references
    if studio_edit_canvas:
        references = replace(
            references,
            preparation=ImageSourcePreparation(
                "fit", references.preparation.maximum_source_pixels, 1, 1000
            ),
        )
    if operation.upscale is None:
        return ImageInputConstraints(references, operation.mask)
    geometry, maximum = _upscale_source_bound(operation, operation.upscale)
    references = replace(
        references,
        maximum_pixels=min(references.maximum_pixels, maximum),
        maximum_total_pixels=min(references.maximum_total_pixels, maximum),
    )
    return ImageInputConstraints(
        references,
        operation.mask,
        geometry,
        references.preparation.policy == "fit" and "image/png" in references.content_types,
    )


@dataclass(frozen=True, slots=True)
class ImageUpscalePadding:
    content: ImageGeometry
    canvas: ImageGeometry

    def scaled_content(self, factor: int) -> ImageGeometry:
        return ImageGeometry(self.content.width * factor, self.content.height * factor)

    def execution_factor(self, execution: ImageGeometry) -> int:
        factor = execution.width // self.canvas.width
        if not factor or execution != ImageGeometry(
            self.canvas.width * factor, self.canvas.height * factor
        ):
            raise ValidationError("Image output does not match the padded upscale canvas.")
        return factor

    def scaled_box(self, factor: int) -> tuple[int, int, int, int]:
        left = (self.canvas.width - self.content.width) // 2
        top = (self.canvas.height - self.content.height) // 2
        return (
            left * factor,
            top * factor,
            (left + self.content.width) * factor,
            (top + self.content.height) * factor,
        )


def resolve_upscale_padding(
    content: ImageGeometry, alignment: int, *, allowed: bool
) -> ImageUpscalePadding | None:
    if not allowed or min(content.width, content.height) >= alignment:
        return None
    canvas = ImageGeometry(
        ((content.width + alignment - 1) // alignment) * alignment,
        ((content.height + alignment - 1) // alignment) * alignment,
    )
    return ImageUpscalePadding(content, canvas)


def resolve_image_execution_geometry(
    source: ImageGeometry,
    preparation: ImageSourcePreparation,
    *,
    maximum_pixels: int,
    param: str,
    maximum_geometry: ImageGeometry | None = None,
    allow_upscale_padding: bool = False,
    checkpoint: Callable[[], None] | None = None,
) -> ImageGeometry:
    source_pixels = source.width * source.height
    if source_pixels > preparation.maximum_source_pixels:
        raise build_image_request_validation_error(
            f"Image sources may contain at most {preparation.maximum_source_pixels} pixels. Select a smaller image.",
            param=param,
            details={"maximum_source_pixels": preparation.maximum_source_pixels},
        )
    alignment = preparation.alignment
    bound = maximum_geometry or source
    within_bound = source.width <= bound.width and source.height <= bound.height
    if (
        source_pixels <= maximum_pixels
        and within_bound
        and fits_image_source_geometry(source, source, preparation, alignment)
    ):
        return source
    if preparation.policy == "preserve":
        raise build_image_request_validation_error(
            f"Images for this operation may contain at most {maximum_pixels} pixels. Select a smaller image.",
            param=param,
            details={"maximum_pixels": maximum_pixels},
        )
    width, height = source.width, source.height
    if source_pixels > maximum_pixels:
        width = min(source.width, isqrt(maximum_pixels * source.width // source.height))
        height = min(source.height, width * source.height // source.width)
        while width * height > maximum_pixels:
            width -= 1
            height = width * source.height // source.width
    if width > bound.width:
        width, height = bound.width, bound.width * source.height // source.width
    if height > bound.height:
        width, height = bound.height * source.width // source.height, bound.height
    if allow_upscale_padding and min(width, height) < alignment:
        narrow = fit_narrow_upscale_content(source, bound, alignment, maximum_pixels)
        if narrow is not None:
            validate_image_fitting_geometry(
                source, narrow, preparation, maximum_pixels=maximum_pixels, param=param, padded=True
            )
            return narrow
    width -= width % alignment
    height -= height % alignment
    execution = ImageGeometry(width, height)
    if not fits_image_source_geometry(source, execution, preparation, alignment):
        fitted = fit_aligned_image_content(
            source, bound, preparation, maximum_pixels, checkpoint=checkpoint
        )
        if fitted is not None:
            execution = fitted
    validate_image_fitting_geometry(
        source, execution, preparation, maximum_pixels=maximum_pixels, param=param
    )
    return execution
