"""SoAI - Verified vision worker results [backend/core/media/vision_preparation_result.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError, ValidationError
from core.files.image_inspection import open_inspected_image
from core.media.image_exif_inspection import fit_image_exif_to_framing
from core.media.image_geometry import decode_image_geometry
from core.media.image_preparation_protocol import IMAGE_PREPARATION_METADATA_BYTES
from core.media.image_source_constraints import require_complete_image_record
from core.media.uniform_sampling import select_uniform_indices
from core.media.vision_image_contracts import (
    VISION_MAXIMUM_DECODED_ANIMATION_PIXELS,
    VISION_MAXIMUM_SOURCE_FRAMES,
    PreparedVisionFrame,
    PreparedVisionImage,
)
from core.serialization.bounded_json import require_bounded_json_value
from core.serialization.json import serialize_json_compact_stable
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.record_fields import require_bool, require_int
from core.validation.strict_numbers import require_finite_float_strict, require_int_in_range_strict

if TYPE_CHECKING:
    from core.media.vision_preparation_request import VisionPreparationRequest

__all__ = ("encode_prepared_vision", "decode_prepared_vision")


def encode_prepared_vision(prepared: PreparedVisionImage) -> tuple[JSONDict, bytes]:
    frames: list[JSONValue] = []
    contents: list[bytes] = []
    cursor = 0
    for frame in prepared.frames:
        frames.append(
            {
                "index": frame.index,
                "content_type": frame.content_type,
                "offset": cursor,
                "length": len(frame.data),
                "sha256": frame.sha256,
                "geometry": {"width": frame.geometry.width, "height": frame.geometry.height},
                "duration_ms": frame.duration_ms,
                "timestamp_ms": frame.timestamp_ms,
                "has_alpha": frame.has_alpha,
                "transformations": list(frame.transformations),
            }
        )
        cursor += len(frame.data)
        contents.append(frame.data)
    metadata: JSONDict = {
        "source_sha256": prepared.source_sha256,
        "source_bytes": prepared.source_bytes,
        "source_content_type": prepared.source_content_type,
        "source_geometry": {
            "width": prepared.source_geometry.width,
            "height": prepared.source_geometry.height,
        },
        "source_orientation": prepared.source_orientation,
        "frames": frames,
        "total_frames": prepared.total_frames,
        "omitted_indices": list(prepared.omitted_indices),
        "outcome": prepared.outcome,
        "exif": {},
    }
    framing_bytes = (
        len(
            serialize_json_compact_stable({"status": "prepared", "image": metadata}).encode("utf-8")
        )
        + 1
    )
    metadata["exif"] = fit_image_exif_to_framing(
        prepared.exif, maximum_bytes=IMAGE_PREPARATION_METADATA_BYTES - framing_bytes + 2
    )
    return metadata, b"".join(contents)


def _time(value: JSONValue) -> float | None:
    if value is None:
        return None
    result = require_finite_float_strict(value, error_message="Invalid vision frame timing.")
    if result < 0:
        raise ValidationError("Invalid vision frame timing.")
    return result


def decode_prepared_vision(
    metadata: JSONValue, content: bytes, request: VisionPreparationRequest
) -> PreparedVisionImage:
    record = require_complete_image_record(
        metadata,
        frozenset(
            {
                "source_sha256",
                "source_bytes",
                "source_content_type",
                "source_geometry",
                "source_orientation",
                "frames",
                "total_frames",
                "omitted_indices",
                "outcome",
                "exif",
            }
        ),
        "Prepared vision image",
    )
    options = request.options
    source_geometry = decode_image_geometry(record["source_geometry"])
    expected_geometry = options.geometry(source_geometry)
    total = require_int_in_range_strict(
        record["total_frames"],
        minimum=1,
        maximum=VISION_MAXIMUM_SOURCE_FRAMES,
        error_message="Invalid total vision frame count.",
    )
    orientation = require_int_in_range_strict(
        record["source_orientation"],
        minimum=1,
        maximum=8,
        error_message="Invalid source orientation.",
    )
    source_type = record["source_content_type"]
    outcome = record["outcome"]
    if outcome not in ("complete", "sampled", "degraded") or (
        source_type is not None and (not isinstance(source_type, str) or len(source_type) > 128)
    ):
        raise StateError("Image preparation returned invalid source metadata.")
    if (
        record["source_sha256"] != request.source_sha256
        or record["source_bytes"] != request.source_size
        or source_geometry.width * source_geometry.height > request.maximum_source_pixels
    ):
        raise StateError("Image preparation returned inconsistent source identity.")
    if (
        total > 1
        and total * source_geometry.width * source_geometry.height
        > VISION_MAXIMUM_DECODED_ANIMATION_PIXELS
    ):
        raise StateError("Image preparation exceeded the cumulative decoded pixel allowance.")
    if total > 1 and source_type not in {"image/gif", "image/webp"}:
        raise StateError("Image preparation expanded an unsupported animation type.")
    if total > 1 and options.animation_policy == "reject":
        raise StateError("Image preparation expanded a rejected animation source.")
    entries = record["frames"]
    omissions = record["omitted_indices"]
    exif = record["exif"]
    if (
        not isinstance(entries, list)
        or not 1 <= len(entries) <= (options.maximum_animation_frames if total > 1 else 1)
        or not isinstance(omissions, list)
        or len(omissions) > options.maximum_animation_frames
        or not is_json_dict(exif)
    ):
        raise StateError("Image preparation returned invalid bounded frame metadata.")
    require_bounded_json_value(
        exif, maximum_bytes=8192, public_message="Vision EXIF metadata exceeds its limit."
    )
    if exif and not options.include_exif:
        raise StateError("Image preparation returned unrequested EXIF metadata.")
    frames: list[PreparedVisionFrame] = []
    cursor = 0
    encoded_chars = 0
    previous_index = -1
    for entry in entries:
        frame = require_complete_image_record(
            entry,
            frozenset(
                {
                    "index",
                    "content_type",
                    "offset",
                    "length",
                    "sha256",
                    "geometry",
                    "duration_ms",
                    "timestamp_ms",
                    "has_alpha",
                    "transformations",
                }
            ),
            "Prepared vision frame",
        )
        index = require_int_in_range_strict(
            frame["index"],
            minimum=0,
            maximum=total - 1,
            error_message="Invalid vision frame index.",
        )
        length = require_int(
            frame["length"], label="length", minimum=1, build_error=ValidationError
        )
        offset = require_int(
            frame["offset"], label="offset", minimum=0, build_error=ValidationError
        )
        content_type = frame["content_type"]
        geometry = decode_image_geometry(frame["geometry"])
        if (
            index <= previous_index
            or offset != cursor
            or length > len(content) - cursor
            or geometry != expected_geometry
            or content_type not in ("image/webp", "image/png", "image/jpeg")
        ):
            raise StateError("Image preparation returned inconsistent frame ranges or geometry.")
        if content_type not in options.formats:
            raise StateError("Image preparation returned an image outside its encoding policy.")
        data = content[cursor : cursor + length]
        digest = hashlib.sha256(data).hexdigest()
        if digest != frame["sha256"]:
            raise StateError("Image preparation returned a mismatched frame digest.")
        with open_inspected_image(
            data,
            maximum_bytes=options.maximum_execution_bytes,
            maximum_pixels=options.maximum_pixels,
            animation="reject",
            allowed_content_types=frozenset({str(content_type)}),
        ) as inspected:
            if (
                (inspected.width, inspected.height) != (geometry.width, geometry.height)
                or inspected.orientation != 1
                or inspected.has_alpha != frame["has_alpha"]
            ):
                raise StateError("Image preparation returned inconsistent decoded pixels.")
            if inspected.image.getexif():
                raise StateError("Image preparation returned inconsistent normalized metadata.")
            if options.background is not None and inspected.has_alpha:
                raise StateError("Image preparation did not composite the requested background.")
        transformations = frame["transformations"]
        if (
            not isinstance(transformations, list)
            or len(transformations) > 8
            or not all(isinstance(value, str) and len(value) <= 64 for value in transformations)
        ):
            raise StateError("Image preparation returned invalid transformations.")
        frames.append(
            PreparedVisionFrame(
                index,
                (
                    "image/webp"
                    if content_type == "image/webp"
                    else "image/png" if content_type == "image/png" else "image/jpeg"
                ),
                data,
                geometry,
                digest,
                _time(frame["duration_ms"]),
                _time(frame["timestamp_ms"]),
                require_bool(frame["has_alpha"], label="has_alpha", build_error=ValidationError),
                tuple(value for value in transformations if isinstance(value, str)),
            )
        )
        previous_index = index
        cursor += length
        encoded_chars += 4 * ((length + 2) // 3)
    omitted = tuple(
        require_int_in_range_strict(
            value, minimum=0, maximum=total - 1, error_message="Invalid omitted vision frame index."
        )
        for value in omissions
    )
    count = (
        min(
            total,
            options.maximum_animation_frames,
            options.maximum_animation_pixels
            // (expected_geometry.width * expected_geometry.height),
        )
        if total > 1
        else 1
    )
    selected = options.frame_indices or select_uniform_indices(total, count)
    retained = tuple(frame.index for frame in frames)
    if not selected or retained[0] != selected[0]:
        raise StateError("Image preparation omitted the primary selected frame.")
    expected_outcome = "degraded" if omitted else "sampled" if len(selected) < total else "complete"
    if cursor != len(content) or encoded_chars > options.maximum_encoded_chars:
        raise StateError("Image preparation returned inconsistent coverage or payload length.")
    if (
        total > 1
        and options.maximum_animation_encoded_chars is not None
        and encoded_chars > options.maximum_animation_encoded_chars
    ):
        raise StateError("Image preparation exceeded the animation byte allowance.")
    if (
        tuple(sorted(set(retained + omitted))) != selected
        or len(set(retained + omitted)) != len(retained) + len(omitted)
        or tuple(sorted(omitted)) != omitted
        or outcome != expected_outcome
    ):
        raise StateError("Image preparation returned inconsistent animation coverage.")
    if (
        total > 1
        and len(frames) * expected_geometry.width * expected_geometry.height
        > options.maximum_animation_pixels
    ):
        raise StateError("Image preparation returned inconsistent coverage or payload length.")
    return PreparedVisionImage(
        request.source_sha256,
        request.source_size,
        source_type if isinstance(source_type, str) else None,
        source_geometry,
        orientation,
        tuple(frames),
        total,
        omitted,
        "degraded" if outcome == "degraded" else "sampled" if outcome == "sampled" else "complete",
        exif,
    )
