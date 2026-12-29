"""SoAI - Exact calculator numbers in Anthropic JSON transport [backend/features/api/routes/anthropic/json_transport.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, override

from fastapi import Request
from fastapi.routing import APIRoute
from starlette.responses import Response

from core.mcp.tool_call_arguments import (
    MAX_CALCULATOR_INTEGER_TOKEN_DIGITS,
    MAX_CALCULATOR_INTEGER_TOKENS,
    encode_calculator_argument_integer,
    parse_calculator_argument_integer,
)
from core.serialization.json import serialize_json_compact_stable
from core.serialization.json_decimal_serialization import serialize_json_preserving_decimal_tokens
from core.serialization.json_numbers import JSONDecimalNumber
from core.serialization.json_parsing import (
    MAX_JSON_NESTING_DEPTH,
    parse_native_json_preserving_decimal_tokens,
    parse_strict_json,
)
from core.serialization.strict_json import StrictJSONIntegerTokenScope

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine, Hashable, Iterator

    from core.types.json import JSONDict, JSONValue
    from features.api.schemas.anthropic_messages import AnthropicCountTokensRequest

__all__ = (
    "AnthropicJSONRoute",
    "restore_calculator_variable_tokens",
    "serialize_anthropic_message",
)

_MAX_HISTORY_INTEGER_TOKENS = 16 * MAX_CALCULATOR_INTEGER_TOKENS
_HISTORY_BLOCK_PATH_DEPTH = 4


def _calculator_block(
    message: JSONValue, path: tuple[Hashable, ...]
) -> tuple[tuple[Hashable, ...], JSONDict] | None:
    if not isinstance(message, dict) or message.get("role") != "assistant":
        return None
    if len(path) < 3 or path[0] != "content" or path[2] != "input":
        return None
    index = path[1]
    content = message.get("content")
    if not isinstance(index, int) or not isinstance(content, list) or not 0 <= index < len(content):
        return None
    block = content[index]
    if not isinstance(block, dict) or block.get("type") not in {
        "tool_use",
        "server_tool_use",
        "mcp_tool_use",
    }:
        return None
    name = block.get("name")
    if not isinstance(name, str) or name.strip() != "calculator":
        return None
    return path[3:], block


def _parse_anthropic_integer(token: str, path: tuple[Hashable, ...], body: JSONValue) -> int:
    if not isinstance(body, dict) or len(path) < 2 or path[0] != "messages":
        return int(token)
    index = path[1]
    messages = body.get("messages")
    if (
        not isinstance(index, int)
        or not isinstance(messages, list)
        or not 0 <= index < len(messages)
    ):
        return int(token)
    resolved = _calculator_block(messages[index], path[2:])
    if resolved is None:
        return int(token)
    argument_path, block = resolved
    return parse_calculator_argument_integer(token, argument_path, block.get("input"))


def _encode_anthropic_integer(value: int, path: tuple[Hashable, ...], body: JSONValue) -> str:
    resolved = _calculator_block(body, path)
    if resolved is None:
        return serialize_json_compact_stable(value)
    argument_path, block = resolved
    return encode_calculator_argument_integer(value, argument_path, block.get("input"))


def _parse_bounded_anthropic_body(
    raw: bytes, *, preserve_decimal_tokens: bool = False
) -> JSONValue:
    return parse_strict_json(
        raw,
        field="Anthropic request body",
        max_depth=MAX_JSON_NESTING_DEPTH,
        strict_utf8=True,
        preserve_decimal_tokens=preserve_decimal_tokens,
        integer_parser=_parse_anthropic_integer,
        max_integer_token_digits=MAX_CALCULATOR_INTEGER_TOKEN_DIGITS,
        max_integer_tokens=_MAX_HISTORY_INTEGER_TOKENS,
        integer_token_scope=StrictJSONIntegerTokenScope(
            path_depth=_HISTORY_BLOCK_PATH_DEPTH, max_tokens=MAX_CALCULATOR_INTEGER_TOKENS
        ),
    )


def _calculator_blocks(message: JSONValue) -> Iterator[tuple[int, JSONDict]]:
    if not isinstance(message, dict):
        return
    content = message.get("content")
    if not isinstance(content, list):
        return
    for index in range(len(content)):
        resolved = _calculator_block(message, ("content", index, "input"))
        if resolved is not None:
            yield index, resolved[1]


def _calculator_variables(block: JSONDict) -> JSONDict:
    arguments = block.get("input")
    if not isinstance(arguments, dict):
        return {}
    variables = arguments.get("variables")
    return variables if isinstance(variables, dict) else {}


def _restore_calculator_block(block: JSONDict, original: JSONDict) -> JSONDict:
    if block.keys() != original.keys() or any(
        value != original[key] for key, value in block.items() if key != "input"
    ):
        return block
    arguments = block.get("input")
    raw_arguments = original.get("input")
    if not isinstance(arguments, dict) or not isinstance(raw_arguments, dict):
        return block
    if arguments.keys() != raw_arguments.keys() or any(
        value != raw_arguments[key] for key, value in arguments.items() if key != "variables"
    ):
        return block
    variables = _calculator_variables(block)
    raw_variables = _calculator_variables(original)
    if variables.keys() != raw_variables.keys():
        return block
    restored = dict(variables)
    changed = False
    for key, value in variables.items():
        raw_value = raw_variables[key]
        if (
            isinstance(value, float)
            and isinstance(raw_value, JSONDecimalNumber)
            and value.hex() == raw_value.hex()
        ):
            restored[key] = raw_value
            changed = True
    return {**block, "input": {**arguments, "variables": restored}} if changed else block


def _restore_calculator_message(message: JSONDict, original: JSONValue) -> JSONDict:
    content = message.get("content")
    if not isinstance(content, list) or not isinstance(original, dict):
        return message
    raw_content = original.get("content")
    if not isinstance(raw_content, list) or len(content) != len(raw_content):
        return message
    restored = list(content)
    changed = False
    for index, block in _calculator_blocks(message):
        resolved = _calculator_block(original, ("content", index, "input"))
        if resolved is None:
            continue
        restored_block = _restore_calculator_block(block, resolved[1])
        if restored_block is not block:
            restored[index] = restored_block
            changed = True
    return {**message, "content": restored} if changed else message


async def restore_calculator_variable_tokens[PayloadT: AnthropicCountTokensRequest](
    request: Request, payload: PayloadT
) -> PayloadT:
    if not any(
        isinstance(value, float)
        for message in payload.messages
        for _, block in _calculator_blocks(message)
        for value in _calculator_variables(block).values()
    ):
        return payload
    raw = await request.body()
    try:
        original = parse_native_json_preserving_decimal_tokens(raw)
    except ValueError:
        original = _parse_bounded_anthropic_body(raw, preserve_decimal_tokens=True)
    if not isinstance(original, dict):
        return payload
    messages = original.get("messages")
    if not isinstance(messages, list) or len(messages) != len(payload.messages):
        return payload
    restored = [
        _restore_calculator_message(message, messages[index])
        for index, message in enumerate(payload.messages)
    ]
    if all(
        message is original for message, original in zip(restored, payload.messages, strict=True)
    ):
        return payload
    return payload.model_copy(update={"messages": restored})


def serialize_anthropic_message(message: JSONValue) -> str:
    return serialize_json_preserving_decimal_tokens(
        message, integer_encoder=_encode_anthropic_integer
    )


class _AnthropicJSONRequest(Request):
    _decoded_json: JSONDict | None = None

    @override
    async def json(self) -> JSONValue:
        if self._decoded_json is not None:
            return self._decoded_json
        try:
            value: JSONValue = await super().json()
            return value
        except ValueError as exception:
            try:
                parsed = _parse_bounded_anthropic_body(await self.body())
            except ValueError as parsing_exception:
                raise exception from parsing_exception
            if not isinstance(parsed, dict):
                raise
            self._decoded_json = parsed
            return self._decoded_json


class AnthropicJSONRoute(APIRoute):
    @override
    def get_route_handler(self) -> Callable[[Request], Coroutine[None, None, Response]]:
        route_handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            return await route_handler(_AnthropicJSONRequest(request.scope, request.receive))

        return handle
