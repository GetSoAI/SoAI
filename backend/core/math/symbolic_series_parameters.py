"""SoAI - Parameter domains and exceptional branches of local series [backend/core/math/symbolic_series_parameters.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sympy import (
    Basic,
    Eq,
    Expr,
    FallingFactorial,
    Integer,
    Not,
    Order,
    Piecewise,
    PoleError,
    Pow,
    RisingFactorial,
    Symbol,
    Tuple,
    binomial,
    cancel,
    cos,
    cosh,
    default_sort_key,
    diff,
    factorial,
    false,
    gamma,
    log,
    loggamma,
    nan,
    oo,
    polygamma,
    tan,
    tanh,
    true,
    zoo,
)
from sympy.logic.boolalg import And, Boolean, Or

from core.math.symbolic_bindings import substitute_symbols, transform_deferred
from core.math.symbolic_factors import zero_factors
from core.math.symbolic_integer_budget import prepare_symbolic_transformation
from core.math.symbolic_parameter_loci import critical_parameter_loci
from core.math.symbolic_polynomial_coefficients import sparse_polynomial_coefficients
from core.math.symbolic_regions import near_condition
from core.math.symbolic_rounding import local_approach
from core.math.symbolic_undefined import term_reachability
from core.math.symbolic_values import require_expression
from core.math.symbolic_vanishing import exponential_coefficients

if TYPE_CHECKING:
    from collections.abc import Callable

    from core.math.symbolic_values import Substitution

    type SeriesExpansion = Callable[[Expr, Symbol, Expr, int], Expr]

__all__ = ("expand_parameter_series",)

_MAX_PARAMETER_SERIES = 16
_MAX_PARAMETER_LOCI = 4
_UNCERTIFIED_MESSAGE = "the series could not be certified for every parameter case; substitute parameter values before expanding"
_MEROMORPHIC_COEFFICIENTS = (
    gamma,
    polygamma,
    loggamma,
    factorial,
    binomial,
    FallingFactorial,
    RisingFactorial,
)


@dataclass(slots=True)
class _SeriesBudget:
    remaining: int = _MAX_PARAMETER_SERIES


def expand_parameter_series(
    expression: Expr,
    symbol: Symbol,
    point: Expr,
    order: int,
    *,
    expand: SeriesExpansion,
) -> Expr:
    return _expand_cases(expression, symbol, point, order, expand, _SeriesBudget())


def _expand_cases(
    expression: Expr,
    symbol: Symbol,
    point: Expr,
    order: int,
    expand: SeriesExpansion,
    budget: _SeriesBudget,
) -> Expr:
    budget.remaining -= 1
    generic = expand(expression, symbol, point, order)
    if not generic.has(Order) or not (expression.free_symbols | point.free_symbols) - {symbol}:
        return generic
    _require_regular_coefficients(expression, generic, symbol, point)
    branches: list[tuple[Expr, Boolean]] = []
    unresolved: list[Boolean] = []
    for condition in _critical_parameters(expression, symbol, point):
        reached = Eq(condition, Integer(0))
        if reached == false:
            continue
        covered: list[Boolean] = []
        points, complete = _parameter_points(expression, point, condition)
        for values, guard in points:
            if budget.remaining <= 0:
                complete = False
                break
            specialized = require_expression(
                substitute_symbols(expression, values, simultaneous=True), position=1
            )
            endpoint = require_expression(
                substitute_symbols(point, values, simultaneous=True), position=3
            )
            if specialized == expression and endpoint == point:
                continue
            exclusive = And(guard, Not(Or(*(earlier for _value, earlier in branches))))
            if exclusive == false:
                continue
            try:
                branch = _expand_cases(specialized, symbol, endpoint, order, expand, budget)
            except PoleError as exception:
                raise ValueError(_UNCERTIFIED_MESSAGE) from exception
            covered.append(guard)
            branches.append((branch, exclusive))
        unresolved.append(false if complete else And(reached, Not(Or(*covered))))
    generic_guard = Not(Or(*(guard for _branch, guard in branches)))
    if And(generic_guard, Or(*unresolved)) != false:
        raise ValueError(_UNCERTIFIED_MESSAGE)
    return Piecewise(*branches, (generic, true)) if branches else generic


def _critical_parameters(expression: Expr, symbol: Symbol, point: Expr) -> list[Expr]:
    coordinate, replacement, _inverse = local_approach(symbol, point, "+")
    local = require_expression(substitute_symbols(expression, {symbol: replacement}), position=1)
    local = require_expression(
        transform_deferred(
            local,
            lambda value: cancel(
                require_expression(prepare_symbolic_transformation(value), position=1)
            ),
        ),
        position=1,
    )
    derivative = require_expression(
        transform_deferred(
            local, lambda value: diff(require_expression(value, position=1), coordinate)
        ),
        position=1,
    )
    bases: set[Expr] = {
        require_expression(power.base, position=1)
        for power in local.atoms(Pow) | derivative.atoms(Pow)
        if coordinate in power.free_symbols
        and (power.exp.is_nonnegative is not True or power.exp.is_integer is not True)
    }
    bases.update(
        require_expression(term.args[0], position=1)
        for term in local.atoms(log)
        if coordinate in term.args[0].free_symbols
    )
    bases.update(
        (cos if isinstance(term, tan) else cosh)(require_expression(term.args[0], position=1))
        for term in local.atoms(tan, tanh)
        if coordinate in term.free_symbols
    )
    for term in local.atoms(*_MEROMORPHIC_COEFFICIENTS):
        endpoint = require_expression(
            substitute_symbols(term, {coordinate: Integer(0)}), position=1
        )
        if endpoint.is_finite is not False:
            continue
        argument = require_expression(_pole_argument(term), position=1)
        anchor = require_expression(
            substitute_symbols(argument, {coordinate: Integer(0)}), position=1
        )
        if anchor.is_finite is True and not anchor.free_symbols:
            bases.add(argument - anchor)
    conditions: set[Expr] = set()
    for base in bases:
        at_point = require_expression(
            substitute_symbols(base, {coordinate: Integer(0)}), position=1
        )
        if at_point.is_zero is True and base.free_symbols - {coordinate}:
            coefficients = (
                list(sparse_polynomial_coefficients(base, coordinate).values())
                if base.is_polynomial(coordinate)
                else exponential_coefficients(base, coordinate, Integer(0), _MAX_PARAMETER_SERIES)
            )
            if coefficients is None:
                raise ValueError(_UNCERTIFIED_MESSAGE)
            conditions.update(
                factor
                for coefficient in coefficients
                for factor in zero_factors(coefficient)
                if factor.free_symbols and factor.is_zero is not False
            )
            continue
        if not at_point.free_symbols or at_point.has(nan, zoo, oo, -oo):
            continue
        conditions.update(
            factor
            for factor in zero_factors(at_point)
            if factor.free_symbols and factor.is_zero is not False
        )
    return sorted(conditions, key=default_sort_key)


def _constant_functions(expression: Basic, symbol: Symbol) -> tuple[Basic, ...]:
    terms = transform_deferred(
        expression,
        lambda value: Tuple(
            *(
                term
                for term in value.atoms(*_MEROMORPHIC_COEFFICIENTS)
                if term.free_symbols and symbol not in term.free_symbols
            )
        ),
    )
    return terms.args


def _pole_argument(value: Basic) -> Basic:
    if isinstance(value, gamma | loggamma):
        return value.args[0]
    if isinstance(value, polygamma):
        return value.args[1]
    if isinstance(value, factorial):
        return require_expression(value.args[0], position=1) + 1
    return value


def _require_regular_coefficients(
    original: Expr, generic: Expr, symbol: Symbol, point: Expr
) -> None:
    constants = _constant_functions(original, symbol)
    candidates = [
        (coefficient, term_reachability(generic, coefficient))
        for coefficient in _constant_functions(generic, symbol)
    ]
    terms = transform_deferred(
        original, lambda value: Tuple(*value.atoms(*_MEROMORPHIC_COEFFICIENTS))
    )
    for term in terms.args:
        if symbol not in term.free_symbols:
            continue
        reached = near_condition(
            term_reachability(original, term), symbol, point, "-" if point == oo else "+"
        )
        endpoint = substitute_symbols(term, {symbol: point})
        candidates.extend(
            (coefficient, reached) for coefficient in _constant_functions(endpoint, symbol)
        )
    for coefficient, reached in candidates:
        covered = Or(
            *(
                term_reachability(original, source)
                for source in constants
                if _pole_argument(source) == _pole_argument(coefficient)
            )
        )
        if And(reached, Not(covered)) != false:
            raise ValueError(_UNCERTIFIED_MESSAGE)


def _parameter_points(
    expression: Expr, point: Expr, condition: Expr
) -> tuple[list[tuple[Substitution, Boolean]], bool]:
    if isinstance(condition, Symbol):
        return [({condition: Integer(0)}, Eq(condition, Integer(0)))], True
    loci, complete = critical_parameter_loci([condition], [], maximum=_MAX_PARAMETER_LOCI)
    points: list[tuple[Substitution, Boolean]] = [
        (dict[Basic, Basic](locus.values.items()), locus.condition) for locus in loci
    ]
    if complete:
        return points, True
    replacement: dict[Basic, Basic] = {condition: Integer(0)}
    if (
        substitute_symbols(expression, replacement) != expression
        or substitute_symbols(point, replacement) != point
    ):
        points.append((replacement, Eq(condition, Integer(0))))
        return points, True
    return points, False
