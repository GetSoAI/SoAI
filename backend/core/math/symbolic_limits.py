"""SoAI - Limits that follow the approached branch and parameter special cases [backend/core/math/symbolic_limits.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    Abs,
    AccumBounds,
    Dummy,
    Eq,
    Expr,
    Float,
    Integer,
    Limit,
    Max,
    Min,
    Order,
    Piecewise,
    Symbol,
    cos,
    false,
    fraction,
    nan,
    oo,
    piecewise_fold,
    sin,
    tan,
    together,
    trigsimp,
    true,
    zoo,
)
from sympy.logic.boolalg import And, Boolean, Not

from core.math.result_projection import OUTCOME_NO_LIMIT
from core.math.symbolic_bindings import substitute_symbols, transform_deferred
from core.math.symbolic_call_admission import prepare_trigonometric_transformation
from core.math.symbolic_common_branches import (
    evaluate_branches,
    exclusive_branches,
    finite_limit_value,
    fold_limit_branches,
    tidy_limit_branches,
)
from core.math.symbolic_function_endpoints import (
    infinite_ordinate_angles,
    retained_function_compositions,
)
from core.math.symbolic_integer_budget import prepare_symbolic_transformation
from core.math.symbolic_limit_parameters import (
    LIMIT_CASES_MESSAGE,
    bounded_limit_result,
    evaluate_native_limit,
    preserve_limit_parameters,
    regular_limit_domain,
)
from core.math.symbolic_local_branches import normalize_local_branches, prepare_infinite_axis_limit
from core.math.symbolic_periodic import has_repeated_waves, trigonometric_limit
from core.math.symbolic_piecewise_forms import jump_functions, real_piecewise
from core.math.symbolic_polynomial_coefficients import real_exponential_coefficients
from core.math.symbolic_regions import near_condition, simplest_condition
from core.math.symbolic_rounding import periodic_rounding_range, settle_jumps, unsettled_jump
from core.math.symbolic_text import format_symbolic_text
from core.math.symbolic_values import (
    SYMBOLIC_FAILURES,
    SymbolicOutcome,
    require_expression,
    require_symbol,
)

if TYPE_CHECKING:
    from core.math.symbolic_values import SymbolicValue

__all__ = ("approach_sides", "evaluate_limit", "limit_direction", "limit_of")

_MAX_PAIRED_CASES = 16
_LIMIT_FAILURE_MESSAGE = (
    "this limit could not be computed; simplify the expression or take a one-sided limit"
)
_PARAMETRIC_JUMP_MESSAGE = "the limit of floor, ceil or % depends on whether the parameters make its argument a whole number at the point; substitute values for the parameters first"


def evaluate_limit(
    value: SymbolicValue,
    variable: SymbolicValue,
    point: SymbolicValue,
    side: SymbolicValue | None = None,
) -> SymbolicValue:
    symbol = require_symbol(variable, position=2)
    target = require_expression(point, position=3)
    expression = require_expression(value, position=1)
    direction = limit_direction(side)
    pending = _pending_limit(expression, symbol, target, direction)
    if target.is_infinite is not True:
        coordinate = Dummy(symbol.name, real=True)
        expression = require_expression(
            substitute_symbols(expression, {symbol: target + coordinate}), position=1
        )
        symbol, target = coordinate, Integer(0)
    approach = approach_sides(target, direction)[0]
    if target in (oo, -oo):
        normalized = prepare_infinite_axis_limit(expression, symbol, target, approach)
        if normalized is None:
            return pending
        expression = normalized
    if expression.has(Abs) and not expression.has(Order):
        certified = trigonometric_limit(expression, symbol, target, approach)
        if certified is not None and not certified.has(Limit):
            return certified
    axes = infinite_ordinate_angles(expression)
    if target.is_extended_real is True:
        expression = require_expression(
            transform_deferred(
                expression,
                lambda masked: real_piecewise(require_expression(masked, position=1), symbol),
                opaque_values=axes,
                mask_pending=False,
            ),
            position=1,
        )
    if expression.has(sin, cos, tan):
        expression = require_expression(
            transform_deferred(
                expression,
                lambda masked: trigsimp(
                    require_expression(prepare_trigonometric_transformation(masked), position=1)
                ),
                opaque_values=axes
                | retained_function_compositions(expression, independent_of=symbol),
            ),
            position=1,
        )
    return limit_of(expression, symbol, target, direction, pending=pending)


def limit_direction(side: SymbolicValue | None) -> str | None:
    if side is None:
        return None
    if side == Integer(1):
        return "+"
    if side == Integer(-1):
        return "-"
    raise ValueError("argument 4 must be 1 (approach from above) or -1 (approach from below)")


def approach_sides(target: Expr, direction: str | None) -> tuple[str, ...]:
    if target.is_infinite:
        return ("+" if target.is_extended_negative else "-",)
    return ("+", "-") if direction is None else (direction,)


def limit_of(
    expression: Expr,
    symbol: Symbol,
    target: Expr,
    direction: str | None,
    *,
    pending: Limit | None = None,
    finite_parameters: frozenset[Symbol] = frozenset(),
) -> SymbolicValue:
    sides = approach_sides(target, direction)
    original = pending
    if pending is None:
        pending = _pending_limit(expression, symbol, target, direction)
    values = [
        bounded_limit_result(
            _sided(
                normalize_local_branches(expression, symbol, target, side),
                symbol,
                target,
                side,
                depth=0,
            )
        )
        for side in sides
    ]
    result: SymbolicValue
    if len(values) == 1:
        value = values[0]
        result = pending if isinstance(value, Limit) and value.has(Order) else value
    else:
        above, below = values
        result = _two_sided(above, below, original)
    source, coordinate, endpoint, _direction = pending.args
    source_point = require_expression(endpoint, position=3)
    regular = regular_limit_domain(
        require_expression(source, position=1),
        require_symbol(coordinate, position=2),
        source_point,
        approach_sides(source_point, direction),
        finite_parameters=finite_parameters,
    )
    if regular == true:
        return bounded_limit_result(result)
    if not isinstance(result, Expr) or result == pending:
        return pending
    return bounded_limit_result(fold_limit_branches(Piecewise((result, regular), (pending, true))))


def _pending_limit(expression: Expr, symbol: Symbol, target: Expr, direction: str | None) -> Limit:
    if symbol in target.free_symbols:
        coordinate = Dummy(symbol.name, **symbol.assumptions0)
        expression = require_expression(
            substitute_symbols(expression, {symbol: coordinate}), position=1
        )
        symbol = coordinate
    sides = approach_sides(target, direction)
    return Limit(expression, symbol, target, sides[0] if len(sides) == 1 else "+-")


def _sided(expression: Expr, symbol: Symbol, target: Expr, side: str, *, depth: int) -> Expr:
    folded = piecewise_fold(
        settle_jumps(piecewise_fold(expression), symbol, target, side, near=near_condition)
    )
    if isinstance(folded, Piecewise):
        return tidy_limit_branches(
            evaluate_branches(
                folded,
                symbol,
                target,
                side,
                lambda branch: _sided(branch, symbol, target, side, depth=depth),
                maximum=_MAX_PAIRED_CASES,
                normalize=finite_limit_value,
            )
        )
    if any(
        remainder.variables != (symbol,) or remainder.point != (target,)
        for remainder in folded.atoms(Order)
    ):
        return _pending_limit(folded, symbol, target, side)
    jumps = jump_functions(folded, symbol)
    if target in (oo, -oo):
        if (coefficients := real_exponential_coefficients(folded, symbol)) is not None:
            slope = coefficients[1] if target == oo else -coefficients[1]
            if slope.is_negative is True:
                return Integer(0)
            if slope.is_positive is True:
                return oo
    certified = trigonometric_limit(folded, symbol, target, side)
    if certified is None and jumps:
        certified = periodic_rounding_range(folded, symbol, target, jumps)
    if certified is not None:
        return certified
    for jump in jumps:
        if unsettled_jump(jump, symbol, target):
            raise ValueError(
                _PARAMETRIC_JUMP_MESSAGE
                if (jump.free_symbols | target.free_symbols) - {symbol}
                else _LIMIT_FAILURE_MESSAGE
            )
    if symbol in folded.free_symbols:
        folded = require_expression(prepare_symbolic_transformation(folded), position=1)
    try:
        generic = evaluate_native_limit(folded, symbol, target, side)
    except SYMBOLIC_FAILURES as exception:
        raise ValueError(_LIMIT_FAILURE_MESSAGE) from exception
    if generic.has(AccumBounds) and (
        len(jumps) > 1
        or (jumps and target in (oo, -oo))
        or has_repeated_waves(folded, symbol, target)
    ):
        return _pending_limit(folded, symbol, target, side)
    if generic.has(AccumBounds) and not isinstance(generic, AccumBounds):
        scale, bounds = generic.as_independent(AccumBounds, as_Add=False)
        if not (
            isinstance(bounds, AccumBounds)
            and scale.is_extended_real is True
            and scale.is_finite is True
        ):
            raise ValueError(_LIMIT_FAILURE_MESSAGE)
        first, last = scale * bounds.min, scale * bounds.max
        generic = AccumBounds(Min(first, last), Max(first, last))
    if generic.has(Limit):
        return generic
    return preserve_limit_parameters(
        folded,
        symbol,
        target,
        generic,
        depth=depth,
        evaluate=lambda branch, point: (
            nan
            if branch.has(zoo, nan) and not branch.has(Piecewise)
            else _sided(
                normalize_local_branches(branch, symbol, point, side),
                symbol,
                point,
                side,
                depth=depth + 1,
            )
        ),
    )


def _two_sided(above: Expr, below: Expr, pending: Limit | None = None) -> SymbolicValue:
    if above == below:
        return above
    if isinstance(above, Piecewise) or isinstance(below, Piecewise):
        lower_cases = exclusive_branches(below)
        cases: list[tuple[Expr, Boolean]] = []
        for upper, reached in exclusive_branches(above):
            for lower, met in lower_cases:
                chosen = simplest_condition(And(reached, met))
                if chosen == false:
                    continue
                agreement = _agreement(upper, lower, pending)
                if agreement == nan and pending is not None and nan not in (upper, lower):
                    agreement = pending
                cases.append((agreement, chosen))
                if len(cases) > _MAX_PAIRED_CASES:
                    raise ValueError(LIMIT_CASES_MESSAGE)
        return tidy_limit_branches(fold_limit_branches(Piecewise(*cases)))
    agreed = _agreement(above, below, pending)
    if agreed == nan and nan not in (above, below):
        return SymbolicOutcome(
            outcome=OUTCOME_NO_LIMIT,
            text="does not exist",
            note=(
                f"the two-sided limit does not exist: from below it is {format_symbolic_text(below)}, "
                f"from above it is {format_symbolic_text(above)}"
            ),
            approximate_numbers=tuple(above.atoms(Float) | below.atoms(Float)),
        )
    return agreed


def _agreement(above: Expr, below: Expr, pending: Limit | None) -> Expr:
    if above == below:
        return above
    if above.has(Limit) or below.has(Limit):
        if pending is None:
            raise ValueError(_LIMIT_FAILURE_MESSAGE)
        return pending
    if any(side.has(oo, -oo, zoo, nan) for side in (above, below)):
        return nan
    agreed = Eq(fraction(together(above - below))[0], Integer(0))
    if agreed == false:
        return nan
    return Piecewise((pending if pending is not None else nan, Not(agreed)), (above, true))
