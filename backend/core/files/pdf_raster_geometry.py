"""SoAI - Validated PDF raster geometry [backend/core/files/pdf_raster_geometry.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math

from core.errors.exceptions import PayloadTooLargeError
from core.files.content_errors import build_conversion_validation_error
from core.validation.strict_numbers import require_int_in_range_strict, require_positive_int_strict

__all__ = ("validate_pdf_raster_scale",)


def validate_pdf_raster_scale(
    width: float, height: float, *, dpi: int, maximum_pixels: int
) -> float:
    require_int_in_range_strict(
        dpi, minimum=36, maximum=300, error_message="PDF DPI must be between 36 and 300."
    )
    require_positive_int_strict(
        maximum_pixels, error_message="PDF raster pixel limit must be positive."
    )
    scale = dpi / 72
    dimensions = (width, height, width * scale, height * scale)
    if not all(math.isfinite(value) and value > 0 for value in dimensions):
        raise build_conversion_validation_error("The PDF page has invalid dimensions.")
    if math.ceil(width * scale) * math.ceil(height * scale) > maximum_pixels:
        raise PayloadTooLargeError("The rendered PDF page exceeds the pixel limit.")
    return scale
