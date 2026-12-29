"""SoAI - Function tool argument schema validation [backend/core/openai/function_tool_schemas.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from core.errors.exceptions import ValidationError
from core.validation.json_schema import validate_json_schema

if TYPE_CHECKING:
    from core.types.json import JSONValue

__all__ = ("validate_function_tool_schemas",)


def validate_function_tool_schemas(
    tools: JSONValue,
    *,
    request_format: Literal["chat", "responses"],
) -> None:
    if not isinstance(tools, list):
        return
    for index, tool in enumerate(tools):
        if not isinstance(tool, dict) or tool.get("type") != "function":
            continue
        definition = tool.get("function") if request_format == "chat" else tool
        if not isinstance(definition, dict):
            continue
        schema = definition.get("parameters")
        if schema is None:
            continue
        param = f"tools[{index}]." + (
            "function.parameters" if request_format == "chat" else "parameters"
        )
        if not isinstance(schema, dict):
            message = "Function tool parameters must be a JSON Schema object. Correct the schema and retry."
            error = ValidationError(message)
            error.public_message = message
            error.public_param = param
            raise error
        try:
            validate_json_schema(schema)
        except ValidationError as error:
            error.public_param = param
            raise
