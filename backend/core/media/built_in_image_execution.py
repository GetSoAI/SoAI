"""SoAI - Core built-in image resize execution over owned image inputs [backend/core/media/built_in_image_execution.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING

from core.concurrency.deadlines import deadline_after
from core.errors.exceptions import StateError
from core.media.built_in_image_resampling import (
    resample_image_back_projected,
    resample_image_nearest,
)
from core.media.built_in_image_runtime import (
    BUILT_IN_IMAGE_SCALE_PARAMETER,
    built_in_image_model_descriptor,
)
from core.media.image_contracts import ImageGeometry
from core.media.image_geometry import decode_image_geometry
from core.media.image_output_delivery import resample_encoded_image
from core.media.image_result_codec import encode_image_runtime_result
from core.media.image_runtime_result import (
    ImageExecutionProvenance,
    ImageProducedOutput,
    ImageRuntimeResult,
)
from core.serialization.base64_values import decode_base64_ascii
from core.studio.image_attempt_authority import ImageAttemptAuthority
from core.timing.constants import LONG_REQUEST_TIMEOUT_SEC
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.strict_integer import is_strict_int

if TYPE_CHECKING:
    from collections.abc import Mapping

    from core.concurrency.protocols import CancellationTokenProtocol
    from core.media.built_in_image_identity import BuiltInImageModel
    from core.media.protocols import ImageResampler

__all__ = ("execute_built_in_image_request",)

_INPUT_ERROR = "The built-in resize requires exactly one owned source image."
_OPERATION = "built_in_image.resize"
BUILT_IN_LOSSLESS_INTERMEDIATE_FIELD = "_builtin_image_lossless_intermediate"


def _single(value: JSONValue) -> JSONDict:
    if not isinstance(value, list) or len(value) != 1 or not is_json_dict(value[0]):
        raise StateError(_INPUT_ERROR)
    return value[0]


def _owned_source(payload: JSONDict) -> ImageProducedOutput:
    if payload.get("mask") is not None:
        raise StateError(_INPUT_ERROR)
    reference = _single(payload.get("images"))
    record = _single(payload.get("_image_input_content"))
    content_type = record.get("content_type")
    url = reference.get("image_url")
    if (
        record.get("role") != "reference"
        or record.get("index") != 0
        or not isinstance(content_type, str)
        or not isinstance(url, str)
    ):
        raise StateError(_INPUT_ERROR)
    prefix = f"data:{content_type};base64,"
    if not url.startswith(prefix):
        raise StateError("The built-in resize source encoding differs from its accepted content.")
    data = decode_base64_ascii(
        url.removeprefix(prefix), error_message="The built-in resize source encoding is invalid."
    )
    digest = hashlib.sha256(data).hexdigest()
    if digest != record.get("execution_sha256"):
        raise StateError("The built-in resize source differs from its accepted content.")
    return ImageProducedOutput(
        0, data, content_type, decode_image_geometry(record.get("geometry")), digest, None
    )


def _resampler(model: BuiltInImageModel) -> ImageResampler:
    match model.model_id:
        case "sharp":
            return resample_image_back_projected
        case "pixel":
            return resample_image_nearest
        case _:
            raise StateError(f"The built-in model '{model.model_id}' only resizes at 1x.")


def execute_built_in_image_request(
    model: BuiltInImageModel,
    payload: JSONDict,
    parameters: Mapping[str, JSONValue],
    cancellation: CancellationTokenProtocol,
) -> JSONDict:
    authority = ImageAttemptAuthority.from_dict(payload.get("_image_execution"))
    (operation,) = built_in_image_model_descriptor(model).operations
    factor = parameters.get(BUILT_IN_IMAGE_SCALE_PARAMETER)
    if not is_strict_int(factor) or factor not in model.scale_factors:
        raise StateError("The built-in resize scale differs from its declared factors.")
    output = _owned_source(payload)
    if factor != 1:
        output = resample_encoded_image(
            output,
            ImageGeometry(output.geometry.width * factor, output.geometry.height * factor),
            _resampler(model),
            maximum_bytes=operation.outputs.maximum_bytes,
            cancellation=cancellation,
            deadline=deadline_after(LONG_REQUEST_TIMEOUT_SEC),
            operation=_OPERATION,
            limit_message="The enlarged image exceeds the permitted output byte limit.",
            lossless_intermediate=payload.get(BUILT_IN_LOSSLESS_INTERMEDIATE_FIELD) is True,
        )
    result = ImageRuntimeResult(
        (output,), ImageExecutionProvenance(model.model_id, operation.parameter_profile_id)
    )
    return {
        "type": "completed",
        "image_execution": authority.to_dict(),
        "result": encode_image_runtime_result(result),
    }
