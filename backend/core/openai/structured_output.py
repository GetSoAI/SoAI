"""SoAI - Structured output request schemas [backend/core/openai/structured_output.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from core.errors.exceptions import ValidationError
from core.validation.json_schema import validate_json_schema

if TYPE_CHECKING:
    from core.types.json import JSONValue

__all__ = ("validate_structured_output_schema",)


def validate_structured_output_schema(
    output_format: JSONValue,
    *,
    request_format: Literal["chat", "responses"],
) -> None:
    if not isinstance(output_format, dict) or output_format.get("type") != "json_schema":
        return
    if request_format == "chat":
        definition = output_format.get("json_schema")
        if not isinstance(definition, dict):
            message = "Provide a JSON schema definition in response_format.json_schema."
            error = ValidationError(message)
            error.public_message = message
            error.public_param = "response_format.json_schema"
            raise error
        if "schema" not in definition:
            return
        parameter = "response_format.json_schema.schema"
    else:
        definition = output_format
        parameter = "text.format.schema"
    schema = definition.get("schema")
    if not isinstance(schema, dict):
        message = "The output schema must be a JSON Schema object. Correct the schema and retry."
        error = ValidationError(message)
        error.public_message = message
        error.public_param = parameter
        raise error
    try:
        validate_json_schema(schema)
    except ValidationError as error:
        error.public_param = parameter
        raise
