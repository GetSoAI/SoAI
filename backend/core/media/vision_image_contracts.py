"""SoAI - Bounded vision image preparation contracts [backend/core/media/vision_image_contracts.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from core.errors.exceptions import ValidationError
from core.media.image_contracts import ImageGeometry
from core.media.image_delivery_geometry import (
    BUILT_IN_UPSCALE_MAXIMUM_FACTOR,
    derive_aspect_locked_geometry,
)
from core.media.image_pixel_fitting import fit_image_pixel_dimensions
from core.media.image_source_constraints import MAXIMUM_FITTED_SOURCE_PIXELS
from core.types.json import JSONDict, JSONValue
from core.validation.strict_numbers import (
    require_int_in_range_strict,
    require_non_negative_int_strict,
    require_positive_int_strict,
)

__all__ = (
    "VISION_MAXIMUM_SOURCE_FRAMES",
    "VISION_MAXIMUM_DECODED_ANIMATION_PIXELS",
    "VisionPreparationOptions",
    "PreparedVisionFrame",
    "PreparedVisionImage",
    "vision_encoding_formats",
    "vision_formats_for_transparency",
)

VISION_MAXIMUM_SOURCE_FRAMES = 1000
VISION_MAXIMUM_DECODED_ANIMATION_PIXELS = 1_000_000_000


@dataclass(frozen=True, slots=True)
class VisionPreparationOptions:
    maximum_source_bytes: int = 134_217_728
    maximum_encoded_chars: int = 16_777_216
    maximum_pixels: int = 8_000_000
    jpeg_quality: int = 90
    formats: tuple[Literal["image/webp", "image/png", "image/jpeg"], ...] = (
        "image/webp",
        "image/png",
        "image/jpeg",
    )
    crop: tuple[int, int, int, int] | None = None
    resize_width: int | None = None
    resize_height: int | None = None
    frame_indices: tuple[int, ...] | None = None
    background: Literal["white", "black"] | None = None
    include_exif: bool = False
    animation_policy: Literal["sample", "reject"] = "sample"
    maximum_animation_frames: int = 12
    maximum_animation_pixels: int = 24_000_000
    maximum_animation_encoded_chars: int | None = None

    def __post_init__(self) -> None:
        for limit in (
            self.maximum_source_bytes,
            self.maximum_encoded_chars,
            self.maximum_pixels,
        ):
            require_positive_int_strict(
                limit, error_message="Vision image limits must be positive."
            )
        for animation_limit in (
            self.maximum_animation_frames,
            self.maximum_animation_pixels,
            self.maximum_animation_encoded_chars,
        ):
            if animation_limit is not None:
                require_non_negative_int_strict(
                    animation_limit, error_message="Animation allowances must be nonnegative."
                )
        require_int_in_range_strict(
            self.jpeg_quality,
            minimum=40,
            maximum=95,
            error_message="Vision JPEG quality must be between 40 and 95.",
        )
        if (
            not 1 <= len(self.formats) <= 3
            or len(set(self.formats)) != len(self.formats)
            or any(
                content_type not in ("image/webp", "image/png", "image/jpeg")
                for content_type in self.formats
            )
        ):
            raise ValidationError("Vision image encoding policy is invalid.")
        if self.background not in (None, "white", "black"):
            raise ValidationError("Vision image background is invalid.")
        if self.animation_policy not in ("sample", "reject"):
            raise ValidationError("Vision image animation policy is invalid.")
        if self.resize_width is not None and self.resize_height is not None:
            raise ValidationError("Vision resizing requires exactly one target dimension.")
        for side in (self.resize_width, self.resize_height):
            if side is not None:
                require_positive_int_strict(
                    side, error_message="Vision resize dimensions must be positive."
                )
        if self.crop is not None:
            if len(self.crop) != 4:
                raise ValidationError("Vision crop requires x, y, width and height.")
            for index, value in enumerate(self.crop):
                require_int_in_range_strict(
                    value,
                    minimum=0 if index < 2 else 1,
                    maximum=MAXIMUM_FITTED_SOURCE_PIXELS,
                    error_message="Vision crop coordinates are invalid.",
                )
        if self.frame_indices is not None:
            if not self.frame_indices or len(self.frame_indices) > self.maximum_animation_frames:
                raise ValidationError("Vision frame selection exceeds the frame allowance.")
            previous = -1
            for index in self.frame_indices:
                require_int_in_range_strict(
                    index,
                    minimum=0,
                    maximum=VISION_MAXIMUM_SOURCE_FRAMES - 1,
                    error_message="Vision frame index is invalid.",
                )
                if index <= previous:
                    raise ValidationError(
                        "Vision frame indices must be strictly increasing and duplicate-free."
                    )
                previous = index

    @property
    def maximum_execution_bytes(self) -> int:
        return 3 * (self.maximum_encoded_chars // 4)

    def geometry(self, source: ImageGeometry) -> ImageGeometry:
        cropped = source
        if self.crop is not None:
            left, top, width, height = self.crop
            if left + width > source.width or top + height > source.height:
                raise ValidationError("The crop is outside the oriented source image.")
            cropped = ImageGeometry(width, height)
        if self.resize_width is not None or self.resize_height is not None:
            target = derive_aspect_locked_geometry(
                cropped, width=self.resize_width, height=self.resize_height
            )
            if (
                target.width > cropped.width * BUILT_IN_UPSCALE_MAXIMUM_FACTOR
                or target.height > cropped.height * BUILT_IN_UPSCALE_MAXIMUM_FACTOR
                or target.width * target.height > self.maximum_pixels
            ):
                raise ValidationError(
                    "The requested image enlargement exceeds the inspection limits."
                )
            return target
        return ImageGeometry(
            *fit_image_pixel_dimensions(
                width=cropped.width,
                height=cropped.height,
                max_pixels=self.maximum_pixels,
            )
        )


@dataclass(frozen=True, slots=True)
class PreparedVisionFrame:
    index: int
    content_type: Literal["image/webp", "image/png", "image/jpeg"]
    data: bytes
    geometry: ImageGeometry
    sha256: str
    duration_ms: float | None
    timestamp_ms: float | None
    has_alpha: bool
    transformations: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PreparedVisionImage:
    source_sha256: str
    source_bytes: int
    source_content_type: str | None
    source_geometry: ImageGeometry
    source_orientation: int
    frames: tuple[PreparedVisionFrame, ...]
    total_frames: int
    omitted_indices: tuple[int, ...]
    outcome: Literal["complete", "sampled", "degraded"]
    exif: JSONDict = field(default_factory=dict[str, JSONValue])


def vision_encoding_formats(
    preferred: Literal["image/webp", "image/png", "image/jpeg"],
) -> tuple[Literal["image/webp", "image/png", "image/jpeg"], ...]:
    if preferred == "image/webp":
        return "image/webp", "image/png", "image/jpeg"
    if preferred == "image/png":
        return "image/png", "image/jpeg"
    return ("image/jpeg",)


def vision_formats_for_transparency(
    formats: tuple[Literal["image/webp", "image/png", "image/jpeg"], ...],
    *,
    has_alpha: bool,
) -> tuple[Literal["image/webp", "image/png", "image/jpeg"], ...]:
    return tuple(
        content_type for content_type in formats if not (has_alpha and content_type == "image/jpeg")
    )
