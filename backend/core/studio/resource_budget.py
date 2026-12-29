"""SoAI - Immutable Core byte and pixel budgets for accepted images [backend/core/studio/resource_budget.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import PayloadTooLargeError, ValidationError
from core.ipc.settings import IPC_MAX_MESSAGE_BYTES, resolve_ipc_max_message_bytes
from core.media.image_contracts import ImageGeometry
from core.media.image_source_constraints import MAXIMUM_FITTED_SOURCE_PIXELS
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.strict_numbers import require_int_in_range_strict, require_positive_int_strict

if TYPE_CHECKING:
    from core.config.protocols import ConfigProtocol
    from core.media.image_contracts import ImageInputConstraints
    from core.media.image_input_snapshot import ImageInputSnapshot
    from core.studio.image_artifacts import ImageProducedArtifact

__all__ = ("ImageCapturePolicy", "ImageResourceBudget", "resolve_image_input_ipc_byte_limit")

_RGBA_BYTES_PER_PIXEL = 4
_SOURCE_PEAK_BYTES_PER_PIXEL = 12
_DECODE_PIXEL_CEILING = IPC_MAX_MESSAGE_BYTES // _SOURCE_PEAK_BYTES_PER_PIXEL
_INLINE_SOURCE_PIXEL_CEILING = 8192 * 8192


def resolve_image_input_ipc_byte_limit(config: ConfigProtocol) -> int:
    return (resolve_ipc_max_message_bytes(config) // 4) * 3


@dataclass(frozen=True, slots=True)
class ImageCapturePolicy:
    constraints: ImageInputConstraints
    maximum_total_bytes: int
    maximum_total_pixels: int
    maximum_source_pixels: int
    maximum_inline_source_pixels: int

    def __post_init__(self) -> None:
        for limit in (
            self.maximum_total_bytes,
            self.maximum_total_pixels,
            self.maximum_source_pixels,
        ):
            require_positive_int_strict(
                limit, error_message="Image capture limits must be positive."
            )
        require_int_in_range_strict(
            self.maximum_inline_source_pixels,
            minimum=0,
            maximum=self.maximum_total_pixels,
            error_message="Inline image decoding exceeds its capture pixel budget.",
        )

    def reference_execution_pixels(
        self, remaining_reference_pixels: int, remaining_pixels: int, *, binds_mask: bool
    ) -> int:
        return min(
            self.constraints.references.maximum_pixels,
            remaining_reference_pixels,
            remaining_pixels // (2 if binds_mask else 1),
        )


@dataclass(frozen=True, slots=True)
class ImageResourceBudget:
    maximum_bytes: int
    maximum_pixels: int
    maximum_source_pixels: int

    def __post_init__(self) -> None:
        require_positive_int_strict(
            self.maximum_bytes, error_message="Image byte budget must be positive."
        )
        require_positive_int_strict(
            self.maximum_pixels, error_message="Image pixel budget must be positive."
        )
        if self.maximum_bytes > IPC_MAX_MESSAGE_BYTES:
            raise ValidationError("Image byte budget exceeds the Core IPC policy ceiling.")
        require_positive_int_strict(
            self.maximum_source_pixels, error_message="Image source pixel budget must be positive."
        )
        if self.maximum_pixels * _RGBA_BYTES_PER_PIXEL > self.maximum_bytes:
            raise ValidationError(
                "Image pixel budget exceeds its canonical RGBA allocation budget."
            )
        if (
            self.maximum_source_pixels < self.maximum_pixels
            or self.maximum_source_pixels > MAXIMUM_FITTED_SOURCE_PIXELS
        ):
            raise ValidationError("Image source pixel budget contradicts its allocation ceiling.")

    @classmethod
    def from_config(cls, config: ConfigProtocol) -> ImageResourceBudget:
        allocation_bytes = resolve_ipc_max_message_bytes(config)
        maximum_pixels = min(allocation_bytes // _RGBA_BYTES_PER_PIXEL, _DECODE_PIXEL_CEILING)
        return cls(
            allocation_bytes,
            maximum_pixels,
            MAXIMUM_FITTED_SOURCE_PIXELS,
        )

    def validate_inputs(self, inputs: tuple[ImageInputSnapshot, ...]) -> None:
        if (
            sum(snapshot.execution_bytes for snapshot in inputs) > self.maximum_bytes
            or sum(snapshot.execution_pixels for snapshot in inputs) > self.maximum_pixels
            or any(snapshot.source_pixels > self.maximum_source_pixels for snapshot in inputs)
        ):
            failure = PayloadTooLargeError(
                "Accepted image inputs exceed their Core resource budget."
            )
            failure.public_message = "The image inputs exceed the Core size or pixel limit. Select smaller images or fewer inputs and submit again."
            failure.public_param = "image"
            raise failure

    def capture_policies(
        self, policies: tuple[ImageInputConstraints, ...], *, transport_bytes: int, has_mask: bool
    ) -> tuple[ImageCapturePolicy, ...]:
        return tuple(self._capture_policy(policy, transport_bytes, has_mask) for policy in policies)

    def _capture_policy(
        self, constraints: ImageInputConstraints, transport_bytes: int, has_mask: bool
    ) -> ImageCapturePolicy:
        references = constraints.references
        source_bytes = min(self.maximum_bytes, transport_bytes)
        source_pixels = self.maximum_source_pixels
        if references.preparation.policy == "preserve":
            source_pixels = min(source_pixels, self.maximum_pixels)
            source_bytes = min(
                source_bytes,
                references.maximum_total_bytes + (references.maximum_bytes if has_mask else 0),
            )
        return ImageCapturePolicy(
            constraints,
            source_bytes,
            self.maximum_pixels,
            min(source_pixels, references.preparation.maximum_source_pixels),
            min(
                self.maximum_bytes // _SOURCE_PEAK_BYTES_PER_PIXEL,
                self.maximum_pixels,
                _INLINE_SOURCE_PIXEL_CEILING,
            ),
        )

    def validate_outputs(self, geometry: ImageGeometry, count: int) -> None:
        require_positive_int_strict(count, error_message="Image output count must be positive.")
        if geometry.width * geometry.height * count > self.maximum_pixels:
            failure = PayloadTooLargeError(
                "Requested image size and count exceed the accepted Core resource budget."
            )
            failure.public_message = "The requested image size and count exceed the Core image resource limit. Reduce the image dimensions or count and submit again."
            failure.public_param = "size"
            raise failure

    def validate_output_stages(self, outputs: tuple[ImageProducedArtifact, ...]) -> None:
        if (
            sum(output.staged.file_identity.size for output in outputs) > self.maximum_bytes
            or sum(output.geometry.width * output.geometry.height for output in outputs)
            > self.maximum_pixels
        ):
            failure = PayloadTooLargeError("Image output stages exceed their accepted Core budget.")
            failure.public_message = "The image outputs exceed the accepted size or pixel limit. Reduce the image dimensions or count before submitting again."
            raise failure

    def to_dict(self) -> JSONDict:
        return {
            "maximum_bytes": self.maximum_bytes,
            "maximum_pixels": self.maximum_pixels,
            "maximum_source_pixels": self.maximum_source_pixels,
        }

    @classmethod
    def from_dict(cls, value: JSONValue) -> ImageResourceBudget:
        if not is_json_dict(value) or set(value) != {
            "maximum_bytes",
            "maximum_pixels",
            "maximum_source_pixels",
        }:
            raise ValidationError("Accepted image resource budget fields are invalid.")
        return cls(
            require_positive_int_strict(
                value["maximum_bytes"], error_message="Image byte budget must be positive."
            ),
            require_positive_int_strict(
                value["maximum_pixels"], error_message="Image pixel budget must be positive."
            ),
            require_positive_int_strict(
                value["maximum_source_pixels"],
                error_message="Image source pixel budget must be positive.",
            ),
        )
