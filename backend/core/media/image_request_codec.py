"""SoAI - Neutral image request boundary codecs [backend/core/media/image_request_codec.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
from typing import TYPE_CHECKING, TypeGuard

from core.errors.exceptions import ValidationError
from core.media.image_contracts import (
    ImageEditIntent,
    ImageFollowUpUpscale,
    ImageGenerationIntent,
    ImageGeometry,
    ImageInputReference,
    ImageUpscaleIntent,
    image_canonical_parameter_roles,
)
from core.media.image_descriptor_decoding import decode_image_operation
from core.media.image_outcome_fields import require_image_request_seed
from core.media.image_request_errors import image_request_field_path
from core.media.image_request_fields import (
    decode_image_request_geometry,
    decode_image_request_reference,
    invalid_image_request_field,
    require_image_noise_percent,
    require_image_request_fields,
)
from core.types.dict import freeze_json_dict
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.integers import is_strict_int
from core.validation.javascript_integer import JAVASCRIPT_SAFE_INTEGER_MAX
from core.validation.record_fields import require_non_empty_str

if TYPE_CHECKING:
    from core.media.image_contracts import ImageRequest

__all__ = ("IMAGE_PROMPT_MAX_CHARS", "decode_image_request", "encode_image_request")

_COMMON_FIELDS = frozenset({"operation", "model", "parameters", "overrides"})
_INTEGER_ROLES = (
    "width",
    "height",
    "image_count",
    "num_inference_steps",
    "scale_factor",
)
_UPSCALE_ROLES = frozenset({"scale_factor", "image_seed", "num_inference_steps"})
_NOISE_FIELDS = frozenset({"noise_percent"})
_DELIVERY_FIELDS = frozenset({"output_size", "follow_up_upscale"})
IMAGE_PROMPT_MAX_CHARS = 32000
_MAXIMUM_REFERENCES = 16


def _operation_fields(operation: str) -> frozenset[str]:
    if operation == "image_generation":
        return frozenset({"prompt"})
    if operation == "image_edit":
        return frozenset({"prompt", "references", "mask"})
    return frozenset({"source", "target"})


def _is_nonnegative_number(value: JSONValue) -> TypeGuard[int | float]:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and (not isinstance(value, float) or math.isfinite(value))
        and value >= 0
    )


def _invalid_model(_message: str) -> ValidationError:
    return invalid_image_request_field("model must be a nonempty model identifier.", "model")


def _parameters(value: JSONValue, operation: str) -> JSONDict:
    if not is_json_dict(value):
        raise invalid_image_request_field("parameters must be an object.", "parameters")
    roles = _UPSCALE_ROLES if operation == "image_upscale" else image_canonical_parameter_roles()
    for role in sorted(value):
        param = image_request_field_path("parameters", role)
        if role not in roles:
            raise invalid_image_request_field(
                (
                    "Image upscaling accepts only scale_factor, image_seed and num_inference_steps. Set the output size with target."
                    if operation == "image_upscale" and role in image_canonical_parameter_roles()
                    else "The image request contains an unknown parameter. Remove it."
                ),
                param,
                "image_parameter_unknown",
            )
        entry = value[role]
        if entry is None:
            raise invalid_image_request_field(
                "Image parameters cannot be null. Omit the parameter to use the model setting.",
                param,
                "image_request_field_null",
            )
        if role == "image_seed":
            try:
                require_image_request_seed(entry)
            except ValidationError as exception:
                raise invalid_image_request_field(
                    "image_seed must be a nonnegative safe integer or a canonical decimal string up to 9223372036854775807.",
                    param,
                    "image_parameter_invalid",
                ) from exception
        elif role in _INTEGER_ROLES:
            if not is_strict_int(entry) or not 1 <= entry <= JAVASCRIPT_SAFE_INTEGER_MAX:
                raise invalid_image_request_field(
                    f"{role} must be an exact integer of at least 1.",
                    param,
                    "image_parameter_invalid",
                )
        elif role == "negative_prompt":
            if not isinstance(entry, str) or len(entry) > IMAGE_PROMPT_MAX_CHARS:
                raise invalid_image_request_field(
                    f"negative_prompt must be text of at most {IMAGE_PROMPT_MAX_CHARS} characters.",
                    param,
                    "image_parameter_invalid",
                )
        elif not _is_nonnegative_number(entry) or (role == "strength" and entry > 1):
            raise invalid_image_request_field(
                (
                    "strength must be a number from 0 to 1."
                    if role == "strength"
                    else f"{role} must be a finite nonnegative number."
                ),
                param,
                "image_parameter_invalid",
            )
    if operation == "image_generation" and "strength" in value:
        raise invalid_image_request_field(
            "strength applies only to image edits. Remove it from generation requests.",
            "parameters.strength",
            "image_parameter_unknown",
        )
    return value


def _overrides(value: JSONValue) -> JSONDict:
    if not is_json_dict(value):
        raise invalid_image_request_field("overrides must be an object.", "overrides")
    for name in sorted(value):
        if value[name] is None:
            raise invalid_image_request_field(
                "Image parameter overrides cannot be null. Omit the override to use the model setting.",
                image_request_field_path("overrides", name),
                "image_request_field_null",
            )
    return value


def _prompt(value: JSONValue) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > IMAGE_PROMPT_MAX_CHARS:
        raise invalid_image_request_field(
            f"prompt must be nonempty text of at most {IMAGE_PROMPT_MAX_CHARS} characters.",
            "prompt",
            "image_prompt_invalid",
        )
    return value


def _delivery(
    value: JSONDict,
) -> tuple[ImageGeometry | None, ImageFollowUpUpscale | None]:
    output_size = (
        decode_image_request_geometry(value["output_size"], "output_size")
        if "output_size" in value
        else None
    )
    follow_up: ImageFollowUpUpscale | None = None
    if "follow_up_upscale" in value:
        record = value["follow_up_upscale"]
        if not is_json_dict(record):
            raise invalid_image_request_field(
                "follow_up_upscale must be an object.", "follow_up_upscale"
            )
        require_image_request_fields(
            record, frozenset({"model", "output_size"}), "follow_up_upscale"
        )
        follow_up = ImageFollowUpUpscale(
            require_non_empty_str(
                record["model"],
                label="follow_up_upscale.model",
                build_error=lambda _message: invalid_image_request_field(
                    "follow_up_upscale.model must be a nonempty model identifier.",
                    "follow_up_upscale.model",
                ),
            ),
            decode_image_request_geometry(record["output_size"], "follow_up_upscale.output_size"),
        )
    if output_size is not None and follow_up is not None:
        raise invalid_image_request_field(
            "Supply either output_size or follow_up_upscale, not both.", "follow_up_upscale"
        )
    return output_size, follow_up


def decode_image_request(value: JSONValue) -> ImageRequest:
    if not is_json_dict(value):
        raise invalid_image_request_field("The image request must be a JSON object.", "request")
    if "operation" not in value:
        raise invalid_image_request_field(
            "The image request requires its operation.", "operation", "image_request_field_missing"
        )
    try:
        operation = decode_image_operation(value["operation"])
    except ValidationError as exception:
        raise invalid_image_request_field(
            "operation must be image_generation, image_edit or image_upscale.", "operation"
        ) from exception
    require_image_request_fields(
        value,
        _COMMON_FIELDS | _operation_fields(operation),
        "",
        _NOISE_FIELDS if operation == "image_upscale" else _NOISE_FIELDS | _DELIVERY_FIELDS,
    )
    model = require_non_empty_str(value["model"], label="model", build_error=_invalid_model)
    parameters = _parameters(value["parameters"], operation)
    overrides = _overrides(value["overrides"])
    noise_percent = (
        require_image_noise_percent(value["noise_percent"]) if "noise_percent" in value else None
    )
    if operation == "image_upscale":
        return ImageUpscaleIntent(
            model,
            decode_image_request_reference(value["source"], "source"),
            decode_image_request_geometry(value["target"], "target"),
            freeze_json_dict(parameters),
            freeze_json_dict(overrides),
            noise_percent=noise_percent,
        )
    prompt = _prompt(value["prompt"])
    output_size, follow_up = _delivery(value)
    if operation == "image_generation":
        return ImageGenerationIntent(
            model,
            prompt,
            freeze_json_dict(parameters),
            freeze_json_dict(overrides),
            noise_percent=noise_percent,
            output_size=output_size,
            follow_up_upscale=follow_up,
        )
    references = value["references"]
    if not isinstance(references, list) or not 1 <= len(references) <= _MAXIMUM_REFERENCES:
        raise invalid_image_request_field(
            f"references must list 1 to {_MAXIMUM_REFERENCES} input images in order.",
            "references",
            "image_reference_count_unsupported",
        )
    return ImageEditIntent(
        model,
        prompt,
        tuple(
            decode_image_request_reference(reference, f"references[{index}]")
            for index, reference in enumerate(references)
        ),
        (
            decode_image_request_reference(value["mask"], "mask")
            if value["mask"] is not None
            else None
        ),
        freeze_json_dict(parameters),
        freeze_json_dict(overrides),
        output_size=output_size,
        follow_up_upscale=follow_up,
        noise_percent=noise_percent,
    )


def _encode_reference(value: ImageInputReference) -> JSONDict:
    return {"workspace_path": value.workspace_path, "expected_sha256": value.expected_sha256}


def encode_image_request(value: ImageRequest) -> JSONDict:
    result: JSONDict = {
        "operation": value.operation,
        "model": value.model,
        "parameters": dict(value.parameters),
        "overrides": dict(value.overrides),
    }
    if value.noise_percent is not None:
        result["noise_percent"] = value.noise_percent
    if isinstance(value, ImageGenerationIntent):
        result["prompt"] = value.prompt
    elif isinstance(value, ImageEditIntent):
        result.update(
            {
                "prompt": value.prompt,
                "references": [_encode_reference(reference) for reference in value.references],
                "mask": _encode_reference(value.mask) if value.mask is not None else None,
            }
        )
    else:
        result.update(
            {
                "source": _encode_reference(value.source),
                "target": {"width": value.target.width, "height": value.target.height},
            }
        )
    if not isinstance(value, ImageUpscaleIntent):
        if value.output_size is not None:
            result["output_size"] = {
                "width": value.output_size.width,
                "height": value.output_size.height,
            }
        if value.follow_up_upscale is not None:
            result["follow_up_upscale"] = {
                "model": value.follow_up_upscale.model,
                "output_size": {
                    "width": value.follow_up_upscale.output_size.width,
                    "height": value.follow_up_upscale.output_size.height,
                },
            }
    decode_image_request(result)
    return result
