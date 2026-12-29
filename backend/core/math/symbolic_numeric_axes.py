"""SoAI - Exact axis certificates for numeric complex powers [backend/core/math/symbolic_numeric_axes.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from sympy import Expr, Float, I, Integer, Mul, Pow, Rational

from core.math.exact_integers import normalize_dyadic
from core.math.symbolic_complex_expansion import rectangular_numeric_components

__all__ = ("numeric_complex_axis", "numeric_power_axis_components")


def numeric_complex_axis(value: Expr) -> int | None:
    direction = 0
    for factor in value.args if isinstance(value, Mul) else (value,):
        if isinstance(factor, Rational | Float):
            continue
        if factor == I:
            direction += 1
            continue
        if not isinstance(factor, Pow) or not isinstance(factor.exp, Integer):
            return None
        parts = rectangular_numeric_components(factor.base)
        if parts is None:
            return None
        real, imaginary = parts
        exponent = int(factor.exp)
        if imaginary == 0:
            continue
        if real == 0:
            direction += exponent
        elif _same_magnitude(real, imaginary) and exponent % 2 == 0:
            direction += exponent // 2
        else:
            return None
    return direction % 2


def numeric_power_axis_components(value: Pow) -> tuple[Expr, Expr] | None:
    if not isinstance(value.exp, Integer):
        return None
    parts = rectangular_numeric_components(value.base)
    if parts is None:
        return None
    real, imaginary = parts
    if not isinstance(real, Rational | Float) or not isinstance(imaginary, Rational | Float):
        return None
    exponent = int(value.exp)
    if imaginary.is_zero is True:
        component: Expr = Pow(real, value.exp, evaluate=False)
        direction = 0
    elif real.is_zero is True:
        component = Pow(imaginary, value.exp, evaluate=False)
        direction = exponent % 4
    elif _same_magnitude(real, imaginary) and exponent % 2 == 0:
        component = Mul(
            Pow(abs(real), value.exp, evaluate=False),
            Pow(Integer(2), Integer(exponent // 2), evaluate=False),
            evaluate=False,
        )
        same_sign = real.is_negative == imaginary.is_negative
        direction = (exponent // 2 * (1 if same_sign else -1)) % 4
    else:
        return None
    if direction in (2, 3):
        component = Mul(Integer(-1), component, evaluate=False)
    return (Integer(0), component) if direction % 2 else (component, Integer(0))


def _same_magnitude(left: Expr, right: Expr) -> bool:
    if abs(left) == abs(right):
        return True
    first, second = _binary_magnitude(left), _binary_magnitude(right)
    return first is not None and first == second


def _binary_magnitude(value: Expr) -> tuple[int, int] | None:
    if isinstance(value, Float):
        arguments, _options = value.__getnewargs_ex__()
        _sign, hexadecimal, exponent, _bits = arguments[0]
        mantissa = int(hexadecimal, 16)
    elif isinstance(value, Rational):
        mantissa, denominator = abs(int(value.p)), int(value.q)
        if denominator & (denominator - 1):
            return None
        exponent = 1 - denominator.bit_length()
    else:
        return None
    return normalize_dyadic(mantissa, exponent)
