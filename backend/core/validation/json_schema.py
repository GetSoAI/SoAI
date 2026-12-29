"""SoAI - JSON Schema validation boundary [backend/core/validation/json_schema.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import lru_cache

from jsonschema import exceptions, validators
from referencing.exceptions import Unresolvable

from core.errors.exceptions import ValidationError
from core.serialization.json import serialize_json_compact_stable
from core.serialization.json_parsing import parse_json_dict
from core.types.json import JSONDict, is_json_value

__all__ = (
    "describe_json_schema_mismatch",
    "validate_json_schema",
    "validate_json_schema_instance",
)

_MAX_DESCRIBED_RULE_CHARS: int = 200
_NAME_ONLY_RULES: frozenset[str] = frozenset({"additionalProperties", "required"})


@lru_cache(maxsize=256)
def _check_schema(serialized_schema: str) -> None:
    schema = parse_json_dict(serialized_schema)
    validators.validator_for(schema).check_schema(schema)


def _validate_json_schema(schema: JSONDict, instance: JSONDict | None) -> None:
    try:
        if "$schema" in schema and not isinstance(schema["$schema"], str):
            raise exceptions.SchemaError("JSON Schema dialect must be a string.")
        validator_class = validators.validator_for(schema)
        _check_schema(serialize_json_compact_stable(schema))
        if instance is not None:
            validator_class(schema).validate(instance)
    except (exceptions.SchemaError, exceptions.ValidationError, Unresolvable) as exception:
        if isinstance(exception, exceptions.SchemaError):
            message = "JSON Schema is invalid. Correct the schema and retry."
        elif isinstance(exception, exceptions.ValidationError):
            message = "Generated JSON does not satisfy the requested schema."
        else:
            message = "JSON Schema reference could not be resolved."
        error = ValidationError(message)
        error.public_message = message
        raise error from exception


def validate_json_schema(schema: JSONDict) -> None:
    _validate_json_schema(schema, None)


def validate_json_schema_instance(instance: JSONDict, schema: JSONDict) -> None:
    _validate_json_schema(schema, instance)


def describe_json_schema_mismatch(instance: JSONDict, schema: JSONDict) -> str | None:
    try:
        validate_json_schema_instance(instance, schema)
    except ValidationError as error:
        mismatch = error.__cause__
        if not isinstance(mismatch, exceptions.ValidationError):
            return error.message
        rule = str(mismatch.validator)
        if rule in _NAME_ONLY_RULES:
            return f"{mismatch.json_path}: {mismatch.message}."
        limit = mismatch.validator_value
        expected = serialize_json_compact_stable({rule: limit}) if is_json_value(limit) else rule
        if len(expected) > _MAX_DESCRIBED_RULE_CHARS:
            expected = rule
        return f"{mismatch.json_path} must satisfy {expected}."
    return None
