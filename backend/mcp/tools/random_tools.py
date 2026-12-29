"""SoAI - MCP random generator tool implementation [backend/mcp/tools/random_tools.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import secrets
import string
import sys
import uuid
from decimal import Decimal, DecimalException
from functools import partial
from heapq import nlargest
from typing import TYPE_CHECKING

from core.concurrency.bounded_blocking import run_bounded_blocking_call
from core.concurrency.cancellation import CancellationToken, check_cancellation_deadline
from core.concurrency.context import create_system_cancellation_id
from core.concurrency.deadlines import deadline_after
from core.config.byte_sizes import MIB_BYTES
from core.errors.exceptions import SoAITimeoutError, ValidationError
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import apply_public_error_payload
from core.serialization.json import (
    serialize_json_compact_stable_strict,
    serialize_json_string_strict,
)
from core.serialization.json_numbers import JSONDecimalNumber, exact_json_decimal_integer
from core.state.access import AccessAction
from core.timing.constants import CONTROL_TIMEOUT_SEC
from core.validation.decimal_tokens import parse_exact_decimal_token
from core.validation.integers import coerce_exact_int_or_none
from core.validation.strict_numbers import require_finite_float_strict
from mcp.tools.access_control import require_tool_action
from mcp.tools.argument_fields import require_string
from mcp.tools.error import build_invalid_params_error, get_arg

if TYPE_CHECKING:
    from collections.abc import Callable

    from core.concurrency.deadlines import MonotonicDeadline
    from core.types.json import JSONDict, JSONValue
    from mcp.tools.internal_protocols import MCPUtilityToolsProtocol

__all__ = (
    "CHOICE_BUDGET_MIB",
    "DEFAULT_CHARSET",
    "DEFAULT_COUNT",
    "DEFAULT_FLOAT_MAXIMUM",
    "DEFAULT_INTEGER_MAXIMUM",
    "DEFAULT_LENGTH",
    "DEFAULT_MINIMUM",
    "MAX_COUNT",
    "MAX_LENGTH",
    "RANDOM_CHARSETS",
    "RANDOM_TYPES",
    "tool_random_generate",
)

RANDOM_TYPES = ("integer", "float", "uuid", "string", "choice")
DEFAULT_COUNT = 1
MAX_COUNT = 100
DEFAULT_LENGTH = 16
MAX_LENGTH = 1024
DEFAULT_CHARSET = "alphanumeric"
DEFAULT_MINIMUM = 0
DEFAULT_INTEGER_MAXIMUM = 100
DEFAULT_FLOAT_MAXIMUM = 1
CHOICE_BUDGET_MIB = 1
CHOICE_BUDGET_BYTES = CHOICE_BUDGET_MIB * MIB_BYTES
RANDOM_CHARSETS = (
    ("alphanumeric", (string.ascii_letters, string.digits)),
    ("alpha", (string.ascii_letters,)),
    ("numeric", (string.digits,)),
    ("hex", (string.digits, "abcdef")),
    ("password", (string.ascii_letters, string.digits, "!@#$%^&*()-_=+[]{}|;:,.<>?")),
)
_INTEGER_MAX_DIGITS = sys.int_info.default_max_str_digits
_FLOAT_DRAW_BITS = 53
_CHOICE_INPUT_ERROR = "choices exceeds the encoded size limit. Use fewer or shorter entries."
_CHOICE_OUTPUT_ERROR = (
    "The possible choice result exceeds the encoded size limit. Reduce count or shorten entries."
)


async def tool_random_generate(
    utility_tools: MCPUtilityToolsProtocol, arguments: JSONDict
) -> JSONDict:
    await require_tool_action(
        utility_tools, action=AccessAction.MCP_USE, tool_name="random_generate"
    )
    cancellation = CancellationToken(create_system_cancellation_id("mcp.random_generate"))
    deadline = deadline_after(CONTROL_TIMEOUT_SEC)
    try:
        return await run_bounded_blocking_call(
            utility_tools.random_generation_pool,
            _generate,
            arguments,
            cancellation,
            deadline,
            total_timeout_sec=CONTROL_TIMEOUT_SEC,
        )
    except asyncio.CancelledError:
        cancellation.cancel("Random generation cancelled.")
        raise
    except TimeoutError as exception:
        cancellation.cancel("Random generation deadline expired.")
        message = "Random generation timed out. Reduce the request size or retry when the tool is available."
        failure = SoAITimeoutError(message)
        apply_public_error_payload(
            failure,
            ErrorPublicPayload(code=failure.code, message=message, http_status=failure.http_status),
        )
        raise failure from exception


def _generate(
    arguments: JSONDict, cancellation: CancellationToken, deadline: MonotonicDeadline
) -> JSONDict:
    checkpoint = partial(
        check_cancellation_deadline,
        cancellation.thread_event,
        deadline,
        operation="mcp.random_generate",
    )
    checkpoint()
    generation_type = require_string(get_arg(arguments, "type"), key="type")
    if generation_type not in RANDOM_TYPES:
        raise build_invalid_params_error(f"type must be one of {', '.join(RANDOM_TYPES)}")
    count = _require_integer(arguments.get("count", DEFAULT_COUNT), field="count")
    if generation_type == "choice":
        values = _generate_choices(arguments, count, checkpoint)
    else:
        if "replacement" in arguments:
            raise build_invalid_params_error("replacement is only valid when type is choice")
        draw: Callable[[], JSONValue]
        if generation_type == "integer":
            draw = _integer_draw(arguments)
        elif generation_type == "float":
            draw = _float_draw(arguments)
        elif generation_type == "string":
            draw = _string_draw(arguments)
        else:
            draw = _draw_uuid
        values = _draw_values(draw, _clamp_count(count), checkpoint)
    checkpoint()
    return {"values": values, "type": generation_type, "count": len(values)}


def _draw_values(
    draw: Callable[[], JSONValue], count: int, checkpoint: Callable[[], None]
) -> list[JSONValue]:
    values: list[JSONValue] = []
    for _ in range(count):
        checkpoint()
        values.append(draw())
    return values


def _clamp_count(count: int) -> int:
    return min(MAX_COUNT, max(1, count))


def _require_integer(value: JSONValue, *, field: str) -> int:
    if isinstance(value, JSONDecimalNumber):
        integer = exact_json_decimal_integer(value)
    elif isinstance(value, int | float):
        integer = coerce_exact_int_or_none(value)
    else:
        integer = None
    if integer is None:
        raise build_invalid_params_error(f"{field} must be an integer (a whole JSON number)")
    return integer


def _integer_draw(arguments: JSONDict) -> Callable[[], int]:
    lower = _require_integer(arguments.get("min", DEFAULT_MINIMUM), field="min")
    upper = _require_integer(arguments.get("max", DEFAULT_INTEGER_MAXIMUM), field="max")
    if lower > upper:
        raise build_invalid_params_error("min must be less than or equal to max")
    if max(abs(lower), abs(upper)) >= 10**_INTEGER_MAX_DIGITS:
        raise build_invalid_params_error("min and max must be within the integer JSON size limit")
    try:
        serialize_json_compact_stable_strict([lower, upper])
    except ValueError as exception:
        raise build_invalid_params_error(
            "min and max must be within the integer JSON size limit"
        ) from exception
    if lower == upper:
        return lambda: lower
    width = upper - lower + 1
    return lambda: lower + secrets.randbelow(width)


def _exact_float_bound(value: int | float) -> int | Decimal:
    if isinstance(value, JSONDecimalNumber):
        return parse_exact_decimal_token(value.decimal_text)
    return Decimal.from_float(value) if isinstance(value, float) else value


def _float_draw(arguments: JSONDict) -> Callable[[], float]:
    lower_raw = arguments.get("min", DEFAULT_MINIMUM)
    upper_raw = arguments.get("max", DEFAULT_FLOAT_MAXIMUM)
    if not isinstance(lower_raw, int | float) or not isinstance(upper_raw, int | float):
        raise build_invalid_params_error("min and max must be finite JSON numbers")
    try:
        lower = require_finite_float_strict(
            lower_raw, error_message="min must be a finite JSON number"
        )
        upper = require_finite_float_strict(
            upper_raw, error_message="max must be a finite JSON number"
        )
        reversed_bounds = _exact_float_bound(lower_raw) > _exact_float_bound(upper_raw)
    except ValidationError as exception:
        raise build_invalid_params_error(exception.message) from exception
    except DecimalException as exception:
        raise build_invalid_params_error(
            "min and max must be comparable finite JSON numbers"
        ) from exception
    if reversed_bounds:
        raise build_invalid_params_error("min must be less than or equal to max")
    if lower == upper:
        return lambda: lower
    lower_numerator, lower_denominator = lower.as_integer_ratio()
    upper_numerator, upper_denominator = upper.as_integer_ratio()
    denominator = max(lower_denominator, upper_denominator)
    scaled_lower = lower_numerator * (denominator // lower_denominator)
    scaled_upper = upper_numerator * (denominator // upper_denominator)
    base = scaled_lower << _FLOAT_DRAW_BITS
    span = scaled_upper - scaled_lower
    divisor = denominator << _FLOAT_DRAW_BITS

    def draw() -> float:
        step = secrets.randbits(_FLOAT_DRAW_BITS)
        return (base + span * step) / divisor if step else lower

    return draw


def _string_draw(arguments: JSONDict) -> Callable[[], str]:
    length = _require_integer(arguments.get("length", DEFAULT_LENGTH), field="length")
    length = min(MAX_LENGTH, max(1, length))
    charset_name = require_string(arguments.get("charset", DEFAULT_CHARSET), key="charset")
    alphabet_parts = dict(RANDOM_CHARSETS).get(charset_name)
    if alphabet_parts is None:
        valid_charsets = ", ".join(name for name, _ in RANDOM_CHARSETS)
        raise build_invalid_params_error(f"charset must be one of {valid_charsets}")
    charset = "".join(alphabet_parts)
    return lambda: "".join(secrets.choice(charset) for _ in range(length))


def _draw_uuid() -> str:
    return str(uuid.uuid4())


def _generate_choices(
    arguments: JSONDict, count: int, checkpoint: Callable[[], None]
) -> list[JSONValue]:
    replacement = arguments.get("replacement", True)
    if not isinstance(replacement, bool):
        raise build_invalid_params_error("replacement must be a boolean")
    choices = arguments.get("choices")
    if not isinstance(choices, list) or not choices:
        raise build_invalid_params_error("choices must be a non-empty array of strings")
    if replacement:
        count = _clamp_count(count)
    elif not 1 <= count <= min(MAX_COUNT, len(choices)):
        raise build_invalid_params_error(
            f"count without replacement must be between 1 and {MAX_COUNT} and cannot exceed the number of choices"
        )
    population, encoded_sizes = _validate_choice_population(choices, checkpoint)
    selected_size = (
        count * max(encoded_sizes) if replacement else sum(nlargest(count, encoded_sizes))
    )
    if selected_size + count + 1 > CHOICE_BUDGET_BYTES:
        raise build_invalid_params_error(_CHOICE_OUTPUT_ERROR)
    if replacement:
        return _draw_values(lambda: secrets.choice(population), count, checkpoint)
    checkpoint()
    return list(secrets.SystemRandom().sample(population, count))


def _validate_choice_population(
    choices: list[JSONValue], checkpoint: Callable[[], None]
) -> tuple[list[str], list[int]]:
    encoded_size = len(choices) + 1
    if encoded_size + 2 * len(choices) > CHOICE_BUDGET_BYTES:
        raise build_invalid_params_error(_CHOICE_INPUT_ERROR)
    population: list[str] = []
    encoded_sizes: list[int] = []
    for index, choice in enumerate(choices):
        if index % 256 == 0:
            checkpoint()
        if not isinstance(choice, str):
            raise build_invalid_params_error("choices must contain only strings")
        if encoded_size + len(choice) + 2 > CHOICE_BUDGET_BYTES:
            raise build_invalid_params_error(_CHOICE_INPUT_ERROR)
        try:
            choice.encode("utf-8")
        except UnicodeEncodeError as exception:
            raise build_invalid_params_error(
                "choices must contain valid Unicode strings"
            ) from exception
        size = len(serialize_json_string_strict(choice))
        encoded_size += size
        if encoded_size > CHOICE_BUDGET_BYTES:
            raise build_invalid_params_error(_CHOICE_INPUT_ERROR)
        population.append(choice)
        encoded_sizes.append(size)
    return population, encoded_sizes
