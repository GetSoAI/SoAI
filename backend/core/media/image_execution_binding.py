"""SoAI - Image routing contract identity [backend/core/media/image_execution_binding.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.media.image_contracts import ImageGeometry, ImageModelDescriptor
from core.media.image_descriptor_decoding import decode_image_operation
from core.media.image_descriptor_encoding import encode_image_model_descriptor
from core.serialization.json import serialize_json_compact_stable
from core.serialization.sha256_hexdigest import is_canonical_sha256_hexdigest
from core.types.dict import FrozenJsonDict
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.record_fields import require_non_empty_str

if TYPE_CHECKING:
    from core.media.image_contracts import ImageOperation

__all__ = ("ImageExecutionBinding", "ImageRequestParameterSnapshot", "image_descriptor_fingerprint")


def image_descriptor_fingerprint(descriptor: ImageModelDescriptor) -> str:
    return hashlib.sha256(
        serialize_json_compact_stable(encode_image_model_descriptor(descriptor)).encode("utf-8")
    ).hexdigest()


@dataclass(frozen=True, slots=True)
class ImageExecutionBinding:
    operation: ImageOperation
    parameter_profile_id: str
    descriptor_fingerprint: str
    parameter_fingerprint: str

    def to_dict(self) -> JSONDict:
        return {
            "operation": self.operation,
            "parameter_profile_id": self.parameter_profile_id,
            "descriptor_fingerprint": self.descriptor_fingerprint,
            "parameter_fingerprint": self.parameter_fingerprint,
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> ImageExecutionBinding:
        if not is_json_dict(value) or set(value) != {
            "operation",
            "parameter_profile_id",
            "descriptor_fingerprint",
            "parameter_fingerprint",
        }:
            raise ValidationError("Image execution binding fields are invalid.")
        descriptor_hash = value["descriptor_fingerprint"]
        parameter_hash = value["parameter_fingerprint"]
        if not (
            isinstance(descriptor_hash, str)
            and isinstance(parameter_hash, str)
            and is_canonical_sha256_hexdigest(descriptor_hash)
            and is_canonical_sha256_hexdigest(parameter_hash)
        ):
            raise ValidationError("Image execution binding fingerprints are invalid.")
        return cls(
            decode_image_operation(value["operation"]),
            require_non_empty_str(
                value["parameter_profile_id"],
                label="parameter_profile_id",
                build_error=ValidationError,
            ),
            descriptor_hash,
            parameter_hash,
        )


@dataclass(frozen=True, slots=True)
class ImageRequestParameterSnapshot:
    binding: ImageExecutionBinding
    parameters: FrozenJsonDict
    parameter_version: int
    parameter_definitions: FrozenJsonDict
    execution_geometry: ImageGeometry
    delivery_geometry: ImageGeometry
