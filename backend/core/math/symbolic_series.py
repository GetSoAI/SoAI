"""SoAI - Symbolic series on certified local branches [backend/core/math/symbolic_series.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    AccumBounds,
    Add,
    Dummy,
    Expr,
    Integer,
    Mul,
    Order,
    Piecewise,
    PoleError,
    Pow,
    Tuple,
    ceiling,
    exp,
    expand,
    expand_power_base,
    floor,
    log,
    nan,
    oo,
    piecewise_fold,
    series,
    zoo,
)

from core.math.symbolic_bindings import substitute_symbols, transform_deferred
from core.math.symbolic_call_admission import retained_expansion_coefficients
from core.math.symbolic_common_branches import evaluate_branches
from core.math.symbolic_complex_admission import admitted_complex_components
from core.math.symbolic_function_endpoints import retained_function_compositions
from core.math.symbolic_integer_budget import (
    prepare_symbolic_transformation,
    replace_symbolic_nodes,
)
from core.math.symbolic_limit_parameters import evaluate_native_limit
from core.math.symbolic_local_branches import normalize_local_branches
from core.math.symbolic_power_admission import symbolic_power
from core.math.symbolic_rounding import local_approach
from core.math.symbolic_series_parameters import expand_parameter_series
from core.math.symbolic_values import (
    UNEVALUATED_SYMBOLIC_TYPES,
    require_bounded_integer,
    require_expression,
    require_symbol,
)

if TYPE_CHECKING:
    from sympy import Basic, Symbol

    from core.math.symbolic_values import SymbolicValue

__all__ = ("expand_series",)

_MAX_SERIES_ORDER = 50
_DEFAULT_SERIES_ORDER = 6
_MAX_COMMON_BRANCHES = 16


def expand_series(
    value: SymbolicValue,
    variable: SymbolicValue,
    point: SymbolicValue | None = None,
    order: SymbolicValue | None = None,
) -> Expr:
    expression = require_expression(value, position=1)
    symbol = require_symbol(variable, position=2)
    expansion_point = Integer(0) if point is None else require_expression(point, position=3)
    expansion_order = (
        _DEFAULT_SERIES_ORDER
        if order is None
        else require_bounded_integer(order, position=4, maximum=_MAX_SERIES_ORDER)
    )
    return require_expression(
        transform_deferred(
            expression,
            lambda masked: expand_parameter_series(
                require_expression(masked, position=1),
                symbol,
                expansion_point,
                expansion_order,
                expand=_expand_local_series,
            ),
            opaque_values=retained_expansion_coefficients(expression, symbol),
            mask_pending=False,
        ),
        position=1,
    )


def _expand_local_series(
    expression: Expr, symbol: Symbol, expansion_point: Expr, expansion_order: int
) -> Expr:
    folded = require_expression(
        transform_deferred(
            expression,
            lambda value: piecewise_fold(
                normalize_local_branches(
                    require_expression(value, position=1), symbol, expansion_point, "+"
                )
            ).xreplace({zoo: nan}),
            opaque_values=(zoo,),
        ),
        position=1,
    )
    if not isinstance(folded, Piecewise):
        return _native_series(folded, symbol, expansion_point, expansion_order)
    direction = "-" if expansion_point.is_extended_positive and expansion_point.is_infinite else "+"
    return evaluate_branches(
        folded,
        symbol,
        expansion_point,
        direction,
        lambda branch: _native_series(branch, symbol, expansion_point, expansion_order),
        maximum=_MAX_COMMON_BRANCHES,
        normalize=lambda branch: _common_series(branch, symbol, expansion_point, expansion_order),
    )


def _native_series(expression: Expr, symbol: Symbol, point: Expr, order: int) -> Expr:
    unsettled = transform_deferred(
        expression,
        lambda value: Tuple(
            *(term for term in value.atoms(floor, ceiling) if symbol in term.free_symbols)
        ),
    )
    if unsettled.args:
        raise ValueError(
            "the rounding terms could not be certified on the approached series region; substitute parameter values or simplify the expression first"
        )
    if symbol in expression.free_symbols:
        expression = require_expression(prepare_symbolic_transformation(expression), position=1)
    try:
        return require_expression(
            transform_deferred(
                expression,
                lambda masked: _power_series(
                    require_expression(masked, position=1), symbol, point, order
                ),
                opaque_values=retained_function_compositions(expression, independent_of=symbol),
                mask_pending=False,
            ),
            position=1,
        )
    except PoleError:
        monomial = _complex_monomial(expression, symbol, point, order)
        if monomial is None:
            raise
        return monomial


def _complex_monomial(expression: Expr, symbol: Symbol, point: Expr, order: int) -> Expr | None:
    if expression.has(*UNEVALUATED_SYMBOLIC_TYPES):
        return None
    coordinate, replacement, scale = local_approach(symbol, point, "+")
    local = require_expression(
        prepare_symbolic_transformation(substitute_symbols(expression, {symbol: replacement})),
        position=1,
    )
    coefficient, exponent = expand_power_base(local).as_coeff_exponent(coordinate)
    if (
        coordinate in coefficient.free_symbols | exponent.free_symbols
        or coefficient.is_finite is not True
        or exponent.is_finite is not True
        or exponent.is_real is not False
    ):
        return None
    real, _imaginary = admitted_complex_components(exponent)
    if (real - order).is_nonnegative is True:
        return Order(scale**order, (symbol, point))
    if (real - order).is_negative is True:
        return coefficient * scale**exponent
    return None


def _common_series(value: Expr, symbol: Symbol, point: Expr, order: int) -> Expr | None:
    remainders = value.atoms(Order)
    principal = require_expression(
        value.xreplace({remainder: Integer(0) for remainder in remainders}), position=1
    )
    if principal.has(*UNEVALUATED_SYMBOLIC_TYPES, AccumBounds, nan, zoo, oo):
        return None
    if point not in (oo, -oo) and point.is_finite is not True:
        return None
    step = Dummy("series_step")
    orientation = -1 if point == -oo else 1
    coordinate = orientation / step if point in (oo, -oo) else point + step
    if remainders:
        direct: set[Basic] = (
            {value}
            if isinstance(value, Order)
            else set(value.args) if isinstance(value, Add) else set()
        )
        if not remainders <= direct or not all(
            _compatible_remainder(remainder, symbol, point, coordinate, step, order)
            for remainder in remainders
        ):
            return None
    else:
        local = require_expression(value.subs(symbol, coordinate), position=1)
        if not local.is_polynomial(step):
            return None
    scale = orientation / symbol if point in (oo, -oo) else symbol - point
    return principal + Order(scale**order, (symbol, point))


def _compatible_remainder(
    remainder: Order, symbol: Symbol, point: Expr, coordinate: Expr, step: Symbol, order: int
) -> bool:
    if remainder.variables != (symbol,) or remainder.point != (point,):
        return False
    monomial = expand(require_expression(remainder.expr.subs(symbol, coordinate), position=1))
    exponent = (
        Integer(0)
        if monomial == 1
        else (
            Integer(1)
            if monomial == step
            else monomial.exp if isinstance(monomial, Pow) and monomial.base == step else None
        )
    )
    return isinstance(exponent, Integer) and int(exponent) >= order


def _power_series(expression: Expr, symbol: Symbol, point: Expr, order: int) -> Expr:
    replacements: dict[Basic, Basic] = {}
    for term in expression.atoms(Pow, exp):
        if isinstance(term, Pow):
            base, exponent = term.base, term.exp
        elif isinstance(term, exp) and isinstance(term.args[0], Mul):
            logarithms = [factor for factor in term.args[0].args if isinstance(factor, log)]
            if len(logarithms) != 1:
                continue
            logarithm = logarithms[0]
            base = require_expression(logarithm.args[0], position=1)
            exponent = Mul(
                *(
                    require_expression(factor, position=1)
                    for factor in term.args[0].args
                    if factor != logarithm
                )
            )
        else:
            continue
        if symbol not in base.free_symbols or symbol not in exponent.free_symbols:
            continue
        endpoint = evaluate_native_limit(base, symbol, point, "+")
        if endpoint.is_zero is not True and endpoint.is_infinite is not True:
            continue
        fixed = evaluate_native_limit(exponent, symbol, point, "+")
        if fixed.is_finite is not True or fixed.has(AccumBounds, *UNEVALUATED_SYMBOLIC_TYPES):
            continue
        residual = (exponent - fixed) * log(base)
        if evaluate_native_limit(residual, symbol, point, "+") != 0:
            raise ValueError("the logarithmic correction has no certified vanishing limit")
        replacements[term] = symbolic_power(base, fixed) * exp(residual)
    prepared = (
        require_expression(replace_symbolic_nodes(expression, replacements), position=1)
        if replacements
        else expression
    )
    result = series(prepared, symbol, point, order)
    if prepared != expression and isinstance(result, Order):
        ratio = evaluate_native_limit(prepared / result.expr, symbol, point, "+")
        if ratio.is_finite is not True:
            raise ValueError("the series order could not be certified for this varying exponent")
    return result
