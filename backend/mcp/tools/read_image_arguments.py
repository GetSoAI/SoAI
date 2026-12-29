"""SoAI - Explicit image inspection arguments [backend/mcp/tools/read_image_arguments.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.media.image_source_constraints import require_complete_image_record
from core.media.vision_image_contracts import VisionPreparationOptions
from core.validation.strict_numbers import (
    require_non_negative_int_strict,
    require_positive_int_strict,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from mcp.tools.read_image_config import ReadImageConfig

__all__ = ("resolve_read_image_options",)


def resolve_read_image_options(
    arguments: JSONDict, limits: ReadImageConfig
) -> VisionPreparationOptions:
    crop = None
    if "crop" in arguments:
        rectangle = require_complete_image_record(
            arguments["crop"], frozenset({"x", "y", "width", "height"}), "Image crop"
        )
        crop = (
            require_non_negative_int_strict(
                rectangle["x"], error_message="Crop x must be nonnegative."
            ),
            require_non_negative_int_strict(
                rectangle["y"], error_message="Crop y must be nonnegative."
            ),
            require_positive_int_strict(
                rectangle["width"], error_message="Crop width must be positive."
            ),
            require_positive_int_strict(
                rectangle["height"], error_message="Crop height must be positive."
            ),
        )
    width = None
    height = None
    if "resize" in arguments:
        resize = require_complete_image_record(
            arguments["resize"],
            frozenset(),
            "Image resize",
            optional_fields=frozenset({"width", "height"}),
        )
        if len(resize) != 1:
            raise ValidationError("Image resizing requires exactly one target dimension.")
        if "width" in resize:
            width = require_positive_int_strict(
                resize["width"], error_message="Resize width must be positive."
            )
        else:
            height = require_positive_int_strict(
                resize["height"], error_message="Resize height must be positive."
            )
    indices = None
    if "frame_indices" in arguments:
        values = arguments["frame_indices"]
        if not isinstance(values, list) or not 1 <= len(values) <= 12:
            raise ValidationError("Select between one and twelve animation frames.")
        indices = tuple(
            require_non_negative_int_strict(
                value, error_message="Frame indices must be nonnegative integers."
            )
            for value in values
        )
    background = arguments.get("background")
    if background not in (None, "white", "black") or (
        "background" in arguments and background is None
    ):
        raise ValidationError("Image background must be white or black.")
    return VisionPreparationOptions(
        maximum_source_bytes=limits.max_source_bytes,
        maximum_encoded_chars=limits.max_encoded_chars,
        maximum_pixels=limits.max_pixels,
        jpeg_quality=limits.jpeg_quality,
        crop=crop,
        resize_width=width,
        resize_height=height,
        frame_indices=indices,
        background="white" if background == "white" else "black" if background == "black" else None,
        include_exif=True,
    )
