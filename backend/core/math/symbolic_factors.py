"""SoAI - Zero-preserving factors of symbolic expressions [backend/core/math/symbolic_factors.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from sympy import (
    Abs,
    Add,
    Dummy,
    Expr,
    Float,
    Integer,
    Mul,
    Pow,
    Rational,
    Symbol,
    exp,
    factor_terms,
    fraction,
    sign,
)

from core.math.symbolic_values import require_expression, require_expressions

__all__ = ("certified_nonvanishing", "remove_common_float_scale", "zero_factors")


def zero_factors(value: Expr) -> list[Expr]:
    if isinstance(value, Mul):
        return [
            part
            for factor in value.args
            if isinstance(factor, Expr)
            for part in zero_factors(factor)
        ]
    if isinstance(value, Pow) and value.exp.is_positive is True:
        return zero_factors(value.base)
    if isinstance(value, Abs | sign) and isinstance(value.args[0], Expr):
        return zero_factors(value.args[0])
    return [value]


def certified_nonvanishing(value: Expr, symbol: Symbol | frozenset[Symbol]) -> bool:
    symbols = frozenset({symbol}) if isinstance(symbol, Symbol) else symbol
    if isinstance(value, Mul):
        return all(
            isinstance(factor, Expr) and certified_nonvanishing(factor, symbols)
            for factor in value.args
        )
    if isinstance(value, Pow) and isinstance(value.base, Rational) and value.base > 0:
        return _finite_polynomial(value.exp, symbols)
    if isinstance(value, exp) and isinstance(value.args[0], Expr):
        return _finite_polynomial(value.args[0], symbols)
    return (
        not value.args
        and not value.free_symbols
        and value.is_finite is True
        and value.is_zero is False
    )


def remove_common_float_scale(value: Expr) -> Expr:
    numerator, denominator = fraction(value)
    numbers = {number for number in numerator.atoms(Float) if number.is_zero is False}
    markers = {abs(number): Dummy("nonzero_scale") for number in numbers}
    masked = require_expression(
        numerator.xreplace(
            {
                number: -markers[abs(number)] if number.is_negative else markers[number]
                for number in numbers
            }
        ),
        position=1,
    )
    factored = factor_terms(masked)
    if not isinstance(factored, Mul):
        return value
    scales = set(markers.values()).intersection(factored.args)
    if not scales:
        return value
    reduced = Mul(
        *(factor for factor in require_expressions(factored.args) if factor not in scales)
    )
    restored = require_expression(
        reduced.xreplace({marker: number for number, marker in markers.items()}), position=1
    )
    return restored if denominator == 1 else Mul(restored, 1 / denominator, evaluate=False)


def _finite_polynomial(value: Expr, symbols: frozenset[Symbol]) -> bool:
    if value in symbols:
        return True
    if not value.args:
        return not value.free_symbols and value.is_finite is True
    if isinstance(value, Add | Mul):
        return all(
            isinstance(part, Expr) and _finite_polynomial(part, symbols) for part in value.args
        )
    return (
        isinstance(value, Pow)
        and isinstance(value.exp, Integer)
        and value.exp >= 0
        and _finite_polynomial(value.base, symbols)
    )
