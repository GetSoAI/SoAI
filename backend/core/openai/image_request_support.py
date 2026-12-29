"""SoAI - Model-declared image request support [backend/core/openai/image_request_support.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping

from core.errors.exceptions import ValidationError
from core.media.image_contracts import image_runtime_extension_fields
from core.media.image_descriptor_decoding import require_image_model_descriptor
from core.media.image_request_errors import build_image_request_validation_error
from core.media.image_request_sources import image_request_has_mask, read_image_request_sources
from core.models.parameter_schema_contract import (
    validate_parameter_definition,
    validate_parameter_value,
)
from core.types.json import JSONDict, JSONValue, is_json_dict
from core.validation.strict_numbers import require_int_in_range_strict

__all__ = (
    "build_image_request_requirements",
    "image_request_support_error",
    "validate_image_request_support_declaration",
)

_IMAGE_FIELDS = (
    "n",
    "size",
    "quality",
    "response_format",
    "style",
    "background",
    "moderation",
    "output_format",
    "output_compression",
    "partial_images",
    "stream",
    "input_fidelity",
)
_IMAGE_OPERATIONS = frozenset(
    {"image_generation", "image_edit", "image_variation", "image_upscale"}
)
_LOCAL_PROVIDER_OPTIONS = frozenset(
    {
        "quality",
        "style",
        "moderation",
        "background",
        "input_fidelity",
        "output_compression",
        "partial_images",
    }
)


def build_image_request_requirements(payload: Mapping[str, JSONValue]) -> JSONDict | None:
    operation = payload.get("_request_type")
    if not isinstance(operation, str) or operation not in _IMAGE_OPERATIONS:
        return None
    parameters = {
        name: payload[name]
        for name in (*_IMAGE_FIELDS, *sorted(image_runtime_extension_fields()))
        if name in payload
    }
    if "image_count" in payload:
        if "n" in parameters:
            raise build_image_request_validation_error(
                "Image count was supplied more than once.", param="n"
            )
        parameters["n"] = payload["image_count"]
    return {
        "operation": operation,
        "parameters": parameters,
        "input_image_count": len(read_image_request_sources(payload))
        + int(payload.get("image_temp_path") is not None),
        "has_mask": image_request_has_mask(payload),
        "input_transport": (
            "json" if operation == "image_generation" or "images" in payload else "multipart"
        ),
        "supplied_null_fields": payload.get("_image_supplied_null_fields", []),
    }


def validate_image_request_support_declaration(value: JSONValue) -> None:
    if not is_json_dict(value) or value.keys() - _IMAGE_OPERATIONS:
        raise ValidationError("Model image_request_support has invalid operations.")
    for operation, support in value.items():
        if not is_json_dict(support) or support.keys() != {
            "parameters",
            "maximum_input_images",
            "input_transports",
        }:
            raise ValidationError("Model image request support has invalid fields.")
        parameters = support["parameters"]
        if not is_json_dict(parameters):
            raise ValidationError("Model image request parameters must be an object.")
        for name, definition in parameters.items():
            if name not in {
                *_IMAGE_FIELDS,
                *image_runtime_extension_fields(),
                "mask",
            } or not is_json_dict(definition):
                raise ValidationError("Model image request parameter is invalid.")
            validate_parameter_definition(name, definition)
        require_int_in_range_strict(
            support["maximum_input_images"],
            error_message=f"{operation}.maximum_input_images must be an integer from 0 to 16.",
            minimum=0,
            maximum=16,
        )
        transports = support["input_transports"]
        if (
            not isinstance(transports, list)
            or not transports
            or any(transport not in ("json", "multipart") for transport in transports)
        ):
            raise ValidationError("Model image input transports are invalid.")


def image_request_support_error(
    model_info: Mapping[str, JSONValue], requirements: Mapping[str, JSONValue]
) -> ValidationError | None:
    operation = requirements.get("operation")
    parameters = requirements.get("parameters")
    if (
        not isinstance(operation, str)
        or operation not in _IMAGE_OPERATIONS
        or not is_json_dict(parameters)
    ):
        return build_image_request_validation_error("Image request requirements are invalid.")
    if "image_descriptor" in model_info:
        return _local_image_request_error(model_info, requirements, operation, parameters)
    if operation == "image_upscale":
        return build_image_request_validation_error(
            "Image upscaling requires an affirmative image contract. Select a model that declares upscaling support."
        )
    extension = next(
        (name for name in sorted(image_runtime_extension_fields()) if name in parameters), None
    )
    if extension is not None:
        return build_image_request_validation_error(
            "The selected model does not declare support for image runtime extensions. Omit the indicated parameter or select a model that supports it.",
            param=extension,
            reason="image_runtime_extensions_unsupported",
        )
    declaration = model_info.get("image_request_support")
    try:
        validate_image_request_support_declaration(declaration)
    except ValidationError:
        return build_image_request_validation_error(
            "The model has no valid image request declaration. Update its plugin and rediscover the model, then retry."
        )
    if not isinstance(declaration, dict):
        raise ValidationError("Validated image request declaration is not an object.")
    support = declaration.get(operation)
    if not isinstance(support, dict):
        return build_image_request_validation_error(
            "The model does not declare support for this image operation."
        )
    count = require_int_in_range_strict(
        requirements.get("input_image_count"),
        error_message="Image count must be an integer from 0 to 16.",
        minimum=0,
        maximum=16,
    )
    maximum = require_int_in_range_strict(
        support["maximum_input_images"],
        error_message="Maximum input images must be an integer from 0 to 16.",
        minimum=0,
        maximum=16,
    )
    if count > maximum or (operation in ("image_edit", "image_variation") and count == 0):
        return build_image_request_validation_error(
            "The image input count exceeds the model's declared limits.", param="image"
        )
    transports = support["input_transports"]
    if not isinstance(transports, list) or requirements.get("input_transport") not in transports:
        return build_image_request_validation_error(
            "The model does not support this image input transport.", param="image"
        )
    definitions = support["parameters"]
    if not is_json_dict(definitions):
        raise ValidationError("Validated image parameter definitions are not an object.")
    supplied = {**parameters, **({"mask": True} if requirements.get("has_mask") else {})}
    for name, parameter in supplied.items():
        definition = definitions.get(name)
        if not is_json_dict(definition):
            return build_image_request_validation_error(
                "The model does not support the supplied image parameter. Omit it or select a compatible model.",
                param=name,
            )
        try:
            validate_parameter_value(definition=definition, value=parameter, label=name)
        except ValidationError as exception:
            return build_image_request_validation_error(str(exception), param=name)
    return None


def _local_image_request_error(
    model_info: Mapping[str, JSONValue],
    requirements: Mapping[str, JSONValue],
    operation: str,
    parameters: JSONDict,
) -> ValidationError | None:
    try:
        descriptor = require_image_model_descriptor(model_info["image_descriptor"])
    except ValidationError as exception:
        return exception
    if not any(entry.operation == operation for entry in descriptor.operations):
        return build_image_request_validation_error(
            "The image descriptor does not support this operation."
        )
    if requirements.get("supplied_null_fields"):
        return build_image_request_validation_error(
            "Supplied image parameters cannot be null. Omit the field to use the model setting."
        )
    if (
        parameters.get("stream") not in (None, False)
        or parameters.get("response_format", "b64_json") != "b64_json"
    ):
        return build_image_request_validation_error(
            "The declared image contract requires non-streaming base64 output. Use stream=false and response_format=b64_json.",
            param="stream" if parameters.get("stream") not in (None, False) else "response_format",
        )
    if parameters.keys() & _LOCAL_PROVIDER_OPTIONS:
        return build_image_request_validation_error(
            "The declared image contract does not support the supplied provider options. Remove provider-specific options or select a compatible model."
        )
    return None
