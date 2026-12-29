"""SoAI - Exact integer size policy for math evaluation [backend/core/math/exact_integers.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING

from core.math.errors import MathExpressionError
from core.math.expression_limits import MAX_INTEGER_BITS
from core.validation.decimal_tokens import parse_exact_decimal_token
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    from collections.abc import Iterable

__all__ = (
    "integer_budget_error",
    "normalize_dyadic",
    "coerce_integral_argument",
    "coerce_non_negative_integral_argument",
    "ensure_binomial_within_budget",
    "ensure_factorial_within_budget",
    "ensure_integer_within_budget",
    "ensure_permutation_within_budget",
    "exact_decimal_ratio",
    "exact_integer_power",
    "exact_least_common_multiple",
)

_RESULT_SUBJECT = "Result is too large"
_POWER_SUBJECT = "Invalid power operation"
_DECIMAL_SUBJECT = "Number has too many digits"
_ESTIMATE_SLACK_BITS = 64
_MAX_ESTIMATED_ARGUMENT_BITS = 32


def integer_budget_error(subject: str) -> MathExpressionError:
    return MathExpressionError(f"{subject}: exact integers are limited to {MAX_INTEGER_BITS} bits")


def ensure_integer_within_budget(value: int, *, subject: str = _RESULT_SUBJECT) -> int:
    if value.bit_length() > MAX_INTEGER_BITS:
        raise integer_budget_error(subject)
    return value


def exact_decimal_ratio(token: str) -> tuple[int, int]:
    try:
        number = parse_exact_decimal_token(token)
    except InvalidOperation as exception:
        raise integer_budget_error(_DECIMAL_SUBJECT) from exception
    digits_and_exponent = number.as_tuple()
    exponent = digits_and_exponent.exponent
    if not isinstance(exponent, int):
        raise MathExpressionError("Numbers must be finite")
    if number.is_zero():
        return 0, 1
    digits = digits_and_exponent.digits
    significant_digits = len(digits)
    while digits[significant_digits - 1] == 0:
        significant_digits -= 1
    exponent += len(digits) - significant_digits
    if -exponent >= MAX_INTEGER_BITS or 3 * (significant_digits + exponent - 1) >= MAX_INTEGER_BITS:
        raise integer_budget_error(_DECIMAL_SUBJECT)
    normalized = Decimal((digits_and_exponent.sign, digits[:significant_digits], exponent))
    numerator, denominator = normalized.as_integer_ratio()
    return (
        ensure_integer_within_budget(numerator, subject=_DECIMAL_SUBJECT),
        ensure_integer_within_budget(denominator, subject=_DECIMAL_SUBJECT),
    )


def normalize_dyadic(mantissa: int, exponent: int) -> tuple[int, int]:
    shift = (mantissa & -mantissa).bit_length() - 1 if mantissa else 0
    return mantissa >> shift, exponent + shift


def exact_integer_power(base: int, exponent: int) -> int:
    magnitude_bits = abs(base).bit_length()
    if magnitude_bits > 1 and exponent * (magnitude_bits - 1) >= MAX_INTEGER_BITS:
        raise integer_budget_error(_POWER_SUBJECT)
    return ensure_integer_within_budget(base**exponent, subject=_POWER_SUBJECT)


def exact_least_common_multiple(values: Iterable[int]) -> int:
    integers = tuple(values)
    if 0 in integers:
        return 0
    result = 1
    for value in integers:
        result = ensure_integer_within_budget(math.lcm(result, value))
    return result


def ensure_factorial_within_budget(count: int) -> None:
    if count.bit_length() > _MAX_ESTIMATED_ARGUMENT_BITS:
        raise integer_budget_error(_RESULT_SUBJECT)
    if _estimated_factorial_bits(count) > MAX_INTEGER_BITS + _ESTIMATE_SLACK_BITS:
        raise integer_budget_error(_RESULT_SUBJECT)


def ensure_binomial_within_budget(total: int, chosen: int) -> None:
    smaller = min(chosen, total - chosen)
    if smaller <= 0:
        return
    bits_per_choice = total.bit_length() - 1 - smaller.bit_length()
    if max(smaller, smaller * bits_per_choice) > MAX_INTEGER_BITS:
        raise integer_budget_error(_RESULT_SUBJECT)


def ensure_permutation_within_budget(total: int, chosen: int) -> None:
    if chosen <= 0 or chosen > total:
        return
    ensure_factorial_within_budget(chosen)
    if chosen * ((total - chosen + 1).bit_length() - 1) > MAX_INTEGER_BITS:
        raise integer_budget_error(_RESULT_SUBJECT)


def coerce_non_negative_integral_argument(value: int | float, *, description: str) -> int:
    integer = coerce_integral_argument(value, description=description)
    if integer < 0:
        raise ValueError(f"{description} must be a non-negative integer")
    return integer


def coerce_integral_argument(value: int | float, *, description: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{description} must be an integer")
    if is_strict_int(value):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    raise ValueError(f"{description} must be an integer")


def _estimated_factorial_bits(count: int) -> float:
    return math.lgamma(count + 1) / math.log(2)
