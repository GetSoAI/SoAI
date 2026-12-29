"""SoAI - Scoped calculator numbers in persisted and public task metadata [backend/core/tasks/metadata_json.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
from collections.abc import Mapping
from functools import partial
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.mcp.tool_call_arguments import (
    MAX_CALCULATOR_INTEGER_TOKEN_DIGITS,
    MAX_CALCULATOR_INTEGER_TOKENS,
    calculator_call_arguments,
    encode_calculator_argument_integer,
    is_calculator_variable_path,
    parse_calculator_argument_integer,
)
from core.serialization.json import serialize_json_compact_stable
from core.serialization.json_decimal_serialization import serialize_json_preserving_decimal_tokens
from core.serialization.json_numbers import JSONDecimalNumber
from core.serialization.json_parsing import parse_json_value
from core.serialization.json_type_guards import is_json_sequence_candidate
from core.tasks.type_catalog import TASK_TYPE_MCP_TOOL_CALL
from core.types.json import JSONDict, JSONValue
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    from collections.abc import Hashable, Iterator

    type PayloadPath = tuple[Hashable, ...]

__all__ = (
    "parse_task_metadata",
    "parse_task_metadata_dict",
    "restore_calculator_task_decimal_tokens",
    "serialize_task_metadata",
    "serialize_task_payload",
)


def _calculator_arguments(metadata: JSONValue) -> JSONDict | None:
    if not isinstance(metadata, Mapping) or metadata.get("method") != "tools/call:calculator":
        return None
    return calculator_call_arguments(metadata.get("params"))


def _metadata_arguments_at_path(metadata: JSONValue, path: tuple[Hashable, ...]) -> JSONValue:
    return _calculator_arguments(metadata) if path[:2] == ("params", "arguments") else None


def _parse_metadata_integer(token: str, path: tuple[Hashable, ...], metadata: JSONValue) -> int:
    return parse_calculator_argument_integer(
        token, path[2:], _metadata_arguments_at_path(metadata, path)
    )


def _encode_metadata_integer(value: int, path: tuple[Hashable, ...], metadata: JSONValue) -> str:
    return encode_calculator_argument_integer(
        value, path[2:], _metadata_arguments_at_path(metadata, path)
    )


def _calculator_number_paths(arguments: JSONDict, prefix: PayloadPath) -> Iterator[PayloadPath]:
    variables = arguments.get("variables")
    if isinstance(variables, dict):
        for name, value in variables.items():
            path = ("variables", name)
            if (
                isinstance(value, JSONDecimalNumber) or is_strict_int(value)
            ) and is_calculator_variable_path(path, arguments):
                yield (*prefix, *path)


def serialize_task_metadata(metadata: JSONValue, *, task_type: str) -> str:
    if task_type != TASK_TYPE_MCP_TOOL_CALL or not isinstance(metadata, Mapping):
        return serialize_json_compact_stable(metadata)
    payload = dict(metadata)
    arguments = _calculator_arguments(payload)
    if arguments is None:
        return serialize_json_compact_stable(payload)
    return serialize_json_preserving_decimal_tokens(
        payload,
        integer_encoder=_encode_metadata_integer,
        token_paths=_calculator_number_paths(arguments, ("params", "arguments")),
    )


def restore_calculator_task_decimal_tokens(
    target: JSONValue, source: JSONValue, *, task_type: str | None
) -> None:
    if task_type != TASK_TYPE_MCP_TOOL_CALL:
        return
    target_arguments = _calculator_arguments(target)
    source_arguments = _calculator_arguments(source)
    if target_arguments is None or source_arguments is None:
        return
    target_variables = target_arguments.get("variables")
    source_variables = source_arguments.get("variables")
    if not isinstance(target_variables, dict) or not isinstance(source_variables, dict):
        return
    for name, value in source_variables.items():
        if isinstance(value, JSONDecimalNumber) and is_calculator_variable_path(
            ("variables", name), source_arguments
        ):
            target_variables[name] = value


def parse_task_metadata(
    raw: str, *, task_type: str | None, reject_duplicate_keys: bool = False
) -> JSONValue:
    integer_parser = _parse_metadata_integer if task_type == TASK_TYPE_MCP_TOOL_CALL else None
    parsed = parse_json_value(
        raw,
        field="task metadata",
        reject_duplicate_keys=reject_duplicate_keys,
        integer_parser=integer_parser,
        max_integer_token_digits=MAX_CALCULATOR_INTEGER_TOKEN_DIGITS,
        max_integer_tokens=MAX_CALCULATOR_INTEGER_TOKENS,
    )
    if task_type == TASK_TYPE_MCP_TOOL_CALL and _calculator_arguments(parsed) is not None:
        precise = parse_json_value(
            raw,
            field="task metadata",
            reject_duplicate_keys=reject_duplicate_keys,
            preserve_decimal_tokens=True,
            integer_parser=integer_parser,
            max_integer_token_digits=MAX_CALCULATOR_INTEGER_TOKEN_DIGITS,
            max_integer_tokens=MAX_CALCULATOR_INTEGER_TOKENS,
        )
        restore_calculator_task_decimal_tokens(parsed, precise, task_type=task_type)
    return parsed


def parse_task_metadata_dict(
    raw: str, *, task_type: str | None, reject_duplicate_keys: bool = False
) -> JSONDict:
    parsed = parse_task_metadata(
        raw, task_type=task_type, reject_duplicate_keys=reject_duplicate_keys
    )
    if not isinstance(parsed, dict):
        raise ValidationError("Task metadata must be a JSON object.")
    return parsed


def _task_entries(payload: JSONValue) -> Iterator[tuple[PayloadPath, JSONValue]]:
    if not isinstance(payload, Mapping):
        return
    yield (), payload
    lists: list[tuple[PayloadPath, JSONValue]] = [(("tasks",), payload.get("tasks"))]
    if payload.get("type") == "snapshot_response":
        data = payload.get("data")
        resource = payload.get("resource")
        if resource == "tasks.by_id":
            yield ("data",), data
        elif resource == "tasks.active" and isinstance(data, Mapping):
            lists.append((("data", "tasks"), data.get("tasks")))
    for path, tasks in lists:
        if is_json_sequence_candidate(tasks):
            for index, task in enumerate(tasks):
                yield (*path, index), task


def _encode_task_integer(
    value: int,
    path: PayloadPath,
    _payload: JSONValue,
    *,
    scopes: Mapping[PayloadPath, JSONDict],
) -> str:
    encoded = encode_calculator_argument_integer(value, path[-2:], scopes[path[:-2]])
    if not math.isfinite(float(encoded)):
        return serialize_json_compact_stable(encoded)
    return encoded


def serialize_task_payload(payload: JSONValue) -> str:
    scopes = {
        (*path, "metadata", "params", "arguments"): arguments
        for path, task in _task_entries(payload)
        if isinstance(task, Mapping)
        and task.get("task_type") == TASK_TYPE_MCP_TOOL_CALL
        and (arguments := _calculator_arguments(task.get("metadata"))) is not None
    }
    return serialize_json_preserving_decimal_tokens(
        payload,
        integer_encoder=partial(_encode_task_integer, scopes=scopes),
        token_paths=(
            path
            for prefix, arguments in scopes.items()
            for path in _calculator_number_paths(arguments, prefix)
        ),
        sort_keys=False,
    )
