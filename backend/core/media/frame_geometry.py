"""SoAI - Shared video frame geometry primitives [backend/core/media/frame_geometry.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
from dataclasses import dataclass
from fractions import Fraction
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.validation.strict_integer import is_strict_int

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = (
    "FrameTarget",
    "compute_frame_target",
    "compute_frame_timestamps",
    "map_jpeg_quality_to_ffmpeg_qscale",
    "video_sample_aspect_ratio",
    "video_display_geometry",
)

_TIMESTAMP_EPSILON = 1e-9


@dataclass(frozen=True, slots=True)
class FrameTarget:
    width: int
    height: int


def _force_even(value: int) -> int:
    return max(2, value - value % 2)


def compute_frame_target(source_width: int, source_height: int, max_pixels: int) -> FrameTarget:
    if source_width <= 0 or source_height <= 0 or max_pixels <= 0:
        raise ValidationError("Video frame geometry values must be positive.")
    if source_width * source_height <= max_pixels:
        return FrameTarget(source_width, source_height)
    factor = math.sqrt(max_pixels / (source_width * source_height))
    width = min(source_width, _force_even(math.floor(source_width * factor)))
    height = min(source_height, _force_even(math.floor(source_height * factor)))
    if width * height <= max_pixels:
        return FrameTarget(width, height)
    if max_pixels == 1:
        return FrameTarget(1, 1)
    if width <= height:
        return FrameTarget(width, max_pixels // width)
    return FrameTarget(max_pixels // height, height)


def compute_frame_timestamps(
    range_start_seconds: float,
    range_end_seconds: float,
    frames_per_second: float,
) -> tuple[float, ...]:
    if frames_per_second <= 0 or range_end_seconds <= range_start_seconds:
        raise ValidationError("Video frame timeline values are invalid.")
    span = range_end_seconds - range_start_seconds
    timestamps: list[float] = []
    index = 0
    while index / frames_per_second < span - _TIMESTAMP_EPSILON:
        timestamp = range_start_seconds + index / frames_per_second
        if timestamp >= range_end_seconds:
            break
        timestamps.append(timestamp)
        index += 1
    return tuple(timestamps) if timestamps else (range_start_seconds,)


def map_jpeg_quality_to_ffmpeg_qscale(jpeg_quality: int) -> int:
    return max(2, min(31, round((100 - jpeg_quality) * 31 / 100)))


def video_sample_aspect_ratio(stream: JSONDict) -> Fraction:
    sample_aspect = stream.get("sample_aspect_ratio")
    if isinstance(sample_aspect, str):
        try:
            ratio = Fraction(sample_aspect.replace(":", "/"))
        except (ValueError, ZeroDivisionError):
            return Fraction(1)
        if ratio > 0:
            return ratio
    return Fraction(1)


def video_display_geometry(width: int, height: int, stream: JSONDict) -> FrameTarget:
    width = max(1, round(width * video_sample_aspect_ratio(stream)))
    side_data = stream.get("side_data_list")
    if isinstance(side_data, list) and any(
        isinstance(entry, dict)
        and is_strict_int(rotation := entry.get("rotation"))
        and rotation % 360 in (90, 270)
        for entry in side_data
    ):
        return FrameTarget(width=height, height=width)
    return FrameTarget(width, height)
