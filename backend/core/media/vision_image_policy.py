"""SoAI - Invocation-owned image preparation authority [backend/core/media/vision_image_policy.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from core.errors.exceptions import ValidationError
from core.media.image_geometry import decode_image_geometry
from core.media.image_source_constraints import require_complete_image_record
from core.media.vision_encoded_allowance import (
    VisionEncodedAllowance,
    record_vision_encoded_allowance,
)
from core.media.vision_image_contracts import (
    PreparedVisionImage,
    VisionPreparationOptions,
    vision_formats_for_transparency,
)
from core.serialization.json import serialize_json_compact_stable_strict
from core.serialization.sha256_hexdigest import is_canonical_sha256_hexdigest
from core.types.json import JSONDict, JSONValue
from core.validation.record_fields import require_int

__all__ = (
    "VisionImagePolicy",
    "build_prepared_vision_policies",
    "record_vision_image_policies",
    "register_prepared_vision_policies",
    "decode_vision_image_policies",
)


@dataclass(frozen=True, slots=True)
class VisionImagePolicy:
    prepared_sha256: str
    content_type: Literal["image/webp", "image/png", "image/jpeg"]
    width: int
    height: int
    formats: tuple[Literal["image/webp", "image/png", "image/jpeg"], ...]
    jpeg_quality: int
    maximum_source_bytes: int
    maximum_encoded_chars: int
    maximum_pixels: int

    @property
    def encoding_identity(self) -> str:
        return serialize_json_compact_stable_strict(
            {
                "content_type": self.content_type,
                "formats": list(self.formats),
                "jpeg_quality": self.jpeg_quality,
                "maximum_source_bytes": self.maximum_source_bytes,
                "maximum_encoded_chars": self.maximum_encoded_chars,
                "maximum_pixels": self.maximum_pixels,
            }
        )

    def to_payload(self) -> JSONDict:
        return {
            "prepared_sha256": self.prepared_sha256,
            "content_type": self.content_type,
            "width": self.width,
            "height": self.height,
            "formats": list(self.formats),
            "jpeg_quality": self.jpeg_quality,
            "maximum_source_bytes": self.maximum_source_bytes,
            "maximum_encoded_chars": self.maximum_encoded_chars,
            "maximum_pixels": self.maximum_pixels,
        }

    @classmethod
    def decode(cls, value: JSONValue) -> VisionImagePolicy:
        record = require_complete_image_record(
            value,
            frozenset(
                {
                    "prepared_sha256",
                    "content_type",
                    "width",
                    "height",
                    "formats",
                    "jpeg_quality",
                    "maximum_source_bytes",
                    "maximum_encoded_chars",
                    "maximum_pixels",
                }
            ),
            "Prepared vision policy",
        )
        digest = record["prepared_sha256"]
        formats = record["formats"]
        mime = record["content_type"]
        if not isinstance(digest, str) or not is_canonical_sha256_hexdigest(digest):
            raise ValidationError("The prepared image policy digest is invalid.")
        if (
            mime not in ("image/webp", "image/png", "image/jpeg")
            or not isinstance(formats, list)
            or not 1 <= len(formats) <= 3
            or not all(entry in ("image/webp", "image/png", "image/jpeg") for entry in formats)
        ):
            raise ValidationError("The prepared image policy encoding is invalid.")
        options = VisionPreparationOptions(
            formats=tuple(
                (
                    "image/webp"
                    if entry == "image/webp"
                    else "image/png" if entry == "image/png" else "image/jpeg"
                )
                for entry in formats
            ),
            jpeg_quality=_positive(record, "jpeg_quality"),
            maximum_source_bytes=_positive(record, "maximum_source_bytes"),
            maximum_encoded_chars=_positive(record, "maximum_encoded_chars"),
            maximum_pixels=_positive(record, "maximum_pixels"),
        )
        geometry = decode_image_geometry({"width": record["width"], "height": record["height"]})
        if mime not in options.formats:
            raise ValidationError("The prepared image encoding is outside its accepted policy.")
        if geometry.width * geometry.height > options.maximum_pixels:
            raise ValidationError("The prepared image policy geometry exceeds its allowance.")
        return cls(
            digest,
            (
                "image/webp"
                if mime == "image/webp"
                else "image/png" if mime == "image/png" else "image/jpeg"
            ),
            geometry.width,
            geometry.height,
            options.formats,
            options.jpeg_quality,
            options.maximum_source_bytes,
            options.maximum_encoded_chars,
            options.maximum_pixels,
        )


def _positive(record: JSONDict, key: str) -> int:
    return require_int(record[key], label=key, minimum=1, build_error=ValidationError)


def decode_vision_image_policies(value: JSONValue) -> list[VisionImagePolicy]:
    if not isinstance(value, list):
        raise ValidationError("Prepared image policies must be an array.")
    return [VisionImagePolicy.decode(entry) for entry in value]


def build_prepared_vision_policies(
    prepared: PreparedVisionImage, options: VisionPreparationOptions
) -> tuple[VisionImagePolicy, ...]:
    policies: list[VisionImagePolicy] = []
    for frame in prepared.frames:
        formats = vision_formats_for_transparency(options.formats, has_alpha=frame.has_alpha)
        if frame.content_type not in formats:
            raise ValidationError("The prepared image encoding cannot preserve its transparency.")
        policies.append(
            VisionImagePolicy(
                frame.sha256,
                frame.content_type,
                frame.geometry.width,
                frame.geometry.height,
                formats,
                options.jpeg_quality,
                options.maximum_source_bytes,
                options.maximum_encoded_chars,
                options.maximum_pixels,
            )
        )
    return tuple(policies)


def record_vision_image_policies(
    policies: list[VisionImagePolicy], additions: tuple[VisionImagePolicy, ...]
) -> None:
    for policy in additions:
        if policy not in policies:
            policies.append(policy)


def register_prepared_vision_policies(
    policies: list[VisionImagePolicy] | None,
    prepared: PreparedVisionImage,
    options: VisionPreparationOptions,
    *,
    encoded_allowances: list[VisionEncodedAllowance] | None = None,
) -> None:
    if policies is None:
        return
    record_vision_image_policies(policies, build_prepared_vision_policies(prepared, options))
    if encoded_allowances is not None and prepared.total_frames > 1:
        record_vision_encoded_allowance(
            encoded_allowances,
            VisionEncodedAllowance(
                options.maximum_encoded_chars, tuple(frame.sha256 for frame in prepared.frames)
            ),
        )
