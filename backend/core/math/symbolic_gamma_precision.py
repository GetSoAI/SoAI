"""SoAI - Bounded negative gamma-pole distance admission [backend/core/math/symbolic_gamma_precision.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from sympy import (
    Expr,
    FallingFactorial,
    Float,
    Integer,
    Rational,
    binomial,
    factorial,
    floor,
    gamma,
    polygamma,
    re,
)

from core.math.errors import MathExpressionError
from core.math.expression_limits import MAX_INTEGER_BITS
from core.math.symbolic_complex_expansion import (
    ComplexDecompositionLimit,
    complex_power_expansion_is_bounded,
)
from core.math.symbolic_values import UNEVALUATED_SYMBOLIC_TYPES, require_expressions

if TYPE_CHECKING:
    from collections.abc import Callable

__all__ = (
    "GAMMA_FAMILY_FUNCTIONS",
    "gamma_function_arguments",
    "gamma_function_pole_offsets",
    "gamma_pole_distance",
)

GAMMA_FAMILY_FUNCTIONS = (gamma, polygamma, factorial, binomial, FallingFactorial)
_GUARD_DIGITS = 50
_LIMIT_MESSAGE = "The distance to a gamma pole exceeds the numerical evaluation limit"


def gamma_function_arguments(value: Expr) -> tuple[Expr, ...]:
    arguments = require_expressions(value.args)
    if isinstance(value, gamma | polygamma):
        return (arguments[-1],)
    if isinstance(value, factorial):
        return (arguments[0] + 1,)
    if isinstance(value, binomial | FallingFactorial) and arguments[1].is_integer is not True:
        total, chosen = arguments
        return (
            (total + 1, total - chosen + 1, chosen + 1)
            if isinstance(value, binomial)
            else (total + 1, total - chosen + 1)
        )
    return ()


def gamma_function_pole_offsets(
    value: Expr, *, evaluate: Callable[[Expr, int], Expr]
) -> tuple[Expr, ...]:
    offsets: list[Expr] = []
    for argument in gamma_function_arguments(value):
        if (
            argument.free_symbols
            or argument.has(*UNEVALUATED_SYMBOLIC_TYPES)
            or argument.is_finite is not True
        ):
            continue
        if not complex_power_expansion_is_bounded(argument):
            raise ComplexDecompositionLimit()
        distance = gamma_pole_distance(argument, evaluate=evaluate)
        if distance is not None:
            offsets.append(distance[1] / abs(distance[0]))
    return tuple(offsets)


def gamma_pole_distance(
    value: Expr, *, evaluate: Callable[[Expr, int], Expr]
) -> tuple[int, Expr] | None:
    real = value if value.is_real is True else re(value)
    if isinstance(real, Rational):
        numerator, denominator = int(real.p), int(real.q)
        pole = (2 * numerator + denominator) // (2 * denominator)
    else:
        coefficient, _tail = real.as_coeff_Add()
        base = int(coefficient.p) // int(coefficient.q) if isinstance(coefficient, Rational) else 0
        _admit_integer_bits(abs(base).bit_length())
        tail = real - base
        approximate = evaluate(tail, _GUARD_DIGITS)
        digits = _integer_digits(approximate)
        if digits:
            approximate = evaluate(tail, digits + _GUARD_DIGITS)
            _integer_digits(approximate)
        nearest = floor(approximate + Rational(1, 2))
        if not isinstance(nearest, Integer):
            raise MathExpressionError(_LIMIT_MESSAGE)
        pole = base + int(nearest)
    _admit_integer_bits(abs(pole).bit_length())
    return (pole, value - pole) if pole < 0 else None


def _integer_digits(value: Expr) -> int:
    if isinstance(value, Rational):
        bits = max(0, abs(int(value.p)).bit_length() - int(value.q).bit_length() + 1)
    elif isinstance(value, Float):
        arguments, _options = value.__getnewargs_ex__()
        _sign, _mantissa, exponent, significant = arguments[0]
        bits = max(0, exponent + significant)
    else:
        raise MathExpressionError(_LIMIT_MESSAGE)
    _admit_integer_bits(bits)
    return math.ceil(bits * math.log10(2))


def _admit_integer_bits(bits: int) -> None:
    if bits > MAX_INTEGER_BITS:
        raise MathExpressionError(_LIMIT_MESSAGE)
