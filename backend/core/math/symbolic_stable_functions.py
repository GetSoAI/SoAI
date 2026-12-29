"""SoAI - Stable exact forms near numeric function endpoints [backend/core/math/symbolic_stable_functions.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math

from sympy import (
    Add,
    Expr,
    Float,
    I,
    Integer,
    Mul,
    Pow,
    Rational,
    acosh,
    arg,
    asin,
    asinh,
    atan,
    atanh,
    cos,
    im,
    log,
    pi,
    re,
    sin,
)

from core.math.expression_limits import MAX_INTEGER_BITS, MAX_RESULT_DIGITS
from core.math.symbolic_complex_expansion import (
    has_exact_unit_norm,
    rectangular_numeric_components,
)
from core.math.symbolic_gamma_precision import GAMMA_FAMILY_FUNCTIONS
from core.math.symbolic_native_admission import ensure_symbolic_value_within_budget
from core.math.symbolic_numeric_neighborhoods import small_numeric_offset
from core.math.symbolic_precision import (
    ACCURACY_SENSITIVE_FUNCTIONS,
    bounded_rectangular_rationals,
)
from core.math.symbolic_stable_gamma import stable_gamma_function
from core.math.symbolic_values import UNEVALUATED_SYMBOLIC_TYPES

__all__ = ("stable_numeric_function",)


def stable_numeric_function(value: Expr) -> Expr | None:
    if isinstance(value, GAMMA_FAMILY_FUNCTIONS):
        return stable_gamma_function(value)
    if not isinstance(value, ACCURACY_SENSITIVE_FUNCTIONS) or len(value.args) != 1:
        return None
    argument = value.args[0]
    if (
        not isinstance(argument, Expr)
        or argument.free_symbols
        or argument.has(*UNEVALUATED_SYMBOLIC_TYPES)
        or argument.is_finite is not True
    ):
        return None
    if isinstance(value, log):
        logarithm = _stable_logarithm(argument)
        if logarithm is None:
            return None
        result = logarithm
    elif isinstance(value, atanh):
        if not (small_numeric_offset(argument - 1) or small_numeric_offset(argument + 1)):
            return None
        result = (log(1 + argument, evaluate=False) - log(1 - argument, evaluate=False)) / 2
    elif isinstance(value, acosh) and small_numeric_offset(argument - 1):
        offset = argument - 1
        result = (
            2 * I * asin(_half_root(-offset), evaluate=False)
            if offset.is_negative is True
            else 2 * asinh(_half_root(offset), evaluate=False)
        )
    else:
        terms = _inverse_cosine_terms(I * argument if isinstance(value, asinh) else argument)
        if terms is None:
            return None
        center, tail = terms
        if isinstance(value, acosh):
            side = _imaginary_side(argument)
            if side is None:
                return None
            result = side * I * center + side * I * tail
        elif isinstance(value, asinh):
            result = I * center + I * tail - I * pi / 2
        else:
            result = pi / 2 - center - tail if isinstance(value, asin) else center + tail
    ensure_symbolic_value_within_budget(result)
    return result


def _stable_logarithm(argument: Expr) -> Expr | None:
    if argument.has(sin, cos) and has_exact_unit_norm(argument):
        phase = arg(argument)
        return I * (arg(argument, evaluate=False) if phase.has(re, im) else phase)
    offset = argument - 1
    if not small_numeric_offset(offset):
        return None
    if argument.is_real is True:
        return _logarithm_offset(offset)
    result = _complex_logarithm(argument)
    return log(argument, evaluate=False) if result is None and argument.has(Float) else result


def _inverse_cosine_terms(argument: Expr) -> tuple[Expr, Expr] | None:
    if small_numeric_offset(1 - argument):
        return Integer(0), 2 * _half_angle_sine(1 - argument)
    if small_numeric_offset(1 + argument):
        return pi, -2 * _half_angle_sine(1 + argument)
    return None


def _half_root(value: Expr) -> Expr:
    return Pow(Mul(Rational(1, 2), value, evaluate=False), Rational(1, 2), evaluate=False)


def _half_angle_sine(value: Expr) -> Expr:
    if value.is_negative is True:
        return I * asinh(_half_root(-value), evaluate=False)
    return asin(_half_root(value), evaluate=False)


def _imaginary_side(value: Expr) -> int | None:
    if value.is_real is True:
        return 1
    components = rectangular_numeric_components(value)
    if components is None:
        return None
    imaginary = components[1]
    if imaginary.is_nonnegative is True:
        return 1
    return -1 if imaginary.is_negative is True else None


def _logarithm_offset(value: Expr) -> Expr:
    if value.is_zero is True:
        return Integer(0)
    denominator = Add(Integer(2), value, evaluate=False)
    ratio = Mul(value, Pow(denominator, Integer(-1), evaluate=False), evaluate=False)
    return 2 * atanh(ratio, evaluate=False)


def _complex_logarithm(value: Expr) -> Expr | None:
    components = bounded_rectangular_rationals(value)
    if components is None:
        return None
    real, imaginary = components
    if real <= 0:
        return None
    first, second = int(real.q), int(imaginary.q)
    scale = second // math.gcd(first, second)
    squared_bits = 2 * (first.bit_length() + scale.bit_length()) + 3
    if (
        squared_bits > MAX_INTEGER_BITS
        or math.ceil(squared_bits * math.log10(2)) > MAX_RESULT_DIGITS
    ):
        return None
    magnitude_offset = real**2 + imaginary**2 - 1
    return _logarithm_offset(magnitude_offset) / 2 + I * atan(imaginary / real, evaluate=False)
