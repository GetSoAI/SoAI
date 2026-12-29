"""SoAI - Nonfinite indexed bounds and their identity domains [backend/core/math/symbolic_indexed_bounds.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    Add,
    And,
    Eq,
    Expr,
    Integer,
    Order,
    Piecewise,
    Product,
    Rational,
    Sum,
    apart,
    nan,
    oo,
    polygamma,
    true,
)

from core.math.errors import MathExpressionError
from core.math.symbolic_integer_budget import substitute_with_integer_budget
from core.math.symbolic_polynomial_coefficients import (
    affine_coefficients,
    sparse_polynomial_coefficients,
)
from core.math.symbolic_values import UNEVALUATED_SYMBOLIC_TYPES

if TYPE_CHECKING:
    from sympy import Symbol
    from sympy.logic.boolalg import Boolean

__all__ = (
    "indexed_reversed",
    "rational_tail_sum",
    "polynomial_tail",
    "indexed_identity_condition",
    "nonfinite_indexed_value",
)


def indexed_identity_condition(value: Sum | Product) -> Boolean | None:
    if len(value.limits) != 1:
        return None
    coordinate = value.limits[0][0]
    identity = Integer(0) if isinstance(value, Sum) else Integer(1)
    difference = value.function - identity
    if difference == 0:
        return true
    if difference.has(*UNEVALUATED_SYMBOLIC_TYPES):
        return None
    try:
        coefficients = sparse_polynomial_coefficients(difference, coordinate)
    except (MathExpressionError, ValueError):
        return None
    return And(*(Eq(coefficient, Integer(0)) for coefficient in coefficients.values()))


def nonfinite_indexed_value(value: Expr) -> Expr | None:
    if not isinstance(value, Sum | Product) or len(value.limits) != 1:
        return None
    coordinate, first, last = value.limits[0]
    if first not in (oo, -oo) and last not in (oo, -oo):
        return None
    term = value.function
    if first == last:
        identity = Integer(0) if isinstance(value, Sum) else Integer(1)
        identical = indexed_identity_condition(value)
        if identical is None:
            return nan if _has_nonidentity_witness(value, identity) else value
        return Piecewise((identity, identical), (nan, true))
    if (
        not isinstance(value, Sum)
        or coordinate in term.free_symbols
        or term.has(Order, *UNEVALUATED_SYMBOLIC_TYPES)
        or term.is_finite is not True
        or term.is_zero is not False
    ):
        return None
    return term * (last - first + 1)


def _has_nonidentity_witness(value: Sum | Product, identity: Integer) -> bool:
    coordinate = value.limits[0][0]
    difference = value.function - identity
    if difference.free_symbols - {coordinate} or difference.has(*UNEVALUATED_SYMBOLIC_TYPES):
        return False
    for index in (1, 2):
        try:
            selected = substitute_with_integer_budget(
                difference, {coordinate: Integer(index)}, simultaneous=True
            )
        except (MathExpressionError, ValueError, TypeError, ArithmeticError):
            return False
        if isinstance(selected, Expr) and selected.is_finite is True and selected.is_zero is False:
            return True
    return False


def indexed_reversed(first: Expr, last: Expr) -> bool | None:
    return (last - first).is_extended_negative


def rational_tail_sum(term: Expr, coordinate: Symbol, first: Expr) -> Expr | None:
    if not isinstance(first, Integer) or term.free_symbols != {coordinate}:
        return None
    if not term.is_rational_function(coordinate):
        return None
    numerator, denominator = term.as_numer_denom()
    try:
        top = sparse_polynomial_coefficients(numerator, coordinate)
        bottom = sparse_polynomial_coefficients(denominator, coordinate)
    except (ValueError, MathExpressionError):
        return None
    if not top or not bottom or not max(top) + 2 <= max(bottom) <= 8:
        return None
    if not all(isinstance(value, Rational) for value in (*top.values(), *bottom.values())):
        return None
    residues: list[tuple[Expr, Rational]] = []
    for part in Add.make_args(apart(term, coordinate)):
        weight, divisor = part.as_numer_denom()
        linear = affine_coefficients(divisor, coordinate)
        if not isinstance(weight, Rational) or linear is None:
            return None
        offset, slope = linear
        if not isinstance(slope, Rational) or slope == 0 or not isinstance(offset, Rational):
            return None
        start = first + offset / slope
        if not isinstance(start, Rational) or start <= 0 or start > 64 or start.q > 16:
            return None
        residues.append((weight / slope, start))
    if Add(*(weight for weight, _start in residues)) != 0:
        return None
    return -Add(*(weight * polygamma(0, start) for weight, start in residues))


def polynomial_tail(term: Expr, coordinate: Symbol) -> Expr | None:
    if term.free_symbols != {coordinate}:
        return None
    try:
        coefficients = sparse_polynomial_coefficients(term, coordinate)
    except ValueError:
        return None
    if not coefficients or not all(value.is_real is True for value in coefficients.values()):
        return None
    leading = coefficients[max(coefficients)]
    if leading.is_positive is True:
        return oo
    if leading.is_negative is True:
        return -oo
    return None
