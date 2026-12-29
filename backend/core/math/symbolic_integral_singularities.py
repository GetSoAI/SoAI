"""SoAI - Bounded singularity discovery and parameter-power convergence admission [backend/core/math/symbolic_integral_singularities.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    Expr,
    FiniteSet,
    Gt,
    Interval,
    Lt,
    Max,
    Min,
    Pow,
    S,
    default_sort_key,
    false,
    fraction,
    log,
    together,
)
from sympy.logic.boolalg import And

from core.math.symbolic_factors import zero_factors
from core.math.symbolic_polynomial_roots import polynomial_roots
from core.math.symbolic_regions import near_condition
from core.math.symbolic_spans import span_contains
from core.math.symbolic_undefined import term_reachability
from core.math.symbolic_values import SYMBOLIC_FAILURES, scoped_arguments
from core.math.symbolic_vanishing import zero_set

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sympy import Basic, Symbol

__all__ = (
    "UNCHECKED_INTEGRAL_MESSAGE",
    "has_unresolved_power_singularities",
    "integral_singular_points",
)

_MAX_SINGULAR_POINTS = 16
UNCHECKED_INTEGRAL_MESSAGE = "the integral could not be checked across its singularities; split the interval at those points or substitute values for the parameters first"


def integral_singular_points(integrand: Expr, symbol: Symbol, low: Expr, high: Expr) -> list[Expr]:
    singular: list[Basic] = [power.base for power in integrand.atoms(Pow) if power.exp.is_negative]
    singular.extend(argument for item in integrand.atoms(log) for argument in item.args)
    return _zeros_on_path(singular, symbol, low, high)


def has_unresolved_power_singularities(
    integrand: Expr, symbol: Symbol, low: Expr, high: Expr
) -> bool:
    pending: list[tuple[Basic, frozenset[Symbol]]] = [(integrand, frozenset({symbol}))]
    while pending:
        current, visible = pending.pop()
        if symbol not in visible or symbol not in current.free_symbols:
            continue
        pending.extend(scoped_arguments(current, visible))
        if (
            not isinstance(current, Pow)
            or not current.exp.free_symbols - {symbol}
            or symbol not in current.base.free_symbols
        ):
            continue
        reached = term_reachability(integrand, current, include_conditions=False)
        if reached == false:
            continue
        try:
            numerator, denominator = fraction(together(current.base))
            singular: list[Basic] = []
            if current.exp.is_nonnegative is not True:
                singular.append(numerator)
            if (-current.exp).is_nonnegative is not True:
                singular.append(denominator)
            points = _zeros_on_path(singular, symbol, low, high)
            if not points:
                continue
            if not all(bound.is_extended_real is True for bound in (low, high)):
                return True
            approached = And(reached, Gt(symbol, Min(low, high)), Lt(symbol, Max(low, high)))
            if any(
                near_condition(approached, symbol, point, side) != false
                for point in points
                for side in ("-", "+")
            ):
                return True
        except SYMBOLIC_FAILURES:
            return True
    return False


def _zeros_on_path(singular: Sequence[Basic], symbol: Symbol, low: Expr, high: Expr) -> list[Expr]:
    domain = (
        Interval(Min(low, high), Max(low, high))
        if low.is_extended_real and high.is_extended_real
        else S.Complexes
    )
    points: set[Expr] = set()
    for part in singular:
        if not isinstance(part, Expr):
            continue
        for factor in zero_factors(part):
            if symbol not in factor.free_symbols:
                continue
            roots: list[Expr] | None
            if factor.is_polynomial(symbol):
                roots = polynomial_roots(factor, symbol, real_only=False)
            else:
                found = zero_set(factor, symbol, domain=domain)
                if found == S.EmptySet:
                    roots = []
                elif isinstance(found, FiniteSet):
                    roots = list(found.args)
                else:
                    roots = None
            if roots is None:
                raise ValueError(UNCHECKED_INTEGRAL_MESSAGE)
            points.update(point for point in roots if span_contains(point, low, high) != false)
            if len(points) > _MAX_SINGULAR_POINTS:
                raise ValueError(UNCHECKED_INTEGRAL_MESSAGE)
    return sorted(points, key=default_sort_key)
