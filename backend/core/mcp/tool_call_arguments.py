"""SoAI - MCP tools/call argument normalization [backend/core/mcp/tool_call_arguments.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from core.math.expression_limits import MAX_INTEGER_BITS, MAX_VARIABLES
from core.mcp.argument_numbers import parse_timeout_ms_value
from core.serialization.json import serialize_json_compact_stable
from core.serialization.json_numbers import JSONDecimalNumber, exact_json_decimal_integer
from core.serialization.json_parsing import MAX_JSON_NESTING_DEPTH, parse_json_value
from core.types.json_value import is_json_value
from core.validation.decimal_tokens import parse_exact_decimal_token
from core.validation.integers import coerce_exact_int_or_none

if TYPE_CHECKING:
    from collections.abc import Hashable, Iterator

    from core.serialization.strict_json import StrictJSONOriginalMembers
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "MAX_CALCULATOR_INTEGER_TOKEN_DIGITS",
    "MAX_CALCULATOR_INTEGER_TOKENS",
    "MCPToolCallArguments",
    "parse_mcp_tool_call_arguments",
    "parse_mcp_json_body",
    "encode_mcp_json_integer",
    "parse_calculator_argument_integer",
    "encode_calculator_argument_integer",
    "is_calculator_variable_path",
    "calculator_call_arguments",
)

MAX_CALCULATOR_INTEGER_TOKEN_DIGITS = MAX_INTEGER_BITS * 30103 // 100000 + 1
MAX_CALCULATOR_INTEGER_TOKENS = MAX_VARIABLES


def is_calculator_variable_path(path: tuple[Hashable, ...], arguments: JSONValue) -> bool:
    if len(path) != 2 or path[0] != "variables" or not isinstance(path[1], str):
        return False
    variables = arguments.get("variables") if isinstance(arguments, dict) else None
    return isinstance(variables, dict) and len(variables) <= MAX_VARIABLES


def parse_calculator_argument_integer(
    token: str, path: tuple[Hashable, ...], arguments: JSONValue
) -> int:
    if not is_calculator_variable_path(path, arguments):
        return int(token)
    if len(token) - token.startswith("-") > MAX_CALCULATOR_INTEGER_TOKEN_DIGITS:
        raise ValueError("Calculator integer exceeds its size limit.")
    value = int(parse_exact_decimal_token(token))
    if value.bit_length() > MAX_INTEGER_BITS:
        raise ValueError("Calculator integer exceeds its size limit.")
    return value


def encode_calculator_argument_integer(
    value: int, path: tuple[Hashable, ...], arguments: JSONValue
) -> str:
    if not is_calculator_variable_path(path, arguments):
        return serialize_json_compact_stable(value)
    if value.bit_length() > MAX_INTEGER_BITS:
        raise ValueError("Calculator integer exceeds its size limit.")
    return str(Decimal(value))


def _is_calculator_name(name: JSONValue) -> bool:
    return isinstance(name, str) and name.strip() == "calculator"


def _calculator_parameters(parameters: JSONValue) -> Mapping[str, JSONValue] | None:
    if isinstance(parameters, Mapping) and _is_calculator_name(parameters.get("name")):
        return parameters
    return None


def calculator_call_arguments(parameters: JSONValue) -> JSONDict | None:
    call = _calculator_parameters(parameters)
    arguments = call.get("arguments") if call is not None else None
    return arguments if isinstance(arguments, dict) else None


def _calculator_arguments_at_path(body: JSONValue, path: tuple[Hashable, ...]) -> JSONValue:
    if (
        isinstance(body, dict)
        and body.get("method") == "tools/call"
        and path[:2] == ("params", "arguments")
    ):
        return calculator_call_arguments(body.get("params"))
    return None


def _calculator_unique_key_objects(
    body: JSONValue, original_members: StrictJSONOriginalMembers
) -> Iterator[Mapping[str, JSONValue]]:
    if not isinstance(body, dict):
        return
    members = original_members(body)
    if ("method", "tools/call") not in members:
        return
    parameters = next(
        (
            value
            for key, value in members
            if key == "params"
            and isinstance(value, dict)
            and any(
                name == "name" and _is_calculator_name(tool)
                for name, tool in original_members(value)
            )
        ),
        None,
    )
    if parameters is None:
        return
    yield body
    yield parameters
    arguments = parameters.get("arguments")
    if isinstance(arguments, dict):
        yield arguments
        if isinstance(variables := arguments.get("variables"), dict):
            yield variables


def parse_mcp_json_body(raw: str | bytes, *, field: str) -> JSONValue:
    return parse_json_value(
        raw,
        field=field,
        max_depth=MAX_JSON_NESTING_DEPTH,
        strict_utf8=True,
        preserve_decimal_tokens=True,
        unique_key_objects=_calculator_unique_key_objects,
        integer_parser=_parse_mcp_json_integer,
        max_integer_token_digits=MAX_CALCULATOR_INTEGER_TOKEN_DIGITS,
        max_integer_tokens=MAX_CALCULATOR_INTEGER_TOKENS,
    )


def _parse_mcp_json_integer(token: str, path: tuple[Hashable, ...], body: JSONValue) -> int:
    return parse_calculator_argument_integer(
        token, path[2:], _calculator_arguments_at_path(body, path)
    )


def encode_mcp_json_integer(value: int, path: tuple[Hashable, ...], body: JSONValue) -> str:
    return encode_calculator_argument_integer(
        value, path[2:], _calculator_arguments_at_path(body, path)
    )


@dataclass(frozen=True, slots=True)
class MCPToolCallArguments:
    name: str
    arguments: JSONDict
    task_requested: bool
    task_ttl_ms: int | None
    legacy_task: bool


def parse_mcp_tool_call_arguments(
    parameters: JSONDict,
    *,
    build_error: Callable[[int, str], Exception],
) -> MCPToolCallArguments:
    if not isinstance(parameters, dict):
        raise build_error(
            -32602,
            f"Invalid params type for tools/call: {type(parameters).__name__}",
        )
    name_raw = parameters.get("name")
    if not isinstance(name_raw, str) or not name_raw.strip():
        raise build_error(
            -32602,
            "Invalid or missing tool call name.",
        )
    name = name_raw.strip()
    arguments_raw = parameters.get("arguments")
    arguments: JSONDict = {}
    if arguments_raw is not None:
        if not isinstance(arguments_raw, dict):
            raise build_error(
                -32602,
                f"Invalid arguments type for tool call '{name}': {type(arguments_raw).__name__}",
            )
        for raw_key, raw_value in arguments_raw.items():
            if not isinstance(raw_key, str):
                raise build_error(
                    -32602,
                    f"Invalid argument key type for tool call '{name}': {type(raw_key).__name__}",
                )
            if not is_json_value(raw_value):
                value_type = type(raw_value).__name__
                raise build_error(
                    -32602,
                    (
                        f"Invalid argument value for tool call '{name}' "
                        f"at key '{raw_key}': {value_type}"
                    ),
                )
            arguments[raw_key] = raw_value
    task_raw = parameters.get("task")
    task_ttl_ms: int | None = None
    legacy_task = isinstance(task_raw, bool)
    if task_raw is None:
        task_requested = False
    elif isinstance(task_raw, bool):
        task_requested = task_raw
    elif isinstance(task_raw, dict):
        task_requested = True
        if "ttl" in task_raw:
            ttl_value = task_raw["ttl"]
            if isinstance(ttl_value, JSONDecimalNumber):
                ttl_value = exact_json_decimal_integer(ttl_value)
            elif isinstance(ttl_value, float):
                ttl_value = coerce_exact_int_or_none(ttl_value)
            task_ttl_ms = parse_timeout_ms_value(
                ttl_value,
                build_error=lambda message: build_error(-32602, message),
                field_name="task.ttl",
                allow_none=False,
                allow_zero=True,
            )
    else:
        raise build_error(
            -32602,
            f"Invalid task metadata type for tool call '{name}': {type(task_raw).__name__}",
        )
    return MCPToolCallArguments(
        name=name,
        arguments=arguments,
        task_requested=task_requested,
        task_ttl_ms=task_ttl_ms,
        legacy_task=legacy_task,
    )
