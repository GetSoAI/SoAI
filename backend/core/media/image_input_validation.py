"""SoAI - Captured image input resource and fitting validation [backend/core/media/image_input_validation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping

from core.errors.exceptions import ValidationError
from core.media.image_contracts import (
    ImageGeometry,
    ImageInputConstraints,
    ImageOperationDescriptor,
)
from core.media.image_geometry import validate_image_fitting_geometry
from core.media.image_input_snapshot import ImageInputSnapshot, validate_image_input_presence
from core.media.image_request_delivery import uses_studio_edit_canvas
from core.media.image_request_errors import (
    build_image_input_limit_error,
    build_image_request_validation_error,
)
from core.media.image_source_constraints import (
    resolve_image_input_constraints,
    resolve_upscale_padding,
)
from core.types.json import JSONValue

__all__ = ("validate_image_input_constraints",)


def validate_image_input_constraints(
    operation: ImageOperationDescriptor | ImageInputConstraints,
    inputs: tuple[ImageInputSnapshot, ...],
    payload: Mapping[str, JSONValue] | None = None,
) -> ImageGeometry | None:
    input_constraints = (
        resolve_image_input_constraints(
            operation,
            studio_edit_canvas=payload is not None and uses_studio_edit_canvas(operation, payload),
        )
        if isinstance(operation, ImageOperationDescriptor)
        else operation
    )
    constraints = input_constraints.references
    first_reference = None
    validate_image_input_presence(
        operation, tuple((snapshot.role, snapshot.index) for snapshot in inputs)
    )
    total_bytes = 0
    total_pixels = 0
    for snapshot in inputs:
        encoded_bytes = snapshot.execution_bytes
        padding = resolve_upscale_padding(
            snapshot.execution_geometry,
            constraints.preparation.alignment,
            allowed=input_constraints.allow_upscale_padding and snapshot.role == "reference",
        )
        geometry = padding.canvas if padding is not None else snapshot.execution_geometry
        pixels = geometry.width * geometry.height
        if snapshot.source_pixels > constraints.preparation.maximum_source_pixels:
            raise build_image_input_limit_error(
                "The source exceeds the model's original image pixel limit. Select a smaller image.",
                param="mask" if snapshot.role == "mask" else "image",
                details={
                    "index": snapshot.index,
                    "limit_type": "source_pixels",
                    "maximum_source_pixels": constraints.preparation.maximum_source_pixels,
                },
            )
        if (
            encoded_bytes > constraints.maximum_bytes
            or pixels > constraints.maximum_pixels
            or (
                constraints.preparation.policy == "preserve"
                and snapshot.execution_geometry != snapshot.source_geometry
            )
        ):
            raise build_image_input_limit_error(
                f"Input image {snapshot.index} exceeds this model's limit of {constraints.maximum_pixels} pixels and {constraints.maximum_bytes} bytes per image. Select a smaller image.",
                param="mask" if snapshot.role == "mask" else "image",
                details={
                    "index": snapshot.index,
                    "limit_type": (
                        "execution_bytes"
                        if encoded_bytes > constraints.maximum_bytes
                        else "execution_pixels"
                    ),
                    "maximum_pixels": constraints.maximum_pixels,
                    "maximum_bytes": constraints.maximum_bytes,
                },
            )
        validate_image_fitting_geometry(
            snapshot.source_geometry,
            snapshot.execution_geometry,
            constraints.preparation,
            maximum_pixels=constraints.maximum_pixels,
            param="mask" if snapshot.role == "mask" else "image",
            padded=padding is not None,
        )
        if padding is not None and (
            (bound := input_constraints.maximum_execution_geometry) is None
            or geometry.width > bound.width
            or geometry.height > bound.height
        ):
            raise ValidationError("Padded image input exceeds its accepted dimensions.")
        if snapshot.role == "reference" and (
            snapshot.content_type not in constraints.content_types
            or snapshot.runtime_content_type not in constraints.content_types
        ):
            raise build_image_request_validation_error(
                f"Input image {snapshot.index} uses {snapshot.content_type if snapshot.content_type not in constraints.content_types else snapshot.runtime_content_type}, but this model accepts {', '.join(sorted(constraints.content_types))}. Convert the image.",
                param="image",
                reason="image_format_unsupported",
                details={"index": snapshot.index},
            )
        if snapshot.role == "reference" and snapshot.has_alpha and constraints.alpha == "reject":
            raise build_image_request_validation_error(
                f"Input image {snapshot.index} has transparency, which this model does not accept. Flatten the image or remove its alpha channel.",
                param="image",
                reason="image_alpha_unsupported",
                details={"index": snapshot.index},
            )
        if snapshot.role == "reference":
            if first_reference is None:
                first_reference = geometry
            total_bytes += encoded_bytes
            total_pixels += pixels
    if (
        total_bytes > constraints.maximum_total_bytes
        or total_pixels > constraints.maximum_total_pixels
    ):
        raise build_image_input_limit_error(
            f"The input images together exceed this model's limit of {constraints.maximum_total_pixels} pixels and {constraints.maximum_total_bytes} bytes. Use fewer or smaller images.",
            param="image",
            details={
                "limit_type": (
                    "execution_bytes"
                    if total_bytes > constraints.maximum_total_bytes
                    else "execution_pixels"
                ),
                "maximum_pixels": constraints.maximum_total_pixels,
                "maximum_bytes": constraints.maximum_total_bytes,
            },
        )
    return first_reference
