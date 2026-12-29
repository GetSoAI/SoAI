"""SoAI - Bounded geometry for image and video conversions [backend/core/media/conversion_geometry.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.errors.exceptions import PayloadTooLargeError
from core.files.content_errors import build_conversion_validation_error
from core.media.image_contracts import ImageGeometry
from core.validation.strict_numbers import require_positive_int_strict

__all__ = ("ConversionGeometry",)


@dataclass(frozen=True, slots=True)
class ConversionGeometry:
    width: int | None
    height: int | None

    def __post_init__(self) -> None:
        for value in (self.width, self.height):
            if value is not None:
                require_positive_int_strict(value, error_message="Dimensions must be positive.")
        if self.width is None and self.height is None:
            raise build_conversion_validation_error("Set a conversion width or height.")

    def resolve(self, source: ImageGeometry, maximum_pixels: int, alignment: int) -> ImageGeometry:
        width, height = self.width, self.height
        if any(value is not None and value % alignment for value in (width, height)):
            raise build_conversion_validation_error(
                "The chosen video format requires even dimensions."
            )
        if width is None:
            if height is None:
                raise build_conversion_validation_error("Set a conversion width or height.")
            width = _scaled_dimension(source.width, source.height, height, alignment)
        if height is None:
            height = _scaled_dimension(source.height, source.width, width, alignment)
        if width * height > maximum_pixels:
            raise PayloadTooLargeError("The requested resolution exceeds the output pixel limit.")
        return ImageGeometry(width, height)


def _scaled_dimension(source: int, reference: int, requested: int, alignment: int) -> int:
    denominator = alignment * reference
    return max(alignment, ((source * requested + denominator // 2) // denominator) * alignment)
