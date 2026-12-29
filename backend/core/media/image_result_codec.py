"""SoAI - Bounded image runtime result codecs and public projection [backend/core/media/image_result_codec.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

from PIL import Image, UnidentifiedImageError

from core.errors.exceptions import ModelOutputContractError, PayloadTooLargeError, ValidationError
from core.files.image_inspection import open_inspected_image
from core.files.inline_image_payload import estimate_inline_image_base64_chars
from core.media.image_contracts import ImageGeometry, ImageOperationDescriptor
from core.media.image_geometry import validate_image_geometry
from core.media.image_outcome_fields import (
    decode_image_actual_seed,
    decode_image_failure,
    encode_image_failure,
)
from core.media.image_runtime_result import (
    ImageBlockedOutput,
    ImageExecutionProvenance,
    ImageFailedOutput,
    ImageProducedOutput,
    ImageRuntimeResult,
)
from core.serialization.base64_values import decode_base64_ascii, encode_base64_ascii
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.record_fields import require_non_empty_str
from core.validation.strict_numbers import (
    require_int_in_range_strict,
    require_positive_int_strict,
)

if TYPE_CHECKING:
    from core.media.image_runtime_result import ImageRuntimeOutcome

__all__ = (
    "decode_image_runtime_result",
    "encode_image_runtime_result",
)


def _produced(
    record: JSONDict,
    index: int,
    operation: ImageOperationDescriptor,
    geometry: ImageGeometry,
    remaining_bytes: int,
    remaining_pixels: int,
) -> ImageProducedOutput:
    if set(record) != {"type", "index", "image_base64", "content_type", "actual_seed"}:
        raise ValidationError("Produced image result fields are invalid.")
    encoded = record["image_base64"]
    content_type = record["content_type"]
    maximum_bytes = min(operation.outputs.maximum_bytes, remaining_bytes)
    maximum_pixels = min(operation.outputs.maximum_pixels, remaining_pixels)
    if not isinstance(encoded, str) or len(encoded) > estimate_inline_image_base64_chars(
        maximum_bytes
    ):
        raise PayloadTooLargeError("Image output exceeds its encoded resource budget.")
    if not isinstance(content_type, str) or content_type not in operation.outputs.content_types:
        raise ValidationError("Image output content type is unsupported.")
    decoded = decode_base64_ascii(encoded, error_message="Image output is not valid base64.")
    with open_inspected_image(
        decoded,
        maximum_bytes=maximum_bytes,
        maximum_pixels=maximum_pixels,
        animation="reject",
        allowed_content_types=frozenset(operation.outputs.content_types),
        orientation_policy="strict",
    ) as inspected:
        actual = ImageGeometry(inspected.width, inspected.height)
        if (
            inspected.orientation != 1
            or inspected.content_type != content_type
            or actual != geometry
        ):
            raise ValidationError(
                "Image output metadata differs from its declared geometry or encoding."
            )
        validate_image_geometry(operation.size, actual)
    return ImageProducedOutput(
        index,
        decoded,
        content_type,
        actual,
        hashlib.sha256(decoded).hexdigest(),
        decode_image_actual_seed(record["actual_seed"]),
    )


def decode_image_runtime_result(
    value: JSONValue,
    *,
    operation: ImageOperationDescriptor,
    requested_count: int,
    expected_geometry: ImageGeometry,
    maximum_total_bytes: int | None = None,
    maximum_total_pixels: int | None = None,
    expected_model: str | None = None,
) -> ImageRuntimeResult:
    try:
        count = require_int_in_range_strict(
            requested_count,
            minimum=operation.outputs.minimum_count,
            maximum=operation.outputs.maximum_count,
            error_message="Requested image count is outside the operation constraints.",
        )
        validate_image_geometry(operation.size, expected_geometry)
        if not is_json_dict(value) or set(value) != {"outcomes", "provenance"}:
            raise ValidationError("Image runtime result fields are invalid.")
        provenance = value["provenance"]
        if not is_json_dict(provenance) or set(provenance) != {"model", "parameter_profile_id"}:
            raise ValidationError("Image execution provenance fields are invalid.")
        model = require_non_empty_str(
            provenance["model"], label="model", build_error=ValidationError
        )
        if expected_model is not None and model != expected_model:
            raise ValidationError("Image execution source model differs from its accepted model.")
        profile = require_non_empty_str(
            provenance["parameter_profile_id"],
            label="parameter_profile_id",
            build_error=ValidationError,
        )
        if profile != operation.parameter_profile_id:
            raise ValidationError("Image runtime result uses a different parameter profile.")
        entries = value["outcomes"]
        if not isinstance(entries, list) or len(entries) != count:
            raise ValidationError("Image runtime outcome count differs from the request.")
        outcomes: list[ImageRuntimeOutcome] = []
        remaining_bytes, remaining_pixels = (
            operation.outputs.maximum_total_bytes,
            operation.outputs.maximum_total_pixels,
        )
        if maximum_total_bytes is not None:
            remaining_bytes = min(
                remaining_bytes,
                require_positive_int_strict(
                    maximum_total_bytes, error_message="Image result byte budget is invalid."
                ),
            )
        if maximum_total_pixels is not None:
            remaining_pixels = min(
                remaining_pixels,
                require_positive_int_strict(
                    maximum_total_pixels, error_message="Image result pixel budget is invalid."
                ),
            )
        for index, entry in enumerate(entries):
            if (
                not is_json_dict(entry)
                or require_int_in_range_strict(
                    entry.get("index"),
                    minimum=0,
                    maximum=count - 1,
                    error_message="Image outcome index is invalid.",
                )
                != index
            ):
                raise ValidationError(
                    "Image runtime outcomes must contain every requested index in order."
                )
            if entry.get("type") == "produced":
                produced = _produced(
                    entry, index, operation, expected_geometry, remaining_bytes, remaining_pixels
                )
                remaining_bytes -= len(produced.image_bytes)
                remaining_pixels -= produced.geometry.width * produced.geometry.height
                outcomes.append(produced)
            elif entry.get("type") == "blocked":
                if set(entry) != {"type", "index", "reason"} or entry["reason"] != "content_filter":
                    raise ValidationError("Blocked image outcome must declare content filtering.")
                outcomes.append(ImageBlockedOutput(index))
            elif entry.get("type") == "failed":
                if set(entry) != {"type", "index", "error"}:
                    raise ValidationError("Failed image outcome requires a canonical public error.")
                outcomes.append(ImageFailedOutput(index, decode_image_failure(entry["error"])))
            else:
                raise ValidationError("Image runtime outcome type is unsupported.")
        return ImageRuntimeResult(tuple(outcomes), ImageExecutionProvenance(model, profile))
    except (
        ValidationError,
        PayloadTooLargeError,
        UnidentifiedImageError,
        Image.DecompressionBombError,
        OSError,
        ValueError,
    ) as exception:
        raise ModelOutputContractError(
            "The image backend returned an invalid or oversized result."
        ) from exception


def encode_image_runtime_result(value: ImageRuntimeResult) -> JSONDict:
    outcomes: list[JSONValue] = []
    for outcome in value.outcomes:
        if isinstance(outcome, ImageProducedOutput):
            outcomes.append(
                {
                    "type": "produced",
                    "index": outcome.index,
                    "image_base64": encode_base64_ascii(outcome.image_bytes),
                    "content_type": outcome.content_type,
                    "actual_seed": outcome.actual_seed,
                }
            )
        elif isinstance(outcome, ImageBlockedOutput):
            outcomes.append({"type": "blocked", "index": outcome.index, "reason": outcome.reason})
        else:
            outcomes.append(
                {
                    "type": "failed",
                    "index": outcome.index,
                    "error": encode_image_failure(outcome.error),
                }
            )
    return {
        "outcomes": outcomes,
        "provenance": {
            "model": value.provenance.model,
            "parameter_profile_id": value.provenance.parameter_profile_id,
        },
    }
