"""SoAI - Derivatives that stay undefined where branches meet without a slope [backend/core/math/symbolic_derivatives.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    Add,
    Derivative,
    DiracDelta,
    Dummy,
    Eq,
    Expr,
    Gt,
    Heaviside,
    Integer,
    Lt,
    Mod,
    Mul,
    Piecewise,
    Pow,
    Subs,
    ceiling,
    cos,
    default_sort_key,
    diff,
    false,
    floor,
    nan,
    oo,
    piecewise_fold,
    powsimp,
    sin,
    tan,
    together,
    true,
    zoo,
)
from sympy.logic.boolalg import And, Boolean, Not, Or

from core.math.symbolic_bindings import substitute_symbols, transform_deferred
from core.math.symbolic_branch_cuts import branch_cut_points
from core.math.symbolic_call_admission import retained_expansion_coefficients
from core.math.symbolic_complex_expansion import ComplexDecompositionLimit
from core.math.symbolic_domain import region_condition, region_restriction
from core.math.symbolic_integer_budget import prepare_symbolic_transformation
from core.math.symbolic_integer_lattice import is_closed_integer_region
from core.math.symbolic_limit_parameters import arithmetic_parameters
from core.math.symbolic_magnitude_domains import derivative_zero_regions, separate_magnitude_factors
from core.math.symbolic_piecewise_forms import (
    boundary_points,
    jump_functions,
    real_piecewise,
    undefined_region,
)
from core.math.symbolic_point_derivatives import (
    certified_additive_derivative,
    continuous_integrand,
    deferred_derivative,
    infinite_derivative_form,
    point_derivative,
    preserve_derivative_domain,
)
from core.math.symbolic_regions import near_condition
from core.math.symbolic_undefined import condition_at
from core.math.symbolic_values import (
    SYMBOLIC_FAILURES,
    require_bounded_integer,
    require_expression,
    require_symbol,
)
from core.math.symbolic_vanishing import expression_of

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sympy import Basic, Symbol

    from core.math.symbolic_values import DomainRestriction, SymbolicValue

__all__ = ("closed_restriction", "differentiate")

_MAX_DERIVATIVE_ORDER = 100
_MAX_JUMPS = 4
_UNFOUND_SLOPE_MESSAGE = "the slope where the branches of the expression meet could not be computed; substitute values for the parameters or simplify the expression"


def closed_restriction(restriction: DomainRestriction, symbol: Symbol) -> DomainRestriction:
    if region_condition(restriction.zero) is None or symbol not in restriction.zero.free_symbols:
        return restriction
    invalid = undefined_region(restriction)
    point: Symbol = Dummy("point", real=True)
    at_point = condition_at(invalid, {symbol: point})
    if point not in at_point.free_symbols:
        return region_restriction(at_point)
    if is_closed_integer_region(at_point, point):
        return restriction
    if invalid.free_symbols == {symbol} and not invalid.has(sin, cos, tan):
        try:
            return region_restriction(invalid.as_set().closure.as_relational(symbol))
        except SYMBOLIC_FAILURES as exception:
            raise ValueError(_UNFOUND_SLOPE_MESSAGE) from exception
    closed = Or(
        at_point,
        near_condition(invalid, symbol, point, "+"),
        near_condition(invalid, symbol, point, "-"),
    )
    return region_restriction(condition_at(closed, {point: symbol}))


def differentiate(
    value: SymbolicValue,
    variable: SymbolicValue,
    order: SymbolicValue | None = None,
    *,
    at: Expr | None = None,
) -> Expr:
    count = 1
    if order is not None:
        count = require_bounded_integer(order, position=3, maximum=_MAX_DERIVATIVE_ORDER)
    expression = require_expression(value, position=1)
    symbol = require_symbol(variable, position=2)
    if expression in (nan, oo, -oo, zoo):
        return nan
    if (pending := deferred_derivative(expression, symbol, count, at, differentiate)) is not None:
        return pending
    if constants := retained_expansion_coefficients(expression, symbol):
        return require_expression(
            transform_deferred(
                expression,
                lambda masked: differentiate(
                    require_expression(masked, position=1), variable, order, at=at
                ),
                opaque_values=constants,
                mask_pending=False,
            ),
            position=1,
        )
    original = expression
    expression = separate_magnitude_factors(expression, symbol)
    real_symbol = Dummy(symbol.name, real=True)
    prepared = require_expression(substitute_symbols(expression, {symbol: real_symbol}), position=1)
    integrand = continuous_integrand(
        expression, symbol, prepared, real_symbol, at if count == 1 else None
    )
    if integrand is not None:
        if count == 1:
            return integrand
        return differentiate(integrand, symbol, Integer(count - 1), at=at)
    exceptional_points, unresolved = derivative_zero_regions(expression, symbol, at=at)
    if count > 1 and unresolved == false:
        separated = certified_additive_derivative(
            expression, symbol, count, exceptional_points, at, differentiate
        )
        if separated is not None:
            return separated
    unresolved = condition_at(unresolved, {symbol: real_symbol})
    formed = infinite_derivative_form(prepared, real_symbol)
    try:
        current = real_piecewise(formed, real_symbol)
    except ComplexDecompositionLimit:
        pending = Derivative(expression, (symbol, count), evaluate=False)
        return pending if at is None else Subs(pending, symbol, at)
    if current in (nan, oo, -oo, zoo):
        return nan
    parameters: frozenset[Symbol] = frozenset()
    if (
        not exceptional_points
        and not _has_branches(current, real_symbol)
        and not jump_functions(current, real_symbol)
        and not branch_cut_points(current, real_symbol)
    ):
        current = _without_kinks(diff(current, real_symbol, count), real_symbol)
    else:
        parameters = arithmetic_parameters(original, symbol, *((at,) if at is not None else ()))
        for _step in range(count):
            current = _derivative(current, real_symbol, exceptional_points, parameters)
    current = _normalize_derivative(current, real_symbol)
    if count and unresolved != false:
        current = Piecewise(
            (Derivative(expression, (symbol, count), evaluate=False), unresolved),
            (current, true),
        )
    if current in (nan, oo, -oo, zoo):
        current = nan
    coordinate: dict[Symbol, Expr] = {real_symbol: symbol if at is None else at}
    result = require_expression(substitute_symbols(current, coordinate), position=1)
    return preserve_derivative_domain(
        result, original, symbol, count, parameters, at=at, real_coordinate=formed != prepared
    )


def _normalize_derivative(derivative: Expr, symbol: Symbol) -> Expr:
    if isinstance(derivative, Piecewise):
        return Piecewise(
            *(
                (_normalize_derivative(branch.expr, symbol), branch.cond)
                for branch in derivative.args
            )
        )
    if isinstance(derivative, Add):
        return Add(
            *(_normalize_derivative(expression_of(term), symbol) for term in derivative.args)
        )
    normalized = powsimp(derivative)
    if not isinstance(normalized, Mul):
        return normalized
    factors = [factor for factor in normalized.args if isinstance(factor, Expr)]
    constant = Mul(*(factor for factor in factors if symbol not in factor.free_symbols))
    varying = Mul(*(factor for factor in factors if symbol in factor.free_symbols))
    if (
        not constant.free_symbols
        or constant.is_zero is False
        or not any(power.exp.is_nonnegative is not True for power in varying.atoms(Pow))
    ):
        return normalized
    return Piecewise((Integer(0), Eq(constant, Integer(0))), (normalized, true))


def _without_kinks(derivative: Expr, symbol: Symbol) -> Expr:
    kinks = [
        Eq(expression_of(kink.args[0]), Integer(0))
        for function_type in (Heaviside, DiracDelta)
        for kink in derivative.atoms(function_type)
        if symbol in kink.free_symbols
    ]
    if not kinks:
        return derivative
    return piecewise_fold(Piecewise((nan, Or(*kinks)), (derivative, true)))


def _derivative(
    expression: Expr,
    symbol: Symbol,
    extra_points: Sequence[Expr],
    finite_parameters: frozenset[Symbol],
) -> Expr:
    derivative = _local_derivative(expression, symbol)
    corrections: list[tuple[Expr, Boolean]] = []
    points = (
        set(extra_points)
        | set(boundary_points(expression, symbol))
        | set(branch_cut_points(expression, symbol))
    )
    for point in sorted(points, key=default_sort_key):
        exact = point_derivative(expression, symbol, point, finite_parameters=finite_parameters)
        try:
            formula = substitute_symbols(derivative, {symbol: point})
        except SYMBOLIC_FAILURES:
            formula = None
        if exact != formula or exact == nan:
            corrections.append((exact, Eq(symbol, point)))
    return piecewise_fold(
        Piecewise(
            *corrections,
            (_jump_slope(expression, symbol), _jump_region(expression, symbol)),
            (derivative, true),
        )
    )


def _local_derivative(expression: Expr, symbol: Symbol) -> Expr:
    jumps = [
        jump for jump in jump_functions(expression, symbol) if isinstance(jump, floor | ceiling)
    ]
    frozen: dict[Basic, Basic] = {jump: Dummy("jump") for jump in jumps}
    return expression_of(
        diff(expression_of(expression.xreplace(frozen)), symbol).xreplace(
            {placeholder: jump for jump, placeholder in frozen.items()}
        )
    )


def _jump_slope(expression: Expr, symbol: Symbol) -> Expr:
    folded = piecewise_fold(expression)
    if isinstance(folded, Piecewise):
        return Piecewise(*((_jump_slope(pair.expr, symbol), pair.cond) for pair in folded.args))
    if not jump_functions(folded, symbol):
        return _local_derivative(folded, symbol)
    folded = require_expression(prepare_symbolic_transformation(folded), position=1)
    above = _adjacent_expression(folded, symbol, "+")
    below = _adjacent_expression(folded, symbol, "-")
    upper_slope = _local_derivative(above, symbol)
    lower_slope = _local_derivative(below, symbol)
    continuous = And(
        Eq(together(above - folded), Integer(0)), Eq(together(below - folded), Integer(0))
    )
    agreed = Eq(together(upper_slope - lower_slope), Integer(0))
    return piecewise_fold(Piecewise((upper_slope, And(continuous, agreed)), (nan, true)))


def _adjacent_expression(expression: Expr, symbol: Symbol, side: str) -> Expr:
    jumps = jump_functions(expression, symbol)
    if len(jumps) > _MAX_JUMPS:
        raise ValueError(_UNFOUND_SLOPE_MESSAGE)
    step = Dummy("step")
    replacements: dict[Basic, Basic] = {}
    for jump in jumps:
        argument = expression_of(jump.args[0])
        if not isinstance(jump, floor | ceiling) or jump_functions(argument, symbol):
            raise ValueError(_UNFOUND_SLOPE_MESSAGE)
        change = expression_of(substitute_symbols(argument, {symbol: symbol + step})) - argument
        crossed = near_condition(
            Lt(change, 0) if isinstance(jump, floor) else Gt(change, 0),
            step,
            Integer(0),
            side,
        )
        at_integer = Eq(argument, floor(argument))
        offset = -1 if isinstance(jump, floor) else 1
        replacements[jump] = Piecewise((jump + offset, And(at_integer, crossed)), (jump, true))
    return piecewise_fold(expression_of(expression.xreplace(replacements)))


def _jump_region(expression: Expr, symbol: Symbol) -> Boolean:
    folded = piecewise_fold(expression)
    if not isinstance(folded, Piecewise):
        return _crossings(jump_functions(folded, symbol))
    regions: list[Boolean] = []
    earlier: list[Boolean] = []
    for pair in folded.args:
        active = And(pair.cond, *(Not(condition) for condition in earlier))
        regions.append(And(active, _jump_region(pair.expr, symbol)))
        regions.append(_crossings(jump_functions(pair.cond, symbol)))
        earlier.append(pair.cond)
    return Or(*regions)


def _crossings(jumps: list[Expr]) -> Boolean:
    crossings: list[Boolean] = []
    for jump in jumps:
        first, *rest = jump.args
        if not isinstance(first, Expr):
            continue
        argument = first
        if isinstance(jump, Mod) and rest and isinstance(rest[0], Expr):
            argument = first / rest[0]
        crossings.append(Eq(argument, floor(argument)))
    return Or(*crossings)


def _has_branches(expression: Expr, symbol: Symbol) -> bool:
    return any(
        symbol in pair.cond.free_symbols
        for piecewise in expression.atoms(Piecewise)
        for pair in piecewise.args
    )
