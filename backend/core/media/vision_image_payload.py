"""SoAI - Vision frame payloads and coverage metadata [backend/core/media/vision_image_payload.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.serialization.base64_values import encode_base64_ascii
from core.types.json import JSONDict, JSONValue

if TYPE_CHECKING:
    from core.media.vision_image_contracts import PreparedVisionFrame, PreparedVisionImage

__all__ = ("vision_animation_coverage", "vision_frame_payload", "vision_inspection_payload")


def vision_animation_coverage(prepared: PreparedVisionImage) -> JSONDict:
    retained = {frame.index for frame in prepared.frames}
    return {
        "outcome": prepared.outcome,
        "source_frame_count": prepared.total_frames,
        "selected_frame_indices": sorted(retained | set(prepared.omitted_indices)),
        "omitted_frame_indices": [
            index for index in range(prepared.total_frames) if index not in retained
        ],
        "failed_frame_indices": list(prepared.omitted_indices),
    }


def vision_frame_payload(frame: PreparedVisionFrame) -> JSONDict:
    encoded = encode_base64_ascii(frame.data)
    return {
        "content_type": frame.content_type,
        "image_base64": encoded,
        "size_bytes": len(frame.data),
        "encoded_chars": len(encoded),
        "width": frame.geometry.width,
        "height": frame.geometry.height,
        "frame_index": frame.index,
        "duration_ms": frame.duration_ms,
        "timestamp_ms": frame.timestamp_ms,
        "prepared_sha256": frame.sha256,
        "has_alpha": frame.has_alpha,
        "transformations": list(frame.transformations),
        "prepared_orientation": 1,
    }


def vision_inspection_payload(prepared: PreparedVisionImage) -> JSONDict:
    result = vision_frame_payload(prepared.frames[0])
    additional: list[JSONValue] = [vision_frame_payload(frame) for frame in prepared.frames[1:]]
    result.update(
        source_size_bytes=prepared.source_bytes,
        source_mime_type=prepared.source_content_type,
        source_width=prepared.source_geometry.width,
        source_height=prepared.source_geometry.height,
        source_sha256=prepared.source_sha256,
        source_orientation=prepared.source_orientation,
        additional_frames=additional,
        exif=prepared.exif,
        animation=vision_animation_coverage(prepared),
    )
    return result
