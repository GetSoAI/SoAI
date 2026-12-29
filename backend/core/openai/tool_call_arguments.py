"""SoAI - OpenAI tool-call argument serialization helpers [backend/core/openai/tool_call_arguments.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.mcp.tool_call_arguments import (
    MAX_CALCULATOR_INTEGER_TOKEN_DIGITS,
    MAX_CALCULATOR_INTEGER_TOKENS,
    encode_calculator_argument_integer,
    parse_calculator_argument_integer,
)
from core.serialization.json import serialize_json_compact_stable
from core.serialization.json_decimal_serialization import serialize_json_preserving_decimal_tokens
from core.serialization.json_parsing import MAX_JSON_NESTING_DEPTH, parse_json_value

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "normalize_openai_tool_call_arguments",
    "serialize_openai_tool_call_arguments_for_prompt",
    "should_sanitize_openai_tool_call_arguments",
)


def serialize_openai_tool_call_arguments_for_prompt(
    raw_arguments: JSONValue, *, tool_name: str = ""
) -> str:
    _arguments_payload, arguments_json, arguments_error = normalize_openai_tool_call_arguments(
        raw_arguments,
        tool_name=tool_name,
    )
    if arguments_error is None:
        return arguments_json
    return "{}"


def should_sanitize_openai_tool_call_arguments(
    raw_arguments: JSONValue, *, tool_name: str = ""
) -> bool:
    if raw_arguments is None:
        return False
    if isinstance(raw_arguments, str):
        _arguments, _serialized, error = normalize_openai_tool_call_arguments(
            raw_arguments, tool_name=tool_name
        )
        return error is not None
    return not isinstance(raw_arguments, dict)


def normalize_openai_tool_call_arguments(
    raw_arguments: JSONValue,
    *,
    tool_name: str = "",
    sort_keys: bool = False,
) -> tuple[JSONDict | None, str, str | None]:
    calculator = tool_name.strip() == "calculator"
    integer_encoder = encode_calculator_argument_integer if calculator else None
    if raw_arguments is None:
        return (None, "{}", "Tool arguments are required.")
    parsed: JSONValue = raw_arguments
    if isinstance(raw_arguments, str):
        try:
            parsed = parse_json_value(
                raw_arguments,
                preserve_decimal_tokens=True,
                reject_duplicate_keys=True,
                max_depth=MAX_JSON_NESTING_DEPTH,
                integer_parser=parse_calculator_argument_integer if calculator else None,
                max_integer_token_digits=(
                    MAX_CALCULATOR_INTEGER_TOKEN_DIGITS if calculator else None
                ),
                max_integer_tokens=MAX_CALCULATOR_INTEGER_TOKENS if calculator else 0,
            )
        except ValidationError:
            return (
                None,
                serialize_json_compact_stable({"raw": raw_arguments}),
                "Tool arguments must be valid JSON.",
            )
    if not isinstance(parsed, dict):
        return (
            None,
            serialize_json_compact_stable({"raw": raw_arguments}),
            "Tool arguments must be a JSON object.",
        )
    arguments_dict: JSONDict = dict(parsed)
    try:
        arguments_json = serialize_json_preserving_decimal_tokens(
            arguments_dict, integer_encoder=integer_encoder, sort_keys=sort_keys
        )
    except ValueError:
        if not calculator:
            raise
        return (
            None,
            (
                serialize_json_compact_stable({"raw": raw_arguments})
                if isinstance(raw_arguments, str)
                else "{}"
            ),
            "Tool arguments must be valid JSON.",
        )
    return (arguments_dict, arguments_json, None)
