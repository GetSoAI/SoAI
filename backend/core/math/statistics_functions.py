"""SoAI - Summation and statistics math functions [backend/core/math/statistics_functions.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
import statistics
from collections.abc import Callable
from fractions import Fraction
from sys import float_info

from core.math.errors import MathExpressionError
from core.math.exact_integers import normalize_dyadic
from core.math.numeric_operators import ensure_finite_number
from core.math.real_functions import floating_sign
from core.validation.integers import is_strict_int

__all__ = ("build_statistics_functions",)


def build_statistics_functions() -> dict[str, Callable[..., int | float]]:
    return {
        "sum": _sum,
        "prod": _product,
        "mean": _mean,
        "median": _median,
        "stdev": _sample_standard_deviation,
        "pstdev": _population_standard_deviation,
        "variance": _sample_variance,
        "pvariance": _population_variance,
    }


def _sum(*values: int | float) -> int | float:
    integers = [value for value in values if is_strict_int(value)]
    if len(integers) == len(values):
        return ensure_finite_number(sum(integers))
    return float(sum(Fraction(value) for value in values))


def _product(*values: int | float) -> int | float:
    if all(is_strict_int(value) for value in values):
        if 0 in values:
            return 0
        integer_result: int | float = 1
        for value in values:
            integer_result = ensure_finite_number(integer_result * value)
        return integer_result
    negative = sum(floating_sign(value) < 0 for value in values) % 2
    sign = -1.0 if negative else 1.0
    if 0 in values:
        return math.copysign(0.0, sign)

    exponent = 0
    odds: list[int] = []
    for value in values:
        numerator, denominator = abs(value).as_integer_ratio()
        odd, shift = normalize_dyadic(numerator, 1 - denominator.bit_length())
        exponent += shift
        if odd != 1:
            odds.append(odd)
    lower = exponent + sum(odd.bit_length() - 1 for odd in odds)
    if lower >= float_info.max_exp:
        raise MathExpressionError("Result is not a finite number")
    if lower + len(odds) <= float_info.min_exp - float_info.mant_dig - 1:
        return math.copysign(0.0, sign)
    magnitude = math.prod(odds)
    try:
        result = float(magnitude << exponent) if exponent >= 0 else magnitude / (1 << -exponent)
        return math.copysign(result, sign)
    except OverflowError as exception:
        raise MathExpressionError("Result is not a finite number") from exception


def _mean(*values: int | float) -> int | float:
    return statistics.mean(values)


def _median(*values: int | float) -> int | float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    lower, upper = ordered[middle - 1], ordered[middle]
    if lower == upper == 0:
        return (lower + upper) / 2
    average = (Fraction(lower) + Fraction(upper)) / 2
    try:
        return float(average)
    except OverflowError:
        if average.denominator == 1 and all(is_strict_int(value) for value in values):
            return ensure_finite_number(average.numerator)
        raise


def _sample_standard_deviation(*values: int | float) -> float:
    return statistics.stdev(values)


def _population_standard_deviation(*values: int | float) -> float:
    return statistics.pstdev(values)


def _sample_variance(*values: int | float) -> int | float:
    return statistics.variance(values)


def _population_variance(*values: int | float) -> int | float:
    return statistics.pvariance(values)
