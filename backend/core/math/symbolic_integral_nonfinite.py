"""SoAI - Integrate certified real regions of coordinate-dependent nonfinite expressions [backend/core/math/symbolic_integral_nonfinite.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    Abs,
    Add,
    Dummy,
    Eq,
    Expr,
    Function,
    Gt,
    Integer,
    Integral,
    Lt,
    Piecewise,
    Pow,
    atan2,
    default_sort_key,
    false,
    im,
    nan,
    oo,
    pi,
    true,
    zoo,
)
from sympy.logic.boolalg import And, Boolean, Not

from core.math.symbolic_bindings import substitute_symbols
from core.math.symbolic_integer_budget import replace_symbolic_nodes
from core.math.symbolic_integral_checks import checked_integral
from core.math.symbolic_integration import integrate_expression
from core.math.symbolic_piecewise_forms import is_analytic
from core.math.symbolic_power_admission import symbolic_power
from core.math.symbolic_spans import span_condition
from core.math.symbolic_undefined import expression_value_nodes, has_nonfinite_value
from core.math.symbolic_values import (
    SYMBOLIC_FAILURES,
    UNEVALUATED_SYMBOLIC_TYPES,
    require_expression,
)

if TYPE_CHECKING:
    from sympy import Basic, Symbol

__all__ = ("integral_region_sign", "integrate_nonfinite_expression")

_MAX_NONFINITE_REGIONS = 16


def integral_region_sign(
    value: Expr, symbol: Symbol, low: Expr, high: Expr, *, require_nonzero: bool
) -> int | None:
    if is_analytic(value, symbol) and (not require_nonzero or value.is_zero is False):
        if value.is_nonnegative is True:
            return 1
        if (-value).is_nonnegative is True:
            return -1
    if value.free_symbols - {symbol} or not all(
        endpoint.is_extended_real is True for endpoint in (low, high)
    ):
        return None
    if all(endpoint.is_nonnegative is True for endpoint in (low, high)):
        coordinate = Dummy(symbol.name, positive=True)
    elif all((-endpoint).is_nonnegative is True for endpoint in (low, high)):
        coordinate = Dummy(symbol.name, negative=True)
    else:
        coordinate = Dummy(symbol.name, real=True)
    prepared = require_expression(substitute_symbols(value, {symbol: coordinate}), position=1)
    if im(prepared).is_zero is not True:
        return None
    try:
        if (
            require_nonzero
            and span_condition(Eq(prepared, Integer(0)), coordinate, low, high) != false
        ):
            return None
        if span_condition(Lt(prepared, 0), coordinate, low, high) == false:
            return 1
        if span_condition(Gt(prepared, 0), coordinate, low, high) == false:
            return -1
    except SYMBOLIC_FAILURES:
        return None
    return None


def integrate_nonfinite_expression(
    value: Expr, limits: Symbol | tuple[Symbol, Expr, Expr], *, original: Integral
) -> Expr | None:
    symbol = limits[0] if isinstance(limits, tuple) else limits
    if not has_nonfinite_value(value) and not any(
        isinstance(term, Pow) and term.base.is_zero is True and symbol in term.exp.free_symbols
        for term in expression_value_nodes(value)
    ):
        return None
    if symbol not in value.free_symbols:
        if isinstance(limits, tuple) and all(
            bound.is_extended_real is True for bound in limits[1:]
        ):
            measure = limits[2] - limits[1]
            if measure.is_zero is False and (
                measure.is_finite is True or value in (oo, -oo, zoo, nan)
            ):
                return value * measure
        return original
    if (
        isinstance(limits, tuple)
        and not all(bound.is_extended_real is True for bound in limits[1:])
        or value.has(*UNEVALUATED_SYMBOLIC_TYPES)
    ):
        return original
    coordinate = Dummy(symbol.name, real=True)
    prepared = require_expression(substitute_symbols(value, {symbol: coordinate}), position=1)
    prepared = _nonfinite_forms(prepared, coordinate)
    if not isinstance(limits, tuple):
        if has_nonfinite_value(prepared):
            return original
        primitive = integrate_expression(prepared, coordinate)
        original_coordinate: dict[Symbol, Expr] = {coordinate: symbol}
        return require_expression(substitute_symbols(primitive, original_coordinate), position=1)
    try:
        result = _integrate_regions(prepared, coordinate, limits[1], limits[2])
    except SYMBOLIC_FAILURES:
        return original
    return original if result is None else result


def _nonfinite_forms(value: Expr, symbol: Symbol) -> Expr:
    replacements: dict[Basic, Basic] = {}
    candidates = tuple(expression_value_nodes(value))
    for power in (term for term in candidates if isinstance(term, Pow)):
        if power.base.is_zero is True and power.exp.is_real is True:
            replacements[power] = symbolic_power(power.base, power.exp)
            continue
        if (
            power.exp not in (oo, -oo)
            or symbol not in power.base.free_symbols
            or power.base.is_real is not True
        ):
            continue
        small = Lt(Abs(power.base), Integer(1))
        large = Gt(Abs(power.base), Integer(1))
        positive: Boolean = Gt(power.base, Integer(1))
        if power.exp == -oo:
            positive = And(Gt(power.base, Integer(0)), Lt(power.base, Integer(1)))
        replacements[power] = Piecewise(
            (Integer(0), small if power.exp == oo else large),
            (oo, positive),
            (power, true),
        )
    for function in (term for term in candidates if isinstance(term, Function)):
        if isinstance(function, atan2):
            ordinate, abscissa = function.args
            if (
                abscissa == -oo
                and isinstance(ordinate, Expr)
                and ordinate.is_real is True
                and ordinate.is_finite is True
            ):
                replacements[function] = Piecewise((-pi, Lt(ordinate, Integer(0))), (pi, true))
            continue
        if len(function.args) != 1 or not isinstance(function.args[0], Expr):
            continue
        constant, varying = function.args[0].as_independent(symbol, as_Add=False)
        if (
            constant not in (oo, -oo)
            or symbol not in varying.free_symbols
            or varying.is_real is not True
            or varying.is_finite is not True
        ):
            continue
        replacements[function] = Piecewise(
            (require_expression(function.func(constant), position=1), Gt(varying, Integer(0))),
            (require_expression(function.func(-constant), position=1), Lt(varying, Integer(0))),
            (nan, true),
        )
    return require_expression(replace_symbolic_nodes(value, replacements), position=1)


def _integrate_regions(value: Expr, symbol: Symbol, low: Expr, high: Expr) -> Expr | None:
    measure = _region_measure(true, symbol, low, high)
    if measure is None:
        return None
    pending: list[tuple[Expr, Boolean, Expr]] = [(value, true, measure)]
    contributions: list[Expr] = []
    regions = 0
    while pending:
        current, reached, measure = pending.pop()
        conditional = min(
            (term for term in expression_value_nodes(current) if isinstance(term, Piecewise)),
            key=default_sort_key,
            default=None,
        )
        if conditional is not None:
            regions += len(conditional.args)
            if regions > _MAX_NONFINITE_REGIONS:
                return None
            for branch in conditional.args:
                branch_region = And(reached, branch.cond)
                reached = And(reached, Not(branch.cond))
                branch_measure = _region_measure(branch_region, symbol, low, high)
                if branch_measure is None:
                    return None
                if branch_measure.is_zero is True:
                    continue
                replaced = require_expression(
                    replace_symbolic_nodes(current, {conditional: branch.expr}), position=1
                )
                pending.append((replaced, branch_region, branch_measure))
            continue
        if has_nonfinite_value(current):
            if symbol not in current.free_symbols:
                contributions.append(current * measure)
                continue
            constant, varying = current.as_independent(symbol, as_Add=False)
            if constant not in (oo, -oo) or varying.is_real is not True:
                return None
            for condition, point_value in (
                (Gt(varying, Integer(0)), constant),
                (Lt(varying, Integer(0)), -constant),
                (Eq(varying, Integer(0)), nan),
            ):
                part = _region_measure(And(reached, condition), symbol, low, high)
                if part is None:
                    return None
                if part.is_zero is not True:
                    contributions.append(point_value * part)
            continue
        selected = Piecewise((current, reached), (Integer(0), true))
        result = integrate_expression(selected, (symbol, low, high))
        contributions.append(checked_integral(result, selected, symbol, low, high))
    return Add(*contributions)


def _region_measure(condition: Boolean, symbol: Symbol, low: Expr, high: Expr) -> Expr | None:
    present = span_condition(condition, symbol, low, high)
    if present == false:
        return Integer(0)
    if present != true:
        return None
    measure = integrate_expression(
        Piecewise((Integer(1), condition), (Integer(0), true)), (symbol, low, high)
    )
    return measure if measure.is_extended_real is True and measure.is_zero is False else None
