"""SoAI - Math expression variables [backend/core/math/expression_variables.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
from collections.abc import Collection
from typing import TYPE_CHECKING

from core.math.errors import MathExpressionError
from core.math.exact_integers import exact_decimal_ratio
from core.math.expression_limits import MAX_ERROR_DETAIL_CHARS, MAX_INTEGER_BITS, MAX_VARIABLES
from core.math.expression_parsing import validate_assignment_name
from core.math.expression_text import normalize_math_identifier
from core.security.public_text_redaction import bound_public_text
from core.serialization.json_numbers import JSONDecimalNumber
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "snapshot_math_variables",
    "coerce_variables_map",
)


def coerce_variables_map(
    variables: JSONValue | None,
    *,
    reserved_names: Collection[str] = (),
    preserve_decimal_tokens: bool = False,
) -> dict[str, int | float]:
    variables = _variable_mapping(variables)
    resolved: dict[str, int | float] = {}
    for key, raw_value in variables.items():
        name = normalize_math_identifier(str(key or "").strip())
        display_name = bound_public_text(name, max_length=MAX_ERROR_DETAIL_CHARS // 2)
        if not name:
            raise MathExpressionError("variables contains an empty name")
        if not name.isidentifier():
            raise MathExpressionError(f"Invalid variable name: {display_name}")
        validate_assignment_name(name, reserved_names=reserved_names)
        if name in resolved:
            raise MathExpressionError(
                f"variables contains the name '{display_name}' more than once"
            )
        resolved[name] = _coerce_variable_value(
            display_name, raw_value, preserve_decimal_tokens=preserve_decimal_tokens
        )
    return resolved


def _coerce_variable_value(
    display_name: str, raw_value: JSONValue, *, preserve_decimal_tokens: bool
) -> int | float:
    if isinstance(raw_value, bool):
        raise MathExpressionError(f"Variable '{display_name}' must be a number")
    if is_strict_int(raw_value):
        if raw_value.bit_length() > MAX_INTEGER_BITS:
            raise MathExpressionError(
                f"Variable '{display_name}' is too large: exact integers are limited to {MAX_INTEGER_BITS} bits"
            )
        return int(raw_value)
    if not isinstance(raw_value, float):
        raise MathExpressionError(f"Variable '{display_name}' must be a number")
    try:
        number = float(raw_value)
    except OverflowError as exception:
        raise MathExpressionError(f"Variable '{display_name}' is too large") from exception
    if not math.isfinite(number):
        raise MathExpressionError(f"Variable '{display_name}' must be finite")
    if preserve_decimal_tokens and isinstance(raw_value, JSONDecimalNumber):
        if len(raw_value.decimal_text) > MAX_INTEGER_BITS:
            raise MathExpressionError(f"Variable '{display_name}' has too many decimal digits")
        exact_decimal_ratio(raw_value.decimal_text)
        return raw_value
    return number


def _variable_mapping(variables: JSONValue | None) -> JSONDict:
    if variables is None:
        return {}
    if not isinstance(variables, dict):
        raise MathExpressionError("variables must be an object mapping names to numbers")
    if len(variables) > MAX_VARIABLES:
        raise MathExpressionError(f"variables may contain at most {MAX_VARIABLES} entries")
    return variables


def snapshot_math_variables(variables: JSONValue | None) -> JSONDict:
    return _variable_mapping(variables).copy()
