"""SoAI - Owned inspected image input records [backend/core/media/image_input_snapshot.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from core.errors.exceptions import ValidationError
from core.files.commit_receipt import FileCommitReceipt
from core.files.file_identity import FileIdentity
from core.media.image_contracts import (
    IMAGE_CONTENT_TYPES,
    ImageGeometry,
    ImageInputConstraints,
    ImageOperationDescriptor,
)
from core.media.image_geometry import decode_image_geometry
from core.media.image_request_errors import (
    build_image_request_validation_error,
)
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.record_fields import require_bool, require_int, require_non_empty_str

__all__ = (
    "ImageInputSnapshot",
    "validate_image_input_order",
    "validate_image_input_presence",
)


def validate_image_input_order(inputs: tuple[tuple[Literal["reference", "mask"], int], ...]) -> int:
    reference_count = 0
    mask_seen = False
    for role, index in inputs:
        require_int(index, label="index", minimum=0, build_error=ValidationError)
        if role == "reference":
            if mask_seen or index != reference_count:
                raise ValidationError("Image input references must retain their accepted order.")
            reference_count += 1
        elif role == "mask":
            if mask_seen or reference_count == 0 or index != 0:
                raise ValidationError("Image mask requires exactly one input-zero binding.")
            mask_seen = True
        else:
            raise ValidationError("Image input role is invalid.")
    return reference_count


def validate_image_input_presence(
    operation: ImageOperationDescriptor | ImageInputConstraints,
    inputs: tuple[tuple[Literal["reference", "mask"], int], ...],
) -> None:
    reference_count = validate_image_input_order(inputs)
    minimum, maximum = operation.references.minimum_count, operation.references.maximum_count
    if not minimum <= reference_count <= maximum:
        raise build_image_request_validation_error(
            f"This model accepts {minimum} to {maximum} input images, but {reference_count} were supplied.",
            param="image",
            reason="image_reference_count_unsupported",
            details={"minimum_count": minimum, "maximum_count": maximum},
        )
    mask_present = any(role == "mask" for role, _ in inputs)
    if mask_present and operation.mask.mode == "forbidden":
        raise build_image_request_validation_error(
            "This model does not accept a mask. Remove the mask or select a model that supports masked edits.",
            param="mask",
            reason="image_mask_unsupported",
        )
    if not mask_present and operation.mask.mode == "required":
        raise build_image_request_validation_error(
            "This model requires a mask. Add a PNG mask whose transparent pixels mark the area to change.",
            param="mask",
            reason="image_mask_required",
        )


@dataclass(frozen=True, slots=True)
class ImageInputSnapshot:
    role: Literal["reference", "mask"]
    index: int
    source_identity: FileIdentity
    original: FileCommitReceipt
    content_type: str
    source_geometry: ImageGeometry
    execution_geometry: ImageGeometry
    orientation: int
    has_alpha: bool
    execution_copy: FileCommitReceipt | None = None
    execution_content_type: str | None = None

    def __post_init__(self) -> None:
        if self.role not in {"reference", "mask"}:
            raise ValidationError("Image input role is invalid.")
        require_int(self.index, label="index", minimum=0, build_error=ValidationError)
        require_int(self.orientation, label="orientation", minimum=1, build_error=ValidationError)
        if self.orientation > 8:
            raise ValidationError("Image input orientation is invalid.")
        if self.role == "mask" and self.index != 0:
            raise ValidationError("Image mask must reference input zero.")
        if not self.source_identity.is_regular_file or self.source_identity.size <= 0:
            raise ValidationError("Image input requires a nonempty regular source.")
        if self.original.file_identity.size != self.source_identity.size:
            raise ValidationError("Image input capture size differs from its source.")
        if self.source_identity.matches_file_object(self.original.file_identity):
            raise ValidationError("Image input capture must own independent source bytes.")
        if self.execution_copy is not None and (
            self.source_identity.matches_file_object(self.execution_copy.file_identity)
            or self.original.file_identity.matches_file_object(self.execution_copy.file_identity)
        ):
            raise ValidationError("Image execution copy must own independent content.")
        if (
            self.orientation != 1 or self.execution_geometry != self.source_geometry
        ) and self.execution_copy is None:
            raise ValidationError("Transformed image input requires a recorded execution copy.")
        if (
            self.execution_geometry.width > self.source_geometry.width
            or self.execution_geometry.height > self.source_geometry.height
        ):
            raise ValidationError("Image input preparation cannot enlarge its source.")
        if (self.execution_copy is None) != (self.execution_content_type is None):
            raise ValidationError("Image execution copy requires its recorded content type.")
        if self.execution_content_type is not None and self.execution_content_type != "image/png":
            raise ValidationError("Normalized image execution copies require lossless PNG content.")
        require_bool(self.has_alpha, label="has_alpha", build_error=ValidationError)
        for geometry in (self.source_geometry, self.execution_geometry):
            decode_image_geometry({"width": geometry.width, "height": geometry.height})
        require_non_empty_str(self.content_type, label="content_type", build_error=ValidationError)
        if self.content_type not in IMAGE_CONTENT_TYPES:
            raise ValidationError("Image input content type is unsupported.")
        if self.role == "mask" and (self.content_type != "image/png" or not self.has_alpha):
            raise ValidationError("Image masks require canonical PNG content with alpha.")

    @property
    def runtime_content_type(self) -> str:
        return self.execution_content_type or self.content_type

    @property
    def execution_bytes(self) -> int:
        return (self.execution_copy or self.original).file_identity.size

    @property
    def source_pixels(self) -> int:
        return self.source_geometry.width * self.source_geometry.height

    @property
    def execution_pixels(self) -> int:
        return self.execution_geometry.width * self.execution_geometry.height

    def to_dict(self) -> JSONDict:
        return {
            "role": self.role,
            "index": self.index,
            "source_identity": self.source_identity.to_dict(),
            "original": self.original.to_dict(),
            "content_type": self.content_type,
            "source_geometry": {
                "width": self.source_geometry.width,
                "height": self.source_geometry.height,
            },
            "execution_geometry": {
                "width": self.execution_geometry.width,
                "height": self.execution_geometry.height,
            },
            "orientation": self.orientation,
            "has_alpha": self.has_alpha,
            "execution_copy": (
                self.execution_copy.to_dict() if self.execution_copy is not None else None
            ),
            "execution_content_type": self.execution_content_type,
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> ImageInputSnapshot:
        if not is_json_dict(value) or set(value) != {
            "role",
            "index",
            "source_identity",
            "original",
            "content_type",
            "source_geometry",
            "execution_geometry",
            "orientation",
            "has_alpha",
            "execution_copy",
            "execution_content_type",
        }:
            raise ValidationError("Image input snapshot fields are invalid.")
        role_value = value["role"]
        role: Literal["reference", "mask"]
        if role_value == "reference":
            role = "reference"
        elif role_value == "mask":
            role = "mask"
        else:
            raise ValidationError("Image input role is invalid.")
        return cls(
            role=role,
            index=require_int(
                value["index"], label="index", minimum=0, build_error=ValidationError
            ),
            source_identity=FileIdentity.from_dict(value["source_identity"]),
            original=FileCommitReceipt.from_dict(value["original"]),
            content_type=require_non_empty_str(
                value["content_type"], label="content_type", build_error=ValidationError
            ),
            source_geometry=decode_image_geometry(value["source_geometry"]),
            execution_geometry=decode_image_geometry(value["execution_geometry"]),
            orientation=require_int(
                value["orientation"], label="orientation", minimum=1, build_error=ValidationError
            ),
            has_alpha=require_bool(
                value["has_alpha"], label="has_alpha", build_error=ValidationError
            ),
            execution_copy=(
                FileCommitReceipt.from_dict(value["execution_copy"])
                if value["execution_copy"] is not None
                else None
            ),
            execution_content_type=(
                require_non_empty_str(
                    value["execution_content_type"],
                    label="execution_content_type",
                    build_error=ValidationError,
                )
                if value["execution_content_type"] is not None
                else None
            ),
        )
