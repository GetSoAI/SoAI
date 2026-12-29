"""SoAI - Exact polynomial ranges for real and rounded wave coordinates [backend/core/math/symbolic_polynomial_ranges.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import AccumBounds, Add, Dummy, Integer, Max, Min, Mul, ceiling, diff, floor

from core.math.symbolic_integer_budget import replace_symbolic_nodes
from core.math.symbolic_polynomial_coefficients import (
    affine_coefficients,
    sparse_polynomial_coefficients,
)
from core.math.symbolic_polynomial_roots import polynomial_roots
from core.math.symbolic_values import require_expression

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from sympy import Basic, Expr, Symbol

__all__ = (
    "closed_polynomial_bounds",
    "rounded_coordinate",
    "rounded_wave_bounds",
    "unit_square_bounds",
)


def _polynomial_extrema_candidates(
    expression: Expr, symbol: Symbol, start: Expr, end: Expr
) -> list[Expr] | None:
    try:
        coefficients = sparse_polynomial_coefficients(expression, symbol)
    except ValueError:
        return None
    if any(value.is_real is not True or value.free_symbols for value in coefficients.values()):
        return None
    endpoints = [start, end]
    degree = max(coefficients, default=0)
    if degree > 1:
        stationary: list[Expr] | None
        if set(coefficients) <= {0, degree}:
            stationary = [Integer(0)]
        elif degree <= 4:
            stationary = polynomial_roots(diff(expression, symbol), symbol)
            if stationary is None:
                return None
        else:
            return None
        for point in stationary:
            left, right = (point - start).is_nonnegative, (end - point).is_nonnegative
            if left is None or right is None:
                return None
            if left and right:
                endpoints.append(point)
    return endpoints


def _bounds_at_points(
    expression: Expr, points: Iterable[dict[Basic, Basic]]
) -> tuple[Expr, Expr] | None:
    values = [
        require_expression(replace_symbolic_nodes(expression, point), position=1)
        for point in points
    ]
    if any(value.is_finite is not True or value.is_real is not True for value in values):
        return None
    return Min(*values), Max(*values)


def closed_polynomial_bounds(
    expression: Expr, symbol: Symbol, start: Expr, end: Expr
) -> tuple[Expr, Expr] | None:
    candidates = _polynomial_extrema_candidates(expression, symbol, start, end)
    if candidates is None:
        return None
    return _bounds_at_points(expression, ({symbol: point} for point in candidates))


def unit_square_bounds(expression: Expr, first: Symbol, second: Symbol) -> Expr | None:
    start, end = Integer(-1), Integer(1)
    if isinstance(expression, Add | Mul):
        first_part, second_part = expression.as_independent(
            second, as_Add=isinstance(expression, Add)
        )
        if first not in second_part.free_symbols:
            first_candidates = _polynomial_extrema_candidates(first_part, first, start, end)
            second_candidates = _polynomial_extrema_candidates(second_part, second, start, end)
            if first_candidates is not None and second_candidates is not None:
                return _square_bounds_at_candidates(
                    expression, first, second, first_candidates, second_candidates
                )
    coefficients = affine_coefficients(expression, first)
    if coefficients is not None and all(
        affine_coefficients(part, second) is not None for part in coefficients
    ):
        return _square_bounds_at_candidates(expression, first, second, (start, end), (start, end))
    return None


def _square_bounds_at_candidates(
    expression: Expr,
    first: Symbol,
    second: Symbol,
    first_candidates: Iterable[Expr],
    second_candidates: Sequence[Expr],
) -> Expr | None:
    bounds = _bounds_at_points(
        expression,
        (
            {first: first_height, second: second_height}
            for first_height in first_candidates
            for second_height in second_candidates
        ),
    )
    return AccumBounds(*bounds) if bounds is not None else None


def rounded_coordinate(expression: Expr, symbol: Symbol) -> tuple[Expr, Symbol, Expr] | None:
    rounded = [term for term in expression.atoms(floor, ceiling) if symbol in term.free_symbols]
    if len(rounded) != 1:
        return None
    level = Dummy("rounded_height", integer=True)
    polynomial = require_expression(
        replace_symbolic_nodes(expression, {rounded[0]: level}), position=1
    )
    if polynomial.free_symbols - {level} or not polynomial.is_polynomial(level):
        return None
    return rounded[0], level, polynomial


def rounded_wave_bounds(expression: Expr, height: Symbol) -> Expr | None:
    coordinate = rounded_coordinate(expression, height)
    if coordinate is None:
        return None
    rounded, level, polynomial = coordinate
    operand = require_expression(rounded.args[0], position=1)
    bounds = closed_polynomial_bounds(operand, height, Integer(-1), Integer(1))
    if bounds is None:
        return None
    rounding = floor if isinstance(rounded, floor) else ceiling
    low, high = (rounding(bound) for bound in bounds)
    if not isinstance(low, Integer) or not isinstance(high, Integer) or high - low > 8:
        return None
    values = [
        require_expression(replace_symbolic_nodes(polynomial, {level: Integer(index)}), position=1)
        for index in range(int(low), int(high) + 1)
    ]
    if any(item.is_real is not True or item.is_finite is not True for item in values):
        return None
    return AccumBounds(Min(*values), Max(*values))
