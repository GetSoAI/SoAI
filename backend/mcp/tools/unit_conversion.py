"""SoAI - Exact MCP measurement and information unit conversion [backend/mcp/tools/unit_conversion.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction
from typing import TYPE_CHECKING

from core.errors.exceptions import ValidationError
from core.math.errors import MathExpressionError
from core.math.exact_integers import exact_decimal_ratio
from core.serialization.json_numbers import JSONDecimalNumber
from core.validation.integers import is_strict_int
from core.validation.strict_numbers import require_finite_float_strict
from mcp.tools.argument_fields import reject_unexpected_parameters, require_string
from mcp.tools.error import build_invalid_params_error, get_arg
from mcp.tools.unit_conversion_catalog import (
    find_unit,
    get_unit_definitions,
    normalize_unit_name,
    suggest_unit_symbols,
)
from mcp.tools.unit_conversion_units import (
    DATA_CATEGORY,
    MAX_UNIT_LENGTH,
    TEMPERATURE_CATEGORY,
    UNIT_CATEGORIES,
    UnitDefinition,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue
    from mcp.tools.internal_protocols import MCPUtilityToolsProtocol

__all__ = ("tool_unit_convert",)

_ALLOWED_KEYS: frozenset[str] = frozenset({"value", "from_unit", "to_unit", "category"})
_VALUE_MESSAGE = "Parameter 'value' must be a finite number"
_PRECISION_MESSAGE = "Parameter 'value' exceeds the supported decimal precision or exponent range"
_GUIDANCE_UNIT_LIMIT = 6
_CATALOG_GUIDANCE = "See from_unit in the tool schema for the full unit catalog."
_MAX_DECIMAL_TOKEN_LENGTH = 1024
_MAX_EXACT_VALUE_BITS = 4096


async def tool_unit_convert(
    _utility_tools: MCPUtilityToolsProtocol,
    arguments: JSONDict,
) -> JSONDict:
    reject_unexpected_parameters(arguments, _ALLOWED_KEYS)
    value = get_arg(arguments, "value")
    category = _resolve_category(arguments)
    from_unit = _resolve_unit(get_arg(arguments, "from_unit"), key="from_unit", category=category)
    to_unit = _resolve_unit(
        get_arg(arguments, "to_unit"),
        key="to_unit",
        category=category,
        guidance_category=from_unit.category,
    )
    if from_unit.category != to_unit.category:
        raise build_invalid_params_error(
            f"Cannot convert {from_unit.category} unit '{from_unit.symbol}' "
            + f"to {to_unit.category} unit '{to_unit.symbol}'"
        )

    number, exact_value = _parse_exact_value(value)
    exact_result = _convert(exact_value, from_unit, to_unit)
    result = _numeric_result(exact_result)
    value_text = _format_exact_number(exact_value)
    result_text = _format_exact_number(exact_result)
    return {
        "result": result,
        "result_text": result_text,
        "from_value": number,
        "from_value_text": value_text,
        "from_unit": from_unit.symbol,
        "to_unit": to_unit.symbol,
        "category": from_unit.category,
        "expression": f"{value_text} {from_unit.symbol} = {result_text} {to_unit.symbol}",
    }


def _resolve_category(arguments: JSONDict) -> str | None:
    if "category" not in arguments:
        return None
    category = require_string(arguments["category"], key="category")
    if category not in UNIT_CATEGORIES:
        raise build_invalid_params_error(f"Valid category values: {', '.join(UNIT_CATEGORIES)}")
    return category


def _resolve_unit(
    value: JSONValue, *, key: str, category: str | None, guidance_category: str | None = None
) -> UnitDefinition:
    text = require_string(value, key=key)
    if len(text) > MAX_UNIT_LENGTH:
        raise build_invalid_params_error(f"'{key}' must be at most {MAX_UNIT_LENGTH} characters")
    name = normalize_unit_name(text)
    if not name:
        raise build_invalid_params_error(f"Parameter '{key}' must be a non-empty unit.")
    unit = find_unit(name)
    if unit is not None:
        if category is not None and unit.category != category:
            raise build_invalid_params_error(
                f"'{unit.symbol}' is a {unit.category} unit, not a {category} unit. "
                + _category_guidance(category)
            )
        return unit
    expected_category = category or guidance_category
    if name == "KB" and expected_category in (None, DATA_CATEGORY):
        raise build_invalid_params_error(
            f"Ambiguous unit 'KB' for {key}. Use KiB for 1024 bytes or kB for 1000 bytes."
        )
    suggestions = suggest_unit_symbols(name, expected_category)
    if suggestions:
        choices = " or ".join(suggestions[:_GUIDANCE_UNIT_LIMIT])
        guidance = f"Use {choices}. Unit symbols are case-sensitive."
        if len(suggestions) > _GUIDANCE_UNIT_LIMIT:
            guidance += f" {_CATALOG_GUIDANCE}"
    elif expected_category is not None:
        guidance = _category_guidance(expected_category)
    else:
        guidance = _CATALOG_GUIDANCE
    raise build_invalid_params_error(f"Unknown unit {name!r} for {key}. {guidance}")


def _category_guidance(category: str) -> str:
    units = [unit.symbol for unit in get_unit_definitions() if unit.category == category]
    examples = ", ".join(units[:_GUIDANCE_UNIT_LIMIT])
    return f"Valid {category} units include {examples}. {_CATALOG_GUIDANCE}"


def _parse_exact_value(value: JSONValue) -> tuple[int | float, Fraction]:
    try:
        number = require_finite_float_strict(value, error_message=_VALUE_MESSAGE)
    except ValidationError as exception:
        raise build_invalid_params_error(_VALUE_MESSAGE) from exception
    if is_strict_int(value):
        return value, Fraction(value)

    token = value.decimal_text if isinstance(value, JSONDecimalNumber) else repr(number)
    if len(token) > _MAX_DECIMAL_TOKEN_LENGTH:
        raise build_invalid_params_error(_PRECISION_MESSAGE)
    try:
        numerator, denominator = exact_decimal_ratio(token)
    except MathExpressionError as exception:
        raise build_invalid_params_error(_PRECISION_MESSAGE) from exception
    if max(numerator.bit_length(), denominator.bit_length()) > _MAX_EXACT_VALUE_BITS:
        raise build_invalid_params_error(_PRECISION_MESSAGE)
    exact_value = Fraction(numerator, denominator)
    return (exact_value.numerator if exact_value.denominator == 1 else number), exact_value


def _convert(value: Fraction, from_unit: UnitDefinition, to_unit: UnitDefinition) -> Fraction:
    base_value = (value + from_unit.offset) * from_unit.factor
    if from_unit.category == TEMPERATURE_CATEGORY and base_value < 0:
        minimum = _format_exact_number(-from_unit.offset)
        raise build_invalid_params_error(
            f"Temperature is below absolute zero ({minimum} {from_unit.symbol})."
        )
    return base_value / to_unit.factor - to_unit.offset


def _numeric_result(exact_result: Fraction) -> float:
    try:
        result = float(exact_result)
    except OverflowError as exception:
        raise build_invalid_params_error(
            "Converted value exceeds the representable number range"
        ) from exception
    if result == 0 and exact_result != 0:
        raise build_invalid_params_error("Converted value is too small to represent")
    return result


def _format_exact_number(value: Fraction) -> str:
    denominator = value.denominator
    twos = (denominator & -denominator).bit_length() - 1
    denominator >>= twos
    fives = 0
    while denominator % 5 == 0:
        denominator //= 5
        fives += 1
    if denominator != 1:
        return str(value)
    return str(Decimal(format(value, f".{max(twos, fives)}f")))
