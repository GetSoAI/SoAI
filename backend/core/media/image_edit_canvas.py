"""SoAI - Temporary reference canvases and projected edit output crops [backend/core/media/image_edit_canvas.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from math import gcd, isqrt

from core.media.image_contracts import ImageGeometry, ImageReferenceConstraint
from core.media.image_delivery_geometry import maximum_aspect_locked_geometry
from core.media.image_request_errors import build_image_request_validation_error
from core.media.image_source_constraints import ImageUpscalePadding

__all__ = ("StudioEditCanvas", "plan_edit_canvas", "fit_edit_reference_canvas")


@dataclass(frozen=True, slots=True)
class StudioEditCanvas:
    reference: ImageUpscalePadding
    output_box: tuple[int, int, int, int]

    @property
    def output(self) -> ImageGeometry:
        left, top, right, bottom = self.output_box
        return ImageGeometry(right - left, bottom - top)


def fit_edit_reference_canvas(
    native: ImageGeometry,
    references: ImageReferenceConstraint,
    count: int,
    maximum_pixels: int | None,
    *,
    allow_square: bool = False,
) -> ImageGeometry:
    alignment = references.preparation.alignment
    ratio = references.preparation.maximum_aspect_ratio
    total_pixels = references.maximum_total_pixels
    if maximum_pixels is not None:
        total_pixels = min(total_pixels, maximum_pixels)
    available = min(references.maximum_pixels, total_pixels // count)
    if ratio is None or max(native.width, native.height) <= ratio * min(
        native.width, native.height
    ):
        if (
            native.width % alignment == native.height % alignment == 0
            and native.width * native.height <= available
        ):
            return native
        divisor = gcd(native.width, native.height)
        unit_width, unit_height = native.width // divisor, native.height // divisor
        scale = min(divisor, isqrt(available // (unit_width * unit_height)))
        scale -= scale % alignment
        if scale:
            return ImageGeometry(unit_width * scale, unit_height * scale)
    if allow_square:
        side = min(max(alignment, native.width, native.height), isqrt(available))
        side -= side % alignment
        if side:
            return ImageGeometry(side, side)
    raise build_image_request_validation_error(
        "This model cannot prepare references at the selected generation size. Choose a smaller generation size or another model.",
        param="size",
    )


def _project_interval(
    start: int, end: int, reference_side: int, output_side: int
) -> tuple[int, int]:
    first = (start * output_side + reference_side - 1) // reference_side
    last = end * output_side // reference_side
    if first < last:
        return first, last
    center = (start + end) * output_side // (2 * reference_side)
    return center, center + 1


def plan_edit_canvas(
    reference: ImageGeometry, execution: ImageGeometry, target: ImageGeometry
) -> StudioEditCanvas:
    padding = ImageUpscalePadding(maximum_aspect_locked_geometry(target, reference), reference)
    left, top, right, bottom = padding.scaled_box(1)
    output_left, output_right = _project_interval(left, right, reference.width, execution.width)
    output_top, output_bottom = _project_interval(top, bottom, reference.height, execution.height)
    return StudioEditCanvas(padding, (output_left, output_top, output_right, output_bottom))
