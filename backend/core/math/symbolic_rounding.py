"""SoAI - Bounded componentwise rounding on a certified local approach [backend/core/math/symbolic_rounding.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    AccumBounds,
    Basic,
    Dummy,
    Eq,
    Expr,
    Gt,
    I,
    Integer,
    Lt,
    Max,
    Min,
    Piecewise,
    Rational,
    ceiling,
    false,
    floor,
    limit,
    nan,
    oo,
    piecewise_fold,
    simplify,
    true,
)

from core.math.errors import MathExpressionError
from core.math.symbolic_bindings import substitute_symbols, transform_deferred
from core.math.symbolic_complex_admission import admitted_complex_components
from core.math.symbolic_expansion_admission import admit_symbolic_expansion, rational_content
from core.math.symbolic_integer_budget import (
    prepare_symbolic_transformation,
    replace_symbolic_nodes,
)
from core.math.symbolic_piecewise_forms import floor_form, jump_functions
from core.math.symbolic_polynomial_coefficients import sparse_polynomial_coefficients
from core.math.symbolic_polynomial_ranges import closed_polynomial_bounds
from core.math.symbolic_undefined import term_reachability
from core.math.symbolic_values import SYMBOLIC_FAILURES, require_expression

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from sympy import Symbol
    from sympy.logic.boolalg import Boolean

    type NearCondition = Callable[[Boolean, Symbol, Expr, str], Boolean]

__all__ = ("local_approach", "periodic_rounding_range", "settle_jumps", "unsettled_jump")

_MAX_ROUNDING_CASES = 16


def local_approach(symbol: Symbol, point: Expr, side: str) -> tuple[Symbol, Expr, Expr]:
    coordinate = Dummy("local_direction", positive=True)
    if point in (oo, -oo):
        orientation = -1 if point == -oo else 1
        return coordinate, orientation / coordinate, orientation / symbol
    orientation = 1 if side == "+" else -1
    return coordinate, point + orientation * coordinate, orientation * (symbol - point)


def settle_jumps(
    expression: Expr,
    symbol: Symbol,
    target: Expr,
    side: str,
    *,
    near: NearCondition,
    parameter_cases: bool = False,
) -> Expr:
    if target.free_symbols or symbol not in expression.free_symbols:
        return expression
    return require_expression(
        transform_deferred(
            expression,
            lambda value: _settle_jumps(
                require_expression(value, position=1),
                symbol,
                target,
                side,
                near=near,
                parameter_cases=parameter_cases,
            ),
        ),
        position=1,
    )


def _settle_jumps(
    expression: Expr,
    symbol: Symbol,
    target: Expr,
    side: str,
    *,
    near: NearCondition,
    parameter_cases: bool,
) -> Expr:
    current = floor_form(expression, symbol)
    if not jump_functions(current, symbol):
        return current
    generated: set[Basic] = set()
    while True:
        settled: dict[Basic, Basic] = {}
        for jump in jump_functions(current, symbol):
            try:
                reached = near(term_reachability(current, jump), symbol, target, side)
            except ValueError:
                reached = true
            if reached == false:
                continue
            value = _settled(jump, symbol, target, side, near=near, parameter_cases=parameter_cases)
            if value is not None and value != jump:
                settled[jump] = value
                generated.update(value.atoms(Piecewise))
        if not settled:
            return current
        current = _bounded_fold(
            require_expression(current.xreplace(settled), position=1), generated
        )


def _bounded_fold(value: Expr, generated: set[Basic]) -> Expr:
    cases = 1
    for branch in generated:
        cases *= len(branch.args)
        if cases > _MAX_ROUNDING_CASES:
            raise ValueError(
                "the rounding terms split into too many parameter cases; substitute parameter values first"
            )
    return piecewise_fold(value)


def _settled(
    jump: Expr,
    symbol: Symbol,
    target: Expr,
    side: str,
    *,
    near: NearCondition,
    parameter_cases: bool,
) -> Expr | None:
    if not isinstance(jump, floor | ceiling):
        return None
    argument = require_expression(jump.args[0], position=1)
    if argument.has(Piecewise) or jump_functions(argument, symbol):
        return None
    coordinate, replacement, inverse = local_approach(symbol, target, side)
    local = require_expression(substitute_symbols(argument, {symbol: replacement}), position=1)
    real, imaginary = admitted_complex_components(local)
    rounding = floor if isinstance(jump, floor) else ceiling
    components = [
        _real_settled(component, rounding, coordinate, near=near, parameter_cases=parameter_cases)
        for component in (real, imaginary)
    ]
    return require_expression(
        substitute_symbols(components[0] + I * components[1], {coordinate: inverse}), position=1
    )


def _real_settled(
    argument: Expr,
    rounding: type[floor] | type[ceiling],
    symbol: Symbol,
    *,
    near: NearCondition,
    parameter_cases: bool,
) -> Expr:
    unchanged = rounding(argument)
    if symbol not in argument.free_symbols:
        return unchanged
    try:
        start = limit(argument, symbol, Integer(0), "+")
    except SYMBOLIC_FAILURES:
        return unchanged
    if not (start.is_number and start.is_finite and start.is_extended_real):
        return unchanged
    approached = start
    if start.is_integer is None:
        prepared = prepare_symbolic_transformation(start, collect_exponent_factors=True)
        admit_symbolic_expansion(prepared)
        try:
            start = require_expression(simplify(prepared), position=1)
        except SYMBOLIC_FAILURES:
            return unchanged
    if start.is_integer is False:
        return rounding(start)
    if start.is_integer is None:
        rounded = rounding(start)
        if not isinstance(rounded, Integer):
            return unchanged
        if Eq(start, rounded) == true:
            start = rounded
        else:
            lower = rounded if rounding is floor else rounded - 1
            return (
                rounded if Gt(start, lower) == true and Lt(start, lower + 1) == true else unchanged
            )
    above = near(Gt(argument, approached), symbol, Integer(0), "+")
    below = near(Lt(argument, approached), symbol, Integer(0), "+")
    if above == true:
        return start if rounding is floor else start + 1
    if below == true:
        return start - 1 if rounding is floor else start
    if above == false and below == false:
        return start
    if parameter_cases:
        return Piecewise(
            (start if rounding is floor else start + 1, above),
            (start - 1 if rounding is floor else start, below),
            (start, true),
        )
    return unchanged


def periodic_rounding_range(
    expression: Expr, symbol: Symbol, target: Expr, jumps: Sequence[Expr]
) -> Expr | None:
    if target == 0:
        reciprocal = Dummy("reciprocal", real=True, nonzero=True)
        expression = require_expression(
            substitute_symbols(expression, {symbol: 1 / reciprocal}), position=1
        )
        symbol = reciprocal
        jumps = jump_functions(expression, symbol)
    elif target not in (oo, -oo):
        return None
    if expression.free_symbols != {symbol}:
        return None
    coefficients: dict[Expr, tuple[Rational, Rational]] = {}
    degree = None
    scale = None
    for jump in jumps:
        if not isinstance(jump, floor | ceiling):
            return None
        try:
            polynomial = sparse_polynomial_coefficients(
                require_expression(jump.args[0], position=1), symbol
            )
        except (ValueError, MathExpressionError):
            return None
        offset = polynomial.pop(0, Integer(0))
        if len(polynomial) != 1:
            return None
        power, rate = polynomial.popitem()
        if degree is not None and power != degree:
            return None
        weight, factor = rate.as_coeff_Mul()
        if not isinstance(offset, Rational) or not isinstance(weight, Rational):
            return None
        if scale is not None and factor != scale:
            return None
        degree, scale = power, factor
        coefficients[jump] = weight, offset
    if (
        degree is None
        or degree <= 0
        or scale is None
        or scale.is_real is not True
        or scale.is_zero is not False
    ):
        return None
    try:
        content = rational_content([weight for weight, _ in coefficients.values()])
    except MathExpressionError:
        return None
    terms: dict[Expr, tuple[int, Rational]] = {}
    cuts: set[Expr] = {Integer(0), Integer(1)}
    for jump, (rate, offset) in coefficients.items():
        multiple = rate / content
        if not isinstance(multiple, Integer):
            return None
        slope = int(multiple)
        if not 0 < abs(slope) <= _MAX_ROUNDING_CASES:
            return None
        terms[jump] = slope, offset
        first = offset.p // offset.q + min(0, slope)
        for boundary in range(first + 1, first + abs(slope) + 1):
            cut = (boundary - offset) / slope
            if 0 < cut < 1:
                cuts.add(cut)
        if len(cuts) > _MAX_ROUNDING_CASES:
            return None
    integer = Dummy("period", integer=True)
    fraction = Dummy("fraction", real=True)
    points = sorted(cuts)
    values: list[Expr] = []
    for start, end in zip(points[:-1], points[1:], strict=True):
        for sample in (start, (start + end) / 2):
            replaced: dict[Basic, Basic] = {
                jump: slope * integer
                + (floor if isinstance(jump, floor) else ceiling)(slope * sample + offset)
                for jump, (slope, offset) in terms.items()
            }
            replaced[symbol**degree] = (integer + (sample if sample == start else fraction)) / (
                scale * content
            )
            residual = require_expression(replace_symbolic_nodes(expression, replaced), position=1)
            if residual.free_symbols - {fraction}:
                return None
            bounds = closed_polynomial_bounds(residual, fraction, start, end)
            if bounds is None:
                return None
            values.extend(bounds)
    return AccumBounds(Min(*values), Max(*values))


def unsettled_jump(jump: Expr, symbol: Symbol, target: Expr) -> bool:
    if not target.is_infinite:
        return bool((jump.free_symbols | target.free_symbols) - {symbol})
    argument = jump.args[0]
    try:
        approached = limit(argument, symbol, target) if isinstance(argument, Expr) else nan
    except SYMBOLIC_FAILURES:
        return True
    return not (approached.is_infinite or isinstance(approached, AccumBounds))
