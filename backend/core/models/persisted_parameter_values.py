"""SoAI - Schema-owned decoding of persisted model parameters [backend/core/models/persisted_parameter_values.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.errors.exceptions import ValidationError
from core.models.parameter_schema_contract import (
    definition_has_default,
    read_legacy_string_separator,
    validate_parameter_value,
)
from core.types.json import JSONDict, JSONValue
from core.types.json_value import copy_json_dict

__all__ = (
    "decode_persisted_parameter_values",
    "is_parameter_reset",
    "merge_parameter_defaults",
    "resolve_effective_parameter_values",
)


def decode_persisted_parameter_values(schema: JSONDict, values: JSONDict) -> JSONDict:
    decoded = copy_json_dict(values)
    for name, value in values.items():
        definition = schema.get(name)
        if not isinstance(definition, dict) or not isinstance(value, str):
            continue
        separator = read_legacy_string_separator(definition, name)
        if separator is None:
            continue
        converted: list[JSONValue] = [item.strip() for item in value.split(separator)]
        try:
            validate_parameter_value(definition=definition, value=converted, label=name)
        except ValidationError as exception:
            exception.public_message = (
                "A saved model parameter cannot be converted to its current format. "
                "Update or reset the indicated parameter and retry."
            )
            exception.public_details = {"parameter": name}
            raise
        decoded[name] = converted
    return decoded


def is_parameter_reset(definition: JSONValue, value: JSONValue) -> bool:
    return (
        value is None
        and isinstance(definition, dict)
        and (
            bool(definition.get("request_defaults"))
            or (definition.get("nullable") is False and definition_has_default(definition))
        )
    )


def merge_parameter_defaults(
    schema: JSONDict, values: JSONDict, *, request_endpoint: str | None = None
) -> JSONDict:
    effective: JSONDict = {
        name: definition.get("default")
        for name, definition in schema.items()
        if isinstance(definition, dict) and definition_has_default(definition)
    }
    if request_endpoint is not None:
        for name, definition in schema.items():
            if not isinstance(definition, dict):
                continue
            request_defaults = definition.get("request_defaults")
            if isinstance(request_defaults, dict) and request_endpoint in request_defaults:
                value = request_defaults[request_endpoint]
                validate_parameter_value(definition=definition, value=value, label=name)
                effective[name] = value
    for name, value in values.items():
        definition = schema.get(name)
        if is_parameter_reset(definition, value):
            continue
        effective[name] = value
    return copy_json_dict(effective)


def resolve_effective_parameter_values(
    schema: JSONDict, values: JSONDict, *, request_endpoint: str | None = None
) -> JSONDict:
    return merge_parameter_defaults(
        schema,
        decode_persisted_parameter_values(schema, values),
        request_endpoint=request_endpoint,
    )
