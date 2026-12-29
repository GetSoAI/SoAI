"""SoAI - Definite integration with scoped exceptional parameter cases [backend/core/math/symbolic_integral_operations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    Add,
    Dummy,
    Eq,
    Expr,
    Integer,
    Integral,
    Piecewise,
    Pow,
    Product,
    Sum,
    factor_terms,
    false,
    nan,
    oo,
    piecewise_fold,
    re,
    true,
    zoo,
)
from sympy.logic.boolalg import And, Boolean, Not, Or

from core.math.symbolic_bindings import substitute_symbols, transform_deferred
from core.math.symbolic_branch_cuts import branch_cut_points
from core.math.symbolic_integral_checks import checked_integral, has_unresolved_branch_parameters
from core.math.symbolic_integral_completion import (
    complete_integral,
    integral_weight_sign,
    nonfinite_integral_needs_deferral,
)
from core.math.symbolic_integral_compositions import integrate_principal_compositions
from core.math.symbolic_integral_nonfinite import integrate_nonfinite_expression
from core.math.symbolic_integral_singularities import has_unresolved_power_singularities
from core.math.symbolic_integration import integrate_expression, periodic_branch_integral
from core.math.symbolic_limit_parameters import arithmetic_parameters
from core.math.symbolic_parameter_specialization import (
    parameter_poles,
    preserve_parameter_denominators,
)
from core.math.symbolic_piecewise_forms import is_analytic, real_piecewise
from core.math.symbolic_power_admission import ensure_symbolic_power_within_budget
from core.math.symbolic_spans import (
    integral_path,
    integral_remainder_needs_deferral,
    span_condition,
)
from core.math.symbolic_undefined import (
    finite_complex_condition,
    has_nonfinite_value,
    term_reachability,
    undefined_branches,
)
from core.math.symbolic_values import (
    SYMBOLIC_FAILURES,
    require_boolean_condition,
    require_expression,
    require_symbol,
)

if TYPE_CHECKING:
    from sympy import Symbol

    from core.math.symbolic_values import SymbolicValue

    type IntegrationLimits = Symbol | tuple[Symbol, Expr, Expr]

__all__ = ("integrate_symbolic",)


def integrate_symbolic(
    value: SymbolicValue,
    variable: SymbolicValue,
    low: SymbolicValue | None = None,
    high: SymbolicValue | None = None,
    *,
    crossing: Boolean = false,
) -> Expr:
    symbol = require_symbol(variable, position=2)
    integrand = require_expression(value, position=1)
    if (low is None) != (high is None):
        raise ValueError("provide both the low and high limits, or neither")
    limits = (
        symbol
        if low is None or high is None
        else (symbol, require_expression(low, position=3), require_expression(high, position=4))
    )
    empty = Eq(limits[1], limits[2]) if isinstance(limits, tuple) else false
    if empty == true:
        return Integer(0)
    original = Integral(integrand, limits)
    if integral_remainder_needs_deferral(integrand, limits):
        return original
    result = _integrate_value(integrand, limits, original=original, empty=empty)
    if not isinstance(limits, tuple) or result == original:
        return result
    parameters = _erased_parameters(integrand, result, *limits)
    undefined: Boolean = false
    constant, weight = integrand.as_independent(symbol, as_Add=False)
    if constant.free_symbols and symbol in weight.free_symbols:
        if integral_weight_sign(weight, *limits, require_nonzero=True) is not None:
            result = require_expression(
                transform_deferred(
                    result, lambda masked: factor_terms(require_expression(masked, position=1))
                ),
                position=1,
            )
        else:
            parameters.update(constant.free_symbols)
            if _weight_has_zero_region(weight, *limits):
                undefined = Not(finite_complex_condition(constant))
    elif isinstance(integrand, Add):
        parameters.update(_nonfinite_additive_parameters(integrand, *limits))
    parameters |= (limits[1].free_symbols | limits[2].free_symbols) - result.free_symbols
    if not parameters and crossing == false:
        return result
    regular = And(Not(crossing), *(finite_complex_condition(parameter) for parameter in parameters))
    return Piecewise((Integer(0), empty), (nan, undefined), (result, regular), (original, true))


def _weight_has_zero_region(value: Expr, symbol: Symbol, low: Expr, high: Expr) -> bool:
    if not value.has(Piecewise) or has_nonfinite_value(value):
        return False
    try:
        vanished = undefined_branches(value, vanishing=True)
        return span_condition(vanished, symbol, low, high) == true
    except SYMBOLIC_FAILURES:
        return False


def _erased_parameters(
    integrand: Expr, result: Expr, symbol: Symbol, low: Expr, high: Expr
) -> set[Symbol]:
    parameters = set(arithmetic_parameters(integrand, symbol)) - result.free_symbols
    if not integrand.has(Piecewise):
        return parameters
    for parameter in tuple(parameters):
        reached = term_reachability(integrand, parameter, include_conditions=False)
        try:
            if span_condition(reached, symbol, low, high) == false:
                parameters.remove(parameter)
        except SYMBOLIC_FAILURES:
            continue
    return parameters


def _nonfinite_additive_parameters(
    integrand: Add, symbol: Symbol, low: Expr, high: Expr
) -> set[Symbol]:
    parameters: set[Symbol] = set()
    signs: dict[Expr, int] = {}
    for term in integrand.args:
        coefficient, weight = require_expression(term, position=1).as_independent(
            symbol, as_Add=False
        )
        multiplier, scale = coefficient.as_coeff_Mul()
        if not scale.free_symbols:
            continue
        sign = integral_weight_sign(multiplier * weight, symbol, low, high, require_nonzero=True)
        if sign is None or scale in signs and sign != signs[scale]:
            parameters.update(scale.free_symbols)
        if sign is not None:
            signs[scale] = sign
    return parameters


def _integrate_value(
    integrand: Expr,
    limits: IntegrationLimits,
    *,
    original: Integral,
    empty: Boolean,
) -> Expr:
    symbol = limits[0] if isinstance(limits, tuple) else limits
    low, high = limits[1:] if isinstance(limits, tuple) else (None, None)
    if isinstance(limits, tuple) and has_unresolved_power_singularities(integrand, *limits):
        return original
    if isinstance(limits, tuple):
        complex_power = _integrate_complex_power(integrand, *limits)
        if complex_power is not None:
            return complex_power
    if isinstance(limits, tuple) and nonfinite_integral_needs_deferral(original):
        return original
    if integrand.has(Integral, Sum, Product):
        constant, varying = integrand.as_independent(symbol, as_Add=True)
        if constant.has(Integral, Sum, Product):
            measure = integrate_symbolic(Integer(1), symbol, low, high)
            if measure.has(oo, -oo, zoo, nan):
                return original
            return constant * measure + integrate_symbolic(varying, symbol, low, high)
        constant, varying = integrand.as_independent(symbol, as_Add=False)
        if constant.has(Integral, Sum, Product):
            evaluated = integrate_symbolic(varying, symbol, low, high)
            if evaluated.has(oo, -oo, zoo, nan, Integral, Sum, Product):
                return original
            if (
                isinstance(limits, tuple)
                and constant.is_finite is not True
                and (
                    evaluated.is_finite is not True
                    or evaluated.is_zero is not False
                    or integral_weight_sign(varying, *limits) is None
                )
            ):
                return original
            return constant * evaluated
    unknown_bounds = isinstance(limits, tuple) and any(
        bound.free_symbols and bound.is_finite is not True and bound.is_extended_real is not True
        for bound in limits[1:]
    )
    if (
        has_unresolved_branch_parameters(integrand, symbol)
        or integrand.has(Integral)
        or (unknown_bounds and not is_analytic(integrand, symbol))
    ):
        return Piecewise(
            (Integer(0), empty), (complete_integral(original, integrate_symbolic), true)
        )
    path = integral_path(limits[1], limits[2]) if isinstance(limits, tuple) else None
    if path is not None:
        offset, scale, first, last = path
        parameter = Dummy("interval", real=True)
        integrand = scale * require_expression(
            substitute_symbols(integrand, {symbol: offset + scale * parameter}), position=1
        )
        symbol = parameter
        limits = (symbol, first, last)
    nonfinite = integrate_nonfinite_expression(integrand, limits, original=original)
    if nonfinite is not None:
        return nonfinite
    composed = integrate_principal_compositions(
        integrand,
        limits,
        evaluate=lambda expression, boundary: (
            integrate_symbolic(expression, *boundary)
            if isinstance(boundary, tuple)
            else integrate_symbolic(expression, boundary)
        ),
    )
    if composed is not None:
        if isinstance(limits, tuple):
            composed = Piecewise((Integer(0), empty), (composed, true))
            return preserve_parameter_denominators(
                composed, original, original.free_symbols, integral_poles=_integral_parameter_poles
            )
        return preserve_parameter_denominators(
            composed, original, integrand.free_symbols - {symbol}
        )
    prepared = real_piecewise(integrand, symbol)
    periodic = periodic_branch_integral(prepared, limits, original=original)
    if periodic is not None:
        return periodic
    if isinstance(limits, tuple):
        crossings = branch_cut_points(integrand, symbol)
        if crossings:
            checked = checked_integral(
                Integral(integrand, limits),
                integrand,
                *limits,
                branch_points=crossings,
                original=original,
            )
            checked = Piecewise((Integer(0), empty), (checked, true))
            return preserve_parameter_denominators(
                checked, original, original.free_symbols, integral_poles=_integral_parameter_poles
            )
    try:
        result = integrate_expression(prepared, limits)
    except SYMBOLIC_FAILURES:
        if prepared == integrand:
            raise
        prepared = integrand
        result = integrate_expression(prepared, limits)
    if result.has(Integral) and prepared != integrand:
        result = integrate_expression(integrand, limits)
    if isinstance(limits, tuple):
        checked = checked_integral(result, integrand, *limits, original=original)
        checked = Piecewise((Integer(0), empty), (checked, true))
        return preserve_parameter_denominators(
            checked, original, original.free_symbols, integral_poles=_integral_parameter_poles
        )
    return preserve_parameter_denominators(result, original, integrand.free_symbols - {symbol})


def _integrate_complex_power(value: Expr, symbol: Symbol, low: Expr, high: Expr) -> Expr | None:
    if not (
        isinstance(value, Pow)
        and value.base == symbol
        and value.exp.is_number
        and value.exp.is_real is False
        and value.exp.is_finite is True
        and all(bound.is_real is True and bound.is_number for bound in (low, high))
        and (
            (low.is_nonnegative is True and (-high).is_nonnegative is True)
            or (high.is_nonnegative is True and (-low).is_nonnegative is True)
        )
    ):
        return None
    exponent = value.exp + 1
    order = re(exponent)
    if (-order).is_nonnegative is True:
        return nan
    if order.is_positive is not True:
        return None
    ensure_symbolic_power_within_budget(low, exponent)
    ensure_symbolic_power_within_budget(high, exponent)
    return (
        (high**exponent if high != 0 else Integer(0)) - (low**exponent if low != 0 else Integer(0))
    ) / exponent


def _integral_parameter_poles(integral: Integral, parameters: frozenset[Symbol]) -> Boolean:
    bound = {boundary[0] for boundary in integral.limits}
    condition = parameter_poles(
        integral.function, set(parameters - bound), integral_poles=_integral_parameter_poles
    )
    for index, boundary in enumerate(integral.limits):
        if len(boundary) != 3:
            raise ValueError("the parameter pole domain requires definite integration bounds")
        coordinate, first, last = boundary
        start, end = (last, first) if (last - first).is_extended_negative is True else (first, last)
        condition = span_condition(condition, coordinate, start, end)
        outer = {following[0] for following in integral.limits[index + 1 :]}
        visible = set(parameters - outer)
        condition = Or(
            condition,
            *(
                parameter_poles(endpoint, visible, integral_poles=_integral_parameter_poles)
                for endpoint in (first, last)
            ),
        )
    folded = piecewise_fold(condition)
    if not isinstance(folded, Piecewise):
        return require_boolean_condition(folded)
    reached: Boolean = true
    alternatives: list[Boolean] = []
    for branch in folded.args:
        alternatives.append(And(reached, branch.cond, require_boolean_condition(branch.expr)))
        reached = And(reached, Not(branch.cond))
    return Or(*alternatives)
