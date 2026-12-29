"""SoAI - Declared image geometry validation [backend/core/media/image_geometry.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable
from fractions import Fraction
from math import isqrt
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.media.image_contracts import (
    ImageDimensionGrid,
    ImageFixedSizes,
    ImageGeometry,
    ImageSourcePreparation,
)
from core.media.image_request_errors import build_image_request_validation_error
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.javascript_integer import JAVASCRIPT_SAFE_INTEGER_MAX
from core.validation.object_fields import require_exact_json_fields
from core.validation.record_fields import require_int

if TYPE_CHECKING:
    from core.media.image_contracts import ImageSizeConstraint

__all__ = (
    "decode_image_size_constraint",
    "encode_image_size_constraint",
    "validate_image_geometry",
    "decode_image_geometry",
    "image_grid_width_range",
    "fit_narrow_upscale_content",
    "fit_aligned_image_content",
    "fits_image_source_geometry",
    "validate_image_fitting_geometry",
)


def _matches_image_aspect_tolerance(
    source: ImageGeometry, candidate: ImageGeometry, tolerance: int
) -> bool:
    reference = source.width * candidate.height
    return abs(reference - candidate.width * source.height) * 1000 <= tolerance * reference


def fits_image_source_geometry(
    source: ImageGeometry,
    target: ImageGeometry,
    preparation: ImageSourcePreparation,
    alignment: int,
) -> bool:
    limit = preparation.maximum_aspect_ratio
    return (
        min(target.width, target.height) >= alignment
        and target.width % alignment == 0
        and target.height % alignment == 0
        and (
            limit is None
            or max(target.width, target.height) <= limit * min(target.width, target.height)
        )
        and _matches_image_aspect_tolerance(source, target, preparation.aspect_tolerance_permille)
    )


def fit_aligned_image_content(
    source: ImageGeometry,
    bound: ImageGeometry,
    preparation: ImageSourcePreparation,
    maximum_pixels: int,
    *,
    checkpoint: Callable[[], None] | None = None,
) -> ImageGeometry | None:
    alignment = preparation.alignment
    tolerance = preparation.aspect_tolerance_permille
    limit = preparation.maximum_aspect_ratio
    maximum_width = min(bound.width, source.width)
    maximum_height = min(bound.height, source.height)
    short_cap = isqrt(maximum_pixels)
    best: ImageGeometry | None = None
    best_rank: tuple[int, Fraction, int, int] | None = None
    for width_is_fixed in (True, False):
        fixed_bound = maximum_width if width_is_fixed else maximum_height
        other_bound = maximum_height if width_is_fixed else maximum_width
        for fixed in range(alignment, min(fixed_bound, short_cap) + 1, alignment):
            if checkpoint is not None:
                checkpoint()
            other = min(other_bound, maximum_pixels // fixed)
            if limit is not None:
                other = min(other, limit * fixed)
            if not width_is_fixed:
                other = min(
                    other, (1000 + tolerance) * source.width * fixed // (1000 * source.height)
                )
            elif tolerance < 1000:
                other = min(
                    other, 1000 * fixed * source.height // ((1000 - tolerance) * source.width)
                )
            other -= other % alignment
            if other < alignment:
                continue
            candidate = (
                ImageGeometry(fixed, other) if width_is_fixed else ImageGeometry(other, fixed)
            )
            if not fits_image_source_geometry(source, candidate, preparation, alignment):
                continue
            reference = source.width * candidate.height
            error = Fraction(abs(reference - candidate.width * source.height), reference)
            rank = (-fixed * other, error, candidate.width, candidate.height)
            if best_rank is None or rank < best_rank:
                best, best_rank = candidate, rank
    return best


def fit_narrow_upscale_content(
    source: ImageGeometry, bound: ImageGeometry, alignment: int, maximum_pixels: int
) -> ImageGeometry | None:
    landscape = source.width >= source.height
    long_bound = bound.width if landscape else bound.height
    short_bound = bound.height if landscape else bound.width
    long_cap = min(long_bound, maximum_pixels // alignment) // alignment * alignment
    if min(long_cap, short_bound) < alignment:
        return None
    source_long, source_short = (
        (source.width, source.height) if landscape else (source.height, source.width)
    )
    long_side = min(source_long, long_cap)
    short_side = max(1, long_side * source_short // source_long)
    if short_side >= alignment:
        return None
    return (
        ImageGeometry(long_side, short_side) if landscape else ImageGeometry(short_side, long_side)
    )


def _first_aligned_dimension(minimum: int, alignment: int) -> int:
    return ((minimum + alignment - 1) // alignment) * alignment


def image_grid_width_range(grid: ImageDimensionGrid) -> range:
    first_height = _first_aligned_dimension(grid.minimum.height, grid.alignment.height)
    if first_height > grid.maximum.height:
        return range(0)
    first_width = _first_aligned_dimension(grid.minimum.width, grid.alignment.width)
    last_width = min(grid.maximum.width, grid.maximum_pixels // first_height)
    return range(first_width, last_width + 1, grid.alignment.width)


def decode_image_geometry(value: JSONValue) -> ImageGeometry:
    if not is_json_dict(value):
        raise ValidationError("Image dimensions must be an object.")
    require_exact_json_fields(value, allowed_fields={"width", "height"}, label="Image dimensions")
    width = require_int(value.get("width"), label="width", build_error=ValidationError, minimum=1)
    height = require_int(
        value.get("height"), label="height", build_error=ValidationError, minimum=1
    )
    if max(width, height) > JAVASCRIPT_SAFE_INTEGER_MAX:
        raise ValidationError("Image dimensions exceed the exact JSON integer domain.")
    return ImageGeometry(width, height)


def decode_image_size_constraint(value: JSONValue) -> ImageSizeConstraint:
    if not is_json_dict(value):
        raise ValidationError("Image size constraints must be an object.")
    if value.get("type") == "fixed_sizes":
        require_exact_json_fields(
            value, allowed_fields={"type", "sizes"}, label="Fixed image sizes"
        )
        sizes = value.get("sizes")
        if not isinstance(sizes, list) or not sizes:
            raise ValidationError("Fixed image sizes must be a nonempty array.")
        decoded = tuple(decode_image_geometry(size) for size in sizes)
        if len(set(decoded)) != len(decoded):
            raise ValidationError("Fixed image sizes must be unique.")
        return ImageFixedSizes(decoded)
    if value.get("type") != "dimension_grid":
        raise ValidationError("Image size constraint type is unsupported.")
    require_exact_json_fields(
        value,
        allowed_fields={"type", "minimum", "maximum", "alignment", "maximum_pixels"},
        label="Image dimension grid",
    )
    minimum = decode_image_geometry(value.get("minimum"))
    maximum = decode_image_geometry(value.get("maximum"))
    alignment = decode_image_geometry(value.get("alignment"))
    maximum_pixels = require_int(
        value.get("maximum_pixels"), label="maximum_pixels", build_error=ValidationError, minimum=1
    )
    if maximum_pixels > JAVASCRIPT_SAFE_INTEGER_MAX:
        raise ValidationError("Image pixel limit exceeds the exact JSON integer domain.")
    if minimum.width > maximum.width or minimum.height > maximum.height:
        raise ValidationError("Image dimension bounds are reversed.")
    grid = ImageDimensionGrid(minimum, maximum, alignment, maximum_pixels)
    if not image_grid_width_range(grid):
        raise ValidationError("Image dimension grid has no permitted size.")
    return grid


def validate_image_geometry(constraint: ImageSizeConstraint, geometry: ImageGeometry) -> None:
    require_int(geometry.width, label="width", build_error=ValidationError, minimum=1)
    require_int(geometry.height, label="height", build_error=ValidationError, minimum=1)
    if isinstance(constraint, ImageFixedSizes):
        if geometry not in constraint.sizes:
            raise ValidationError("The requested image size is not supported.")
        return
    if not (
        constraint.minimum.width <= geometry.width <= constraint.maximum.width
        and constraint.minimum.height <= geometry.height <= constraint.maximum.height
        and geometry.width % constraint.alignment.width == 0
        and geometry.height % constraint.alignment.height == 0
        and geometry.width * geometry.height <= constraint.maximum_pixels
    ):
        raise ValidationError("The requested dimensions exceed the image profile constraints.")


def encode_image_size_constraint(constraint: ImageSizeConstraint) -> JSONDict:
    if isinstance(constraint, ImageFixedSizes):
        return {
            "type": "fixed_sizes",
            "sizes": [{"width": size.width, "height": size.height} for size in constraint.sizes],
        }
    return {
        "type": "dimension_grid",
        "minimum": {"width": constraint.minimum.width, "height": constraint.minimum.height},
        "maximum": {"width": constraint.maximum.width, "height": constraint.maximum.height},
        "alignment": {"width": constraint.alignment.width, "height": constraint.alignment.height},
        "maximum_pixels": constraint.maximum_pixels,
    }


def validate_image_fitting_geometry(
    source: ImageGeometry,
    execution: ImageGeometry,
    preparation: ImageSourcePreparation,
    *,
    maximum_pixels: int,
    param: str,
    padded: bool = False,
) -> None:
    if preparation.policy != "fit":
        return
    alignment = 1 if padded else preparation.alignment
    if not fits_image_source_geometry(source, execution, preparation, alignment):
        ratio = preparation.maximum_aspect_ratio
        ratio_instruction = f" and a maximum aspect ratio of {ratio}:1" if ratio is not None else ""
        raise build_image_request_validation_error(
            f"This image cannot be fitted to the model's {preparation.alignment}-pixel grid within its aspect-ratio tolerance{ratio_instruction}. Try a larger reference, crop the image, or choose another model.",
            param=param,
            details={"source_alignment": preparation.alignment, "maximum_pixels": maximum_pixels},
        )
