"""SoAI - Certificates for periodic real phases and their attainable extrema [backend/core/math/symbolic_periodic.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from itertools import islice
from typing import TYPE_CHECKING

from sympy import (
    Abs,
    AccumBounds,
    Add,
    Dummy,
    Expr,
    Integer,
    Interval,
    Limit,
    Max,
    Min,
    Pow,
    Rational,
    Rel,
    S,
    ceiling,
    chebyshevt,
    cos,
    exp,
    floor,
    oo,
    pi,
    preorder_traversal,
    sin,
    tan,
)
from sympy.calculus.util import continuous_domain, function_range, periodicity

from core.math.exact_integers import exact_least_common_multiple
from core.math.symbolic_integer_budget import replace_symbolic_nodes
from core.math.symbolic_polynomial_coefficients import (
    affine_coefficients,
    sparse_polynomial_coefficients,
)
from core.math.symbolic_polynomial_ranges import (
    closed_polynomial_bounds,
    rounded_wave_bounds,
    unit_square_bounds,
)
from core.math.symbolic_values import SYMBOLIC_FAILURES, require_expression, require_expressions

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sympy import Basic, Set, Symbol

__all__ = (
    "has_repeated_waves",
    "has_trigonometric_condition",
    "isolated_wave_zeros",
    "real_affine_phase",
    "trigonometric_limit",
)


def has_trigonometric_condition(value: Basic, symbol: Symbol) -> bool:
    return any(
        symbol in term.free_symbols
        for relation in value.atoms(Rel)
        for term in relation.atoms(sin, cos, tan)
    )


def has_repeated_waves(value: Expr, symbol: Symbol, target: Expr) -> bool:
    def regular_addend(term: Basic) -> bool:
        if not isinstance(term, sin | cos):
            return False
        if target.is_finite is True and real_affine_phase(term, symbol) is not None:
            return True
        power = _power_phase(term, symbol)
        return power is not None and (
            (target in (oo, -oo) and power.exp < 0) or (target.is_finite is True and power.exp > 0)
        )

    terms = value.args if isinstance(value, Add) else (value,)
    occurrences = (
        node
        for term in terms
        if not regular_addend(term)
        for node in preorder_traversal(term)
        if isinstance(node, sin | cos | tan) and symbol in node.free_symbols
    )
    return len(tuple(islice(occurrences, 2))) == 2


def real_affine_phase(wave: Expr, symbol: Symbol) -> tuple[Expr, Expr] | None:
    return _real_affine(require_expression(wave.args[0], position=1), symbol)


def _real_affine(expression: Expr, symbol: Symbol) -> tuple[Expr, Expr] | None:
    affine = affine_coefficients(expression, symbol)
    if affine is None:
        return None
    shift, speed = affine
    if shift.is_real is True and speed.is_real is True and speed.is_zero is False:
        return affine
    return None


def _power_phase(wave: Expr, symbol: Symbol) -> Pow | None:
    argument = require_expression(wave.args[0], position=1)
    shift, varying = argument.as_independent(symbol, as_Add=True)
    speed, coordinate = varying.as_independent(symbol, as_Add=False)
    if not isinstance(coordinate, Pow) or not isinstance(coordinate.exp, Integer):
        return None
    if (
        coordinate.exp != 0
        and shift.is_real is True
        and speed.is_real is True
        and speed.is_zero is False
        and _real_affine(coordinate.base, symbol) is not None
    ):
        return coordinate
    return None


def isolated_wave_zeros(expression: Expr, symbol: Symbol) -> bool:
    waves = [wave for wave in expression.atoms(sin, cos, tan) if symbol in wave.free_symbols]
    if len(waves) != 1 or (
        real_affine_phase(waves[0], symbol) is None and _power_phase(waves[0], symbol) is None
    ):
        return False
    if expression == waves[0]:
        return True
    height = Dummy("wave_height", real=True)
    polynomial = require_expression(
        replace_symbolic_nodes(expression, {waves[0]: height}), position=1
    )
    if polynomial.free_symbols - {height}:
        return False
    try:
        coefficients = sparse_polynomial_coefficients(polynomial, height)
    except ValueError:
        return False
    return any(
        value.is_finite is True and value.is_zero is False for value in coefficients.values()
    )


def _small_function_range(expression: Expr, symbol: Symbol, domain: Set) -> Expr | None:
    if len(tuple(islice(preorder_traversal(expression), 33))) > 32 or any(
        not isinstance(power.exp, Rational) or abs(power.exp) > 8 for power in expression.atoms(Pow)
    ):
        return None
    try:
        if continuous_domain(expression, symbol, domain) != domain:
            return None
        attained = function_range(expression, symbol, domain)
    except SYMBOLIC_FAILURES:
        return None
    if not isinstance(attained, Interval):
        return None
    low, high = require_expressions(attained.args[:2])
    return AccumBounds(low, high)


def _harmonic_bounds(
    expression: Expr, waves: Sequence[Expr], phases: Sequence[tuple[Expr, Expr]]
) -> Expr | None:
    if (
        len(waves) > 3
        or not all(wave.func == waves[0].func for wave in waves)
        or isinstance(waves[0], tan)
        or any(shift != 0 for shift, _speed in phases)
    ):
        return None
    ratios: list[Rational] = []
    for _shift, speed in phases:
        ratio = speed / phases[0][1]
        if not isinstance(ratio, Rational) or max(abs(ratio.p), ratio.q) > 8:
            return None
        ratios.append(ratio)
    denominator = exact_least_common_multiple(ratio.q for ratio in ratios)
    height = Dummy("wave_height", real=True)
    replacements: dict[Basic, Basic] = {}
    for wave, ratio in zip(waves, ratios, strict=True):
        harmonic = ratio.p * (denominator // ratio.q)
        if abs(harmonic) > 8:
            return None
        polynomial = chebyshevt(abs(harmonic), height)
        if isinstance(wave, sin):
            if harmonic % 2 == 0:
                return None
            if harmonic % 4 == 3:
                polynomial = -polynomial
        replacements[wave] = polynomial
    reduced = require_expression(replace_symbolic_nodes(expression, replacements), position=1)
    bounds = closed_polynomial_bounds(reduced, height, Integer(-1), Integer(1))
    return None if bounds is None else AccumBounds(*bounds)


def _phase_degree(wave: Expr, symbol: Symbol) -> int:
    try:
        argument = require_expression(wave.args[0], position=1)
        coefficients = sparse_polynomial_coefficients(argument, symbol)
    except ValueError:
        return 0
    if any(value.is_real is not True for value in coefficients.values()):
        return 0
    return max(coefficients, default=0)


def trigonometric_limit(expression: Expr, symbol: Symbol, target: Expr, side: str) -> Expr | None:
    waves = [wave for wave in expression.atoms(sin, cos, tan) if symbol in wave.free_symbols]
    if not waves or expression.free_symbols != {symbol}:
        return None
    pending = Limit(expression, symbol, target, side)
    heights = [Dummy("wave_height", real=True) for _wave in waves]
    replacements: dict[Basic, Basic] = dict(zip(waves, heights, strict=True))
    transformed = require_expression(replace_symbolic_nodes(expression, replacements), position=1)
    if symbol in transformed.free_symbols:
        return None
    if target in (oo, -oo) and len(waves) == 2 and not expression.has(tan):
        first, second = (_phase_degree(wave, symbol) for wave in waves)
        if first > 0 and second > 0 and first != second:
            return unit_square_bounds(transformed, heights[0], heights[1])
    coordinate = _power_phase(waves[0], symbol)
    if coordinate is not None:
        if not (
            (target == 0 and coordinate.base == symbol and coordinate.exp < 0)
            or (target in (oo, -oo) and coordinate.exp > 0)
        ):
            return None
        axis = Dummy("phase", real=True)
        expression = require_expression(
            replace_symbolic_nodes(expression, {coordinate: axis}), position=1
        )
        if expression.free_symbols != {axis}:
            return None
        symbol = axis
        waves = [wave for wave in expression.atoms(sin, cos, tan) if symbol in wave.free_symbols]
    elif target not in (oo, -oo):
        return None
    phases = [phase for wave in waves if (phase := real_affine_phase(wave, symbol)) is not None]
    if not phases or len(phases) != len(waves):
        return None
    if len(waves) > 1:
        speeds = [speed for _shift, speed in phases]
        if not all(isinstance(speed / speeds[0], Rational) for speed in speeds):
            if (
                len(waves) == 2
                and not expression.has(tan)
                and (speeds[1] / speeds[0]).is_irrational is True
            ):
                return unit_square_bounds(transformed, heights[0], heights[1])
            return None
        attained = _harmonic_bounds(expression, waves, phases)
        if attained is not None:
            return attained
        if len(waves) <= 3 and not expression.has(tan) and transformed.is_real is True:
            try:
                if any(
                    max(sparse_polynomial_coefficients(transformed, variable), default=0) > 4
                    for variable in heights
                ):
                    return pending
                period = periodicity(expression, symbol)
                if period is not None and all(
                    abs(period * speed / (2 * pi)) <= 4 for speed in speeds
                ):
                    attained = _small_function_range(
                        expression, symbol, Interval(Integer(0), period)
                    )
                    if attained is not None:
                        return attained
            except SYMBOLIC_FAILURES:
                return pending
        return pending
    height = heights[0]
    if isinstance(waves[0], tan):
        linear = affine_coefficients(transformed, height)
        if (
            linear is not None
            and all(term.is_real is True for term in linear)
            and linear[1].is_zero is False
        ):
            return AccumBounds(-oo, oo)
        bounded = _small_function_range(transformed, height, S.Reals)
        return pending if bounded is None else bounded
    if not isinstance(transformed, floor | ceiling) and transformed.has(floor, ceiling):
        rounded_bounds = rounded_wave_bounds(transformed, height)
        if rounded_bounds is not None:
            return rounded_bounds
    operand = transformed
    if isinstance(transformed, Abs | floor | ceiling | exp):
        operand = require_expression(transformed.args[0], position=1)
    bounds = closed_polynomial_bounds(operand, height, Integer(-1), Integer(1))
    if bounds is None:
        bounded = _small_function_range(transformed, height, Interval(Integer(-1), Integer(1)))
        return pending if bounded is None else bounded
    low, high = bounds
    if isinstance(transformed, Abs):
        low, high = (
            Integer(0) if (low <= 0 <= high) else Min(abs(low), abs(high)),
            Max(abs(low), abs(high)),
        )
    elif isinstance(transformed, floor):
        low, high = floor(low), floor(high)
    elif isinstance(transformed, ceiling):
        low, high = ceiling(low), ceiling(high)
    elif isinstance(transformed, exp):
        low, high = exp(low), exp(high)
    return AccumBounds(low, high)
