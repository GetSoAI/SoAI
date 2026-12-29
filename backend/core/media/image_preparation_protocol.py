"""SoAI - Private image preparation child messages [backend/core/media/image_preparation_protocol.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Literal

from core.errors.exceptions import StateError, ValidationError
from core.files.image_signature import validate_image_signature
from core.media.image_contracts import IMAGE_CONTENT_TYPES, ImageGeometry
from core.media.image_geometry import decode_image_geometry
from core.media.image_input_preparation import (
    ImageMaskTarget,
    ImagePreparationLimits,
    PreparedImageInput,
)
from core.media.image_source_constraints import (
    MAXIMUM_FITTED_SOURCE_PIXELS,
    decode_image_source_preparation,
    encode_image_source_preparation,
    require_complete_image_record,
)
from core.serialization.json import serialize_json_compact_stable
from core.serialization.json_parsing import parse_json_dict
from core.serialization.sha256_hexdigest import is_canonical_sha256_hexdigest
from core.types.json import JSONDict, JSONValue
from core.validation.record_fields import require_bool, require_int

__all__ = (
    "IMAGE_PREPARATION_METADATA_BYTES",
    "ImagePreparationRequest",
    "decode_prepared_image",
    "encode_prepared_image",
    "read_preparation_frame",
)

IMAGE_PREPARATION_METADATA_BYTES = 16_384


def _geometry(value: ImageGeometry | None) -> JSONDict | None:
    return {"width": value.width, "height": value.height} if value is not None else None


@dataclass(frozen=True, slots=True)
class ImagePreparationRequest:
    role: Literal["reference", "mask"]
    limits: ImagePreparationLimits
    allowed_content_types: frozenset[str]
    mask_target: ImageMaskTarget | None
    source_size: int
    source_sha256: str

    def encode(self) -> str:
        return serialize_json_compact_stable(
            {
                "role": self.role,
                "maximum_source_bytes": self.limits.maximum_source_bytes,
                "maximum_source_pixels": self.limits.maximum_source_pixels,
                "maximum_execution_bytes": self.limits.maximum_execution_bytes,
                "maximum_execution_pixels": self.limits.maximum_execution_pixels,
                "maximum_execution_geometry": _geometry(self.limits.maximum_execution_geometry),
                "allow_upscale_padding": self.limits.allow_upscale_padding,
                "preparation": encode_image_source_preparation(self.limits.preparation),
                "content_types": sorted(self.allowed_content_types),
                "mask_source": _geometry(
                    self.mask_target.source_geometry if self.mask_target else None
                ),
                "mask_execution": _geometry(
                    self.mask_target.execution_geometry if self.mask_target else None
                ),
                "source_size": self.source_size,
                "source_sha256": self.source_sha256,
            }
        )

    @classmethod
    def decode(cls, raw: str) -> ImagePreparationRequest:
        record = require_complete_image_record(
            parse_json_dict(raw, reject_duplicate_keys=True),
            frozenset(
                {
                    "role",
                    "maximum_source_bytes",
                    "maximum_source_pixels",
                    "maximum_execution_bytes",
                    "maximum_execution_pixels",
                    "maximum_execution_geometry",
                    "preparation",
                    "allow_upscale_padding",
                    "content_types",
                    "mask_source",
                    "mask_execution",
                    "source_size",
                    "source_sha256",
                }
            ),
            "Image preparation request",
        )
        role = record["role"]
        content_types = record["content_types"]
        digest = record["source_sha256"]
        mask_source, mask_execution = record["mask_source"], record["mask_execution"]
        maximum_geometry = record["maximum_execution_geometry"]
        if (
            role not in ("reference", "mask")
            or (role == "mask") != (mask_source is not None)
            or ((mask_source is None) != (mask_execution is None))
        ):
            raise ValidationError("Invalid image preparation role or mask target.")
        if not isinstance(digest, str) or not is_canonical_sha256_hexdigest(digest):
            raise ValidationError("Invalid image preparation source digest.")
        if not isinstance(content_types, list) or not all(
            isinstance(item, str) and item in IMAGE_CONTENT_TYPES for item in content_types
        ):
            raise ValidationError("Invalid image preparation content types.")
        limits = ImagePreparationLimits(
            _positive(record, "maximum_source_bytes"),
            _positive(record, "maximum_source_pixels"),
            _positive(record, "maximum_execution_bytes"),
            _positive(record, "maximum_execution_pixels"),
            decode_image_source_preparation(record["preparation"]),
            decode_image_geometry(maximum_geometry) if maximum_geometry is not None else None,
            require_bool(
                record["allow_upscale_padding"],
                label="allow_upscale_padding",
                build_error=ValidationError,
            ),
        )
        source_size = _positive(record, "source_size")
        if (
            limits.preparation.policy != "fit"
            or limits.maximum_source_pixels > MAXIMUM_FITTED_SOURCE_PIXELS
            or not 0 < source_size <= limits.maximum_source_bytes
        ):
            raise ValidationError("Invalid isolated image preparation limits.")
        return cls(
            "mask" if role == "mask" else "reference",
            limits,
            frozenset(item for item in content_types if isinstance(item, str)),
            (
                ImageMaskTarget(
                    decode_image_geometry(mask_source), decode_image_geometry(mask_execution)
                )
                if mask_source is not None
                else None
            ),
            source_size,
            digest,
        )


def _positive(record: JSONDict, key: str) -> int:
    return require_int(record[key], label=key, build_error=ValidationError, minimum=1)


def encode_prepared_image(prepared: PreparedImageInput) -> tuple[JSONDict, bytes]:
    content = prepared.execution_bytes or b""
    return {
        "content_type": prepared.content_type,
        "source": _geometry(prepared.source_geometry),
        "execution": _geometry(prepared.execution_geometry),
        "orientation": prepared.orientation,
        "has_alpha": prepared.has_alpha,
        "execution_bytes": len(content),
        "execution_sha256": hashlib.sha256(content).hexdigest() if content else None,
    }, content


def read_preparation_frame(data: bytes) -> tuple[JSONDict, bytes]:
    line_end = data.find(b"\n", 0, IMAGE_PREPARATION_METADATA_BYTES)
    if line_end <= 0:
        raise StateError("Image preparation returned an invalid frame.")
    return parse_json_dict(data[:line_end], reject_duplicate_keys=True), data[line_end + 1 :]


def decode_prepared_image(
    metadata: JSONValue, content: bytes, request: ImagePreparationRequest
) -> PreparedImageInput:
    record = require_complete_image_record(
        metadata,
        frozenset(
            {
                "content_type",
                "source",
                "execution",
                "orientation",
                "has_alpha",
                "execution_bytes",
                "execution_sha256",
            }
        ),
        "Prepared image",
    )
    content_type = record["content_type"]
    length = require_int(
        record["execution_bytes"], label="execution_bytes", minimum=0, build_error=ValidationError
    )
    orientation = _positive(record, "orientation")
    source = decode_image_geometry(record["source"])
    execution = decode_image_geometry(record["execution"])
    allowed_types = (
        frozenset({"image/png"}) if request.role == "mask" else request.allowed_content_types
    )
    if not isinstance(content_type, str) or content_type not in allowed_types:
        raise StateError("Image preparation returned an unexpected source format.")
    digest = record["execution_sha256"]
    if length != len(content) or length > request.limits.maximum_execution_bytes:
        raise StateError("Image preparation returned inconsistent execution bytes.")
    if content:
        if not isinstance(digest, str) or not is_canonical_sha256_hexdigest(digest):
            raise StateError("Image preparation returned an invalid execution digest.")
    elif digest is not None:
        raise StateError("Image preparation returned an unexpected execution digest.")
    if content and validate_image_signature(content[:32])[1] != "image/png":
        raise StateError("Image preparation returned a non-PNG execution copy.")
    if not content and request.source_size > request.limits.maximum_execution_bytes:
        raise StateError("Image preparation returned an oversized passthrough.")
    if (
        orientation > 8
        or source.width * source.height > request.limits.maximum_source_pixels
        or execution.width * execution.height > request.limits.maximum_execution_pixels
    ):
        raise StateError("Image preparation returned inconsistent geometry.")
    return PreparedImageInput(
        content_type,
        source,
        execution,
        orientation,
        require_bool(record["has_alpha"], label="has_alpha", build_error=ValidationError),
        content or None,
        digest,
    )
