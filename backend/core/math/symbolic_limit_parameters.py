"""SoAI - Exceptional parameter loci and regularity of symbolic limits [backend/core/math/symbolic_limit_parameters.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    Basic,
    Eq,
    Expr,
    Integer,
    Piecewise,
    Pow,
    Rel,
    atan,
    atanh,
    collect,
    false,
    fraction,
    gamma,
    limit,
    log,
    piecewise_fold,
    polygamma,
    sign,
    tan,
    tanh,
    together,
    true,
)
from sympy.logic.boolalg import And, Boolean, Not, Or

from core.math.symbolic_bindings import substitute_symbols, transform_deferred
from core.math.symbolic_factors import zero_factors
from core.math.symbolic_function_endpoints import retained_function_compositions
from core.math.symbolic_polynomial_coefficients import sparse_polynomial_coefficients
from core.math.symbolic_regions import near_condition
from core.math.symbolic_undefined import finite_complex_condition, term_reachability
from core.math.symbolic_values import SYMBOLIC_FAILURES, require_expression
from core.math.symbolic_vanishing import exponential_coefficients, parameter_zeros

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from sympy import Symbol

    from core.math.symbolic_values import SymbolicValue

__all__ = (
    "LIMIT_CASES_MESSAGE",
    "arithmetic_parameters",
    "bounded_limit_result",
    "evaluate_native_limit",
    "preserve_limit_parameters",
    "regular_limit_domain",
)

_MAX_RESULT_RELATIONS = 24
_MAX_CASE_DEPTH = 3
_MAX_CASES = 16
_MAX_EXPONENTIAL_ORDER = 9
LIMIT_CASES_MESSAGE = "the result splits into too many cases for the parameters; substitute values for the parameters first"


def bounded_limit_result[Value: SymbolicValue](value: Value) -> Value:
    if isinstance(value, Basic) and len(value.atoms(Rel)) > _MAX_RESULT_RELATIONS:
        raise ValueError(LIMIT_CASES_MESSAGE)
    return value


def evaluate_native_limit(expression: Expr, symbol: Symbol, target: Expr, side: str) -> Expr:
    retained = retained_function_compositions(expression, independent_of=symbol)
    return require_expression(
        transform_deferred(
            expression,
            lambda masked: (
                limit(require_expression(masked, position=1), symbol, target)
                if target.is_infinite
                else limit(require_expression(masked, position=1), symbol, target, side)
            ),
            opaque_values=retained,
            mask_pending=False,
        ),
        position=1,
    )


def arithmetic_parameters(expression: Expr, symbol: Symbol, *points: Expr) -> frozenset[Symbol]:
    endpoints = {parameter for point in points for parameter in point.free_symbols}
    return frozenset(
        parameter
        for parameter in (expression.free_symbols | endpoints) - {symbol}
        if parameter in endpoints
        or term_reachability(expression, parameter, include_conditions=False, opaque_deferred=True)
        != false
    )


def preserve_limit_parameters(
    expression: Expr,
    symbol: Symbol,
    target: Expr,
    generic: Expr,
    *,
    depth: int,
    evaluate: Callable[[Expr, Expr], Expr],
) -> Expr:
    cases: list[tuple[Expr, Boolean]] = []
    for condition in _singular_parameters(expression, symbol, target, generic):
        prepared = expression
        zero: dict[Basic, Basic] = {condition: Integer(0)}
        substitutions: list[tuple[Mapping[Basic, Basic], Boolean]] = [
            (zero, Eq(condition, Integer(0)))
        ]
        if substitute_symbols(prepared, zero) == prepared:
            prepared = collect(expression, symbol)
        if substitute_symbols(prepared, zero) == prepared:
            substitutions = [
                (
                    dict[Basic, Basic](values.items()),
                    And(*(Eq(name, value) for name, value in values.items())),
                )
                for values in parameter_zeros([condition])
            ]
        for values, reached in substitutions:
            if depth >= _MAX_CASE_DEPTH:
                raise ValueError(LIMIT_CASES_MESSAGE)
            special = evaluate(
                require_expression(substitute_symbols(prepared, values), position=1),
                require_expression(substitute_symbols(target, values), position=3),
            )
            if special != substitute_symbols(generic, values):
                cases.append((special, reached))
        if len(cases) > _MAX_CASES:
            raise ValueError(LIMIT_CASES_MESSAGE)
    return piecewise_fold(Piecewise(*cases, (generic, true))) if cases else generic


def _singular_parameters(
    expression: Expr, symbol: Symbol, target: Expr, generic: Expr
) -> list[Expr]:
    if not (expression.free_symbols | target.free_symbols | generic.free_symbols) - {symbol}:
        return []
    singular: list[Basic] = [fraction(together(generic))[1]]
    singular.extend(item.args[0] for item in generic.atoms(sign))
    singular.extend(item.base for item in generic.atoms(Pow) if item.exp.is_negative)
    if target.is_infinite:
        for polynomial in fraction(together(expression)):
            if polynomial.free_symbols - {symbol} and polynomial.is_polynomial(symbol):
                coefficients = sparse_polynomial_coefficients(polynomial, symbol)
                singular.append(coefficients[max(coefficients)] if coefficients else Integer(0))
    else:
        singular.append(substitute_symbols(fraction(together(expression))[1], {symbol: target}))
    for power in expression.atoms(Pow):
        if symbol not in power.exp.free_symbols:
            continue
        if symbol not in power.base.free_symbols:
            singular.append(power.base)
        elif power.base.is_polynomial(symbol):
            singular.extend(sparse_polynomial_coefficients(power.base, symbol).values())
        elif not target.is_infinite:
            exponential_terms = exponential_coefficients(
                power.base, symbol, target, _MAX_EXPONENTIAL_ORDER
            )
            if exponential_terms is not None:
                singular.extend(exponential_terms)
    return list(
        dict.fromkeys(
            factor
            for item in singular
            if isinstance(item, Expr)
            for factor in zero_factors(item)
            if factor.free_symbols and symbol not in factor.free_symbols
        )
    )


def regular_limit_domain(
    expression: Expr,
    symbol: Symbol,
    target: Expr,
    sides: tuple[str, ...],
    *,
    finite_parameters: frozenset[Symbol] = frozenset(),
) -> Boolean:
    if symbol not in expression.free_symbols or not (
        expression.free_symbols | target.free_symbols
    ) - {symbol}:
        return true
    guards: list[Boolean] = [
        Or(
            Not(
                _local_reachability(
                    expression, parameter, symbol, target, sides, include_conditions=False
                )
            ),
            finite_complex_condition(parameter),
        )
        for parameter in expression.free_symbols - {symbol} - finite_parameters
    ]
    guards.extend(
        finite_complex_condition(parameter) for parameter in target.free_symbols - finite_parameters
    )
    result = transform_deferred(
        expression,
        lambda masked: _regular_domain(masked, symbol, target, sides),
    )
    return And(*guards, result) if isinstance(result, Boolean) else And(*guards)


def _regular_domain(
    expression: Basic, symbol: Symbol, target: Expr, sides: tuple[str, ...]
) -> Boolean:
    if target.is_infinite:
        return true
    guards: list[Boolean] = []
    for term in expression.atoms(gamma, polygamma, log, tan, tanh, atan, atanh, Pow):
        if symbol not in term.free_symbols:
            continue
        regular: Boolean
        if isinstance(term, Pow):
            if symbol not in term.exp.free_symbols or not term.base.free_symbols - {symbol}:
                continue
            endpoint = require_expression(
                substitute_symbols(term.base, {symbol: target}), position=1
            )
            if (
                term.base.is_polynomial(symbol)
                or exponential_coefficients(term.base, symbol, target, _MAX_EXPONENTIAL_ORDER)
                is not None
            ):
                continue
            regular = And(finite_complex_condition(endpoint), Not(Eq(endpoint, Integer(0))))
        else:
            endpoint = require_expression(substitute_symbols(term, {symbol: target}), position=1)
            if not endpoint.free_symbols:
                continue
            regular = finite_complex_condition(endpoint)
        reached = _local_reachability(expression, term, symbol, target, sides)
        if reached != false:
            guards.append(Or(Not(reached), regular))
    return And(*guards)


def _local_reachability(
    expression: Basic,
    term: Basic,
    symbol: Symbol,
    target: Expr,
    sides: tuple[str, ...],
    *,
    include_conditions: bool = True,
) -> Boolean:
    reached = term_reachability(
        expression,
        term,
        include_conditions=include_conditions,
        opaque_deferred=not include_conditions,
    )
    try:
        return Or(*(near_condition(reached, symbol, target, side) for side in sides))
    except SYMBOLIC_FAILURES:
        return true
