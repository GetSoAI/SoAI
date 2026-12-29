"""SoAI - Certified point slopes with explicit deferred contributions [backend/core/math/symbolic_point_derivatives.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    AccumBounds,
    Add,
    Contains,
    Derivative,
    Dummy,
    Expr,
    Gt,
    Integer,
    Integral,
    Limit,
    Lt,
    Mul,
    Order,
    Piecewise,
    Product,
    S,
    Subs,
    Sum,
    atan,
    atanh,
    erf,
    erfc,
    exp,
    nan,
    oo,
    piecewise_fold,
    tanh,
    true,
    zoo,
)
from sympy.calculus.util import continuous_domain
from sympy.logic.boolalg import And, Not, Or

from core.math.symbolic_bindings import substitute_symbols, transform_deferred
from core.math.symbolic_limit_parameters import arithmetic_parameters
from core.math.symbolic_limits import limit_of
from core.math.symbolic_piecewise_forms import is_real_valued
from core.math.symbolic_regions import near_condition
from core.math.symbolic_undefined import (
    condition_at,
    finite_complex_condition,
    term_reachability,
    undefined_branches,
    undefined_when,
)
from core.math.symbolic_values import SYMBOLIC_FAILURES, UNEVALUATED_SYMBOLIC_TYPES
from core.math.symbolic_vanishing import expression_of

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from sympy import Basic, Symbol
    from sympy.logic.boolalg import Boolean

__all__ = (
    "certified_additive_derivative",
    "continuous_integrand",
    "deferred_derivative",
    "infinite_derivative_form",
    "point_derivative",
    "preserve_derivative_domain",
)

_UNFOUND_SLOPE_MESSAGE = "the slope where the branches of the expression meet could not be computed; substitute values for the parameters or simplify the expression"
_MAX_INFINITE_CASES = 16
_INFINITY_SENSITIVE_FUNCTIONS = (atan, atanh, tanh, erf, erfc, exp)


def deferred_derivative(
    expression: Expr,
    symbol: Symbol,
    count: int,
    at: Expr | None,
    differentiate: Callable[[Expr, Symbol, Integer], Expr],
) -> Expr | None:
    remainders = {
        remainder for remainder in expression.atoms(Order) if symbol not in remainder.variables
    }
    if not expression.has(Derivative) and not remainders:
        return None
    pending: Expr = Derivative(expression, (symbol, count), evaluate=False)
    if at is not None:
        pending = Subs(pending, symbol, at)
    if expression.has(Derivative):
        return pending
    reached = Or(*(term_reachability(expression, remainder) for remainder in remainders))
    point = Dummy(symbol.name, real=True)
    try:
        neighborhood = Or(
            condition_at(reached, {symbol: point}),
            near_condition(reached, symbol, point, "+"),
            near_condition(reached, symbol, point, "-"),
        )
    except SYMBOLIC_FAILURES:
        return pending
    coordinate: dict[Symbol, Expr] = {point: symbol}
    region = condition_at(neighborhood, coordinate)
    uncertain = region if at is None else condition_at(region, {symbol: at})
    if uncertain == true:
        return pending
    regular = expression_of(
        expression.xreplace({remainder: Integer(0) for remainder in remainders})
    )
    regular = expression_of(piecewise_fold(Piecewise((Integer(0), region), (regular, true))))
    derivative = differentiate(regular, symbol, Integer(count))
    if at is not None:
        derivative = expression_of(substitute_symbols(derivative, {symbol: at}))
    return Piecewise((pending, uncertain), (derivative, true))


def continuous_integrand(
    expression: Expr, symbol: Symbol, prepared: Expr, coordinate: Symbol, at: Expr | None
) -> Expr | None:
    if not (
        isinstance(expression, Integral)
        and expression.limits == ((symbol,),)
        and isinstance(prepared, Integral)
        and prepared.limits == ((coordinate,),)
    ):
        return None
    try:
        continuous = continuous_domain(prepared.function, coordinate, S.Reals) == S.Reals
    except SYMBOLIC_FAILURES:
        return None
    if not continuous:
        return None
    if at is None:
        return expression.function
    return expression_of(substitute_symbols(expression.function, {symbol: at}))


def certified_additive_derivative(
    expression: Expr,
    symbol: Symbol,
    count: int,
    points: Sequence[Expr],
    at: Expr | None,
    differentiate: Callable[[Expr, Symbol, Integer], Expr],
) -> Expr | None:
    if not points or not isinstance(expression, Add):
        return None
    regular, pending = expression.as_independent(Integral, Sum, Product, as_Add=True)
    if regular == 0 or pending == 0 or regular.free_symbols - {symbol}:
        return None
    derivative = regular
    for order in range(1, count + 1):
        try:
            derivative = differentiate(regular, symbol, Integer(order))
        except ValueError:
            return None
        if derivative.has(*UNEVALUATED_SYMBOLIC_TYPES, nan, oo, -oo, zoo):
            return None
        for point in points:
            slope = substitute_symbols(derivative, {symbol: point})
            if not isinstance(slope, Expr) or slope.is_finite is not True:
                return None
    pending = Derivative(pending, (symbol, count), evaluate=False)
    return (
        derivative + pending
        if at is None
        else expression_of(substitute_symbols(derivative, {symbol: at})) + Subs(pending, symbol, at)
    )


def infinite_derivative_form(expression: Expr, symbol: Symbol) -> Expr:
    if not expression.has(oo, -oo):
        return expression
    if isinstance(expression, Mul) and expression.as_independent(symbol, as_Add=False)[0] in (
        oo,
        -oo,
    ):
        return nan
    return expression_of(
        transform_deferred(expression, lambda value: _infinite_products(value, symbol))
    )


def _infinite_products(expression: Basic, symbol: Symbol) -> Expr:
    replacements: dict[Basic, Basic] = {}
    cases = 1
    for branch in expression.atoms(Piecewise):
        cases *= len(branch.args)
    for product in expression.atoms(Mul):
        constant, varying = product.as_independent(symbol, as_Add=False)
        if constant not in (oo, -oo) or not is_real_valued(varying, symbol):
            continue
        replacement = Piecewise(
            (constant, Gt(varying, Integer(0))),
            (-constant, Lt(varying, Integer(0))),
            (nan, true),
        )
        cases *= len(replacement.args) if isinstance(replacement, Piecewise) else 1
        if cases > _MAX_INFINITE_CASES:
            raise ValueError(_UNFOUND_SLOPE_MESSAGE)
        replacements[product] = replacement
    return piecewise_fold(expression_of(expression.xreplace(replacements)))


def preserve_derivative_domain(
    value: Expr,
    expression: Expr,
    symbol: Symbol,
    count: int,
    parameters: frozenset[Symbol],
    *,
    at: Expr | None = None,
    real_coordinate: bool = False,
    finite_parameters: frozenset[Symbol] = frozenset(),
) -> Expr:
    if count and expression.has(oo, -oo, zoo, nan):
        undefined: Boolean = Not(finite_complex_condition(expression))
        if at is not None:
            undefined = condition_at(undefined, {symbol: at})
        value = undefined_when(value, undefined)
    parameters = (
        parameters
        | frozenset(
            parameter
            for term in expression.atoms(*_INFINITY_SENSITIVE_FUNCTIONS)
            if symbol in term.free_symbols
            for parameter in arithmetic_parameters(term, symbol)
        )
    ) - finite_parameters
    regular = And(
        *(finite_complex_condition(parameter) for parameter in parameters),
        Contains(symbol if at is None else at, S.Reals) if real_coordinate else true,
    )
    if regular == true:
        return value
    pending: Expr = Derivative(expression, (symbol, count), evaluate=False)
    if at is not None:
        pending = Subs(pending, symbol, at)
    return Piecewise((value, regular), (pending, true))


def point_derivative(
    expression: Expr,
    symbol: Symbol,
    point: Expr,
    *,
    finite_parameters: frozenset[Symbol] = frozenset(),
) -> Expr:
    if isinstance(expression, Add):
        regular, pending = expression.as_independent(Integral, Sum, Product, as_Add=True)
        if regular != 0 and pending != 0:
            try:
                slope = point_derivative(
                    regular, symbol, point, finite_parameters=finite_parameters
                )
            except ValueError:
                slope = nan
            if not slope.has(*UNEVALUATED_SYMBOLIC_TYPES) and slope.is_finite is True:
                return slope + Subs(Derivative(pending, symbol, evaluate=False), symbol, point)
    step = Dummy("step")
    try:
        value = expression_of(substitute_symbols(expression, {symbol: point}))
    except SYMBOLIC_FAILURES:
        return nan
    shifted = expression_of(substitute_symbols(expression, {symbol: point + step}))
    parameters = arithmetic_parameters(expression, symbol, point)
    limit = limit_of(
        (shifted - value) / step,
        step,
        Integer(0),
        None,
        finite_parameters=parameters | finite_parameters,
    )
    if isinstance(limit, Expr) and (limit.has(Limit) or step in limit.free_symbols):
        raise ValueError(_UNFOUND_SLOPE_MESSAGE)
    slope = _finite(limit) if isinstance(limit, Expr) else nan
    return preserve_derivative_domain(
        slope,
        expression,
        symbol,
        1,
        parameters,
        at=point,
        finite_parameters=finite_parameters,
    )


def _finite(slope: Expr) -> Expr:
    if isinstance(slope, Piecewise):
        return piecewise_fold(Piecewise(*((_finite(pair.expr), pair.cond) for pair in slope.args)))
    if isinstance(slope, AccumBounds):
        return undefined_when(_finite(slope.min), undefined_branches(slope))
    return nan if slope.has(oo, -oo, zoo) else slope
