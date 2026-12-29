"""SoAI - Vision worker request framing [backend/core/media/vision_preparation_request.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.errors.exceptions import ValidationError
from core.media.image_source_constraints import (
    MAXIMUM_FITTED_SOURCE_PIXELS,
    require_complete_image_record,
)
from core.media.vision_image_contracts import VisionPreparationOptions
from core.media.vision_image_policy import VisionImagePolicy
from core.serialization.json import serialize_json_compact_stable
from core.serialization.json_parsing import parse_json_dict
from core.serialization.sha256_hexdigest import is_canonical_sha256_hexdigest
from core.types.json import JSONDict, JSONValue
from core.validation.record_fields import require_bool, require_int

__all__ = ("VisionPreparationRequest",)


@dataclass(frozen=True, slots=True)
class VisionPreparationRequest:
    options: VisionPreparationOptions
    source_size: int
    source_sha256: str
    maximum_source_pixels: int
    prepared_policy: VisionImagePolicy | None = None

    def encode(self) -> str:
        return serialize_json_compact_stable(
            {
                "role": "vision",
                "source_size": self.source_size,
                "source_sha256": self.source_sha256,
                "maximum_source_pixels": self.maximum_source_pixels,
                "prepared_policy": (
                    self.prepared_policy.to_payload() if self.prepared_policy else None
                ),
                "maximum_source_bytes": self.options.maximum_source_bytes,
                "maximum_encoded_chars": self.options.maximum_encoded_chars,
                "maximum_pixels": self.options.maximum_pixels,
                "jpeg_quality": self.options.jpeg_quality,
                "formats": list(self.options.formats),
                "crop": list(self.options.crop) if self.options.crop else None,
                "resize_width": self.options.resize_width,
                "resize_height": self.options.resize_height,
                "frame_indices": (
                    list(self.options.frame_indices) if self.options.frame_indices else None
                ),
                "background": self.options.background,
                "include_exif": self.options.include_exif,
                "animation_policy": self.options.animation_policy,
                "maximum_animation_frames": self.options.maximum_animation_frames,
                "maximum_animation_pixels": self.options.maximum_animation_pixels,
                "maximum_animation_encoded_chars": self.options.maximum_animation_encoded_chars,
            }
        )

    @classmethod
    def decode(cls, raw: str) -> VisionPreparationRequest:
        record = require_complete_image_record(
            parse_json_dict(raw, reject_duplicate_keys=True),
            frozenset(
                {
                    "role",
                    "source_size",
                    "source_sha256",
                    "maximum_source_pixels",
                    "prepared_policy",
                    "maximum_source_bytes",
                    "maximum_encoded_chars",
                    "maximum_pixels",
                    "jpeg_quality",
                    "formats",
                    "crop",
                    "resize_width",
                    "resize_height",
                    "frame_indices",
                    "background",
                    "include_exif",
                    "animation_policy",
                    "maximum_animation_frames",
                    "maximum_animation_pixels",
                    "maximum_animation_encoded_chars",
                }
            ),
            "Vision preparation request",
        )
        digest = record["source_sha256"]
        if (
            record["role"] != "vision"
            or not isinstance(digest, str)
            or not is_canonical_sha256_hexdigest(digest)
        ):
            raise ValidationError("Invalid vision preparation identity.")
        formats = record["formats"]
        if (
            not isinstance(formats, list)
            or not 1 <= len(formats) <= 3
            or not all(value in ("image/webp", "image/png", "image/jpeg") for value in formats)
        ):
            raise ValidationError("Invalid vision preparation encoding policy.")
        background = record["background"]
        if background not in (None, "white", "black"):
            raise ValidationError("Invalid vision inspection background.")
        animation_policy = record["animation_policy"]
        if animation_policy not in ("sample", "reject"):
            raise ValidationError("Invalid vision source animation policy.")
        crop_values = _indices(record["crop"])
        if crop_values is not None and len(crop_values) != 4:
            raise ValidationError("Invalid vision crop rectangle.")
        options = VisionPreparationOptions(
            animation_policy="reject" if animation_policy == "reject" else "sample",
            maximum_source_bytes=_positive(record, "maximum_source_bytes"),
            maximum_encoded_chars=_positive(record, "maximum_encoded_chars"),
            maximum_pixels=_positive(record, "maximum_pixels"),
            jpeg_quality=_positive(record, "jpeg_quality"),
            formats=tuple(
                (
                    "image/webp"
                    if value == "image/webp"
                    else "image/png" if value == "image/png" else "image/jpeg"
                )
                for value in formats
            ),
            crop=(
                (crop_values[0], crop_values[1], crop_values[2], crop_values[3])
                if crop_values is not None
                else None
            ),
            resize_width=_optional_positive(record, "resize_width"),
            resize_height=_optional_positive(record, "resize_height"),
            frame_indices=_indices(record["frame_indices"]),
            background=(
                "white" if background == "white" else "black" if background == "black" else None
            ),
            include_exif=require_bool(
                record["include_exif"], label="include_exif", build_error=ValidationError
            ),
            maximum_animation_frames=require_int(
                record["maximum_animation_frames"],
                label="maximum_animation_frames",
                minimum=0,
                build_error=ValidationError,
            ),
            maximum_animation_pixels=require_int(
                record["maximum_animation_pixels"],
                label="maximum_animation_pixels",
                minimum=0,
                build_error=ValidationError,
            ),
            maximum_animation_encoded_chars=(
                require_int(
                    record["maximum_animation_encoded_chars"],
                    label="maximum_animation_encoded_chars",
                    minimum=0,
                    build_error=ValidationError,
                )
                if record["maximum_animation_encoded_chars"] is not None
                else None
            ),
        )
        size = _positive(record, "source_size")
        pixels = _positive(record, "maximum_source_pixels")
        if (
            size > options.maximum_source_bytes
            or options.maximum_animation_frames > 12
            or options.maximum_animation_pixels > 24_000_000
            or pixels > MAXIMUM_FITTED_SOURCE_PIXELS
        ):
            raise ValidationError("Invalid isolated vision resource limits.")
        policy_value = record["prepared_policy"]
        policy = VisionImagePolicy.decode(policy_value) if policy_value is not None else None
        if policy is not None and policy.prepared_sha256 != digest:
            raise ValidationError("The prepared source digest differs from its owned policy.")
        return cls(options, size, digest, pixels, policy)


def _positive(record: JSONDict, key: str) -> int:
    return require_int(record[key], label=key, minimum=1, build_error=ValidationError)


def _optional_positive(record: JSONDict, key: str) -> int | None:
    return _positive(record, key) if record[key] is not None else None


def _indices(value: JSONValue) -> tuple[int, ...] | None:
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > 12:
        raise ValidationError("Invalid bounded vision index list.")
    return tuple(
        require_int(entry, label="index", minimum=0, build_error=ValidationError) for entry in value
    )
