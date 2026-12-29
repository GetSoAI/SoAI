"""SoAI - Certified primitives and real intervals for principal tangent compositions [backend/core/math/symbolic_integral_compositions.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sympy import (
    Add,
    Dummy,
    Expr,
    Float,
    Integer,
    Integral,
    Interval,
    Mul,
    Pow,
    Rational,
    Tuple,
    atan,
    cancel,
    diff,
    floor,
    nan,
    pi,
    summation,
    tan,
)
from sympy.calculus.util import continuous_domain

from core.math.expression_limits import MAX_STATEMENT_NODES
from core.math.symbolic_bindings import substitute_symbols, transform_deferred
from core.math.symbolic_expansion_admission import admit_dense_polynomial, admit_symbolic_expansion
from core.math.symbolic_integer_budget import replace_symbolic_nodes
from core.math.symbolic_native_admission import ensure_symbolic_value_within_budget
from core.math.symbolic_piecewise_forms import is_real_valued
from core.math.symbolic_polynomial_coefficients import (
    affine_coefficients,
    sparse_polynomial_coefficients,
)
from core.math.symbolic_precision import bounded_float_rational, bounded_float_replacements
from core.math.symbolic_values import (
    SYMBOLIC_FAILURES,
    UNEVALUATED_SYMBOLIC_TYPES,
    require_expression,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from sympy import Basic, Symbol

    type IntegrationLimits = Symbol | tuple[Symbol, Expr, Expr]
    type Integration = Callable[[Expr, IntegrationLimits], Expr]

__all__ = ("integrate_principal_compositions",)

_MAX_INTERVALS = 16


@dataclass(frozen=True, slots=True)
class _PrincipalPhase:
    wave: Expr
    shift: Expr
    speed: Expr


def integrate_principal_compositions(
    value: Expr, limits: IntegrationLimits, *, evaluate: Integration
) -> Expr | None:
    symbol = limits[0] if isinstance(limits, tuple) else limits
    if value.has(*UNEVALUATED_SYMBOLIC_TYPES):
        return None
    waves = [
        wave
        for wave in value.atoms(atan)
        if _tangent_phase(wave) is not None and symbol in wave.free_symbols
    ]
    if not waves:
        return None
    original = Integral(value, limits)
    bounds = limits[1:] if isinstance(limits, tuple) else ()
    compact = tuple(
        number
        for part in (value, *bounds)
        for number in part.atoms(Float)
        if bounded_float_rational(number) is None
    )
    if compact:
        constant, varying = value.as_independent(symbol, as_Add=False)
        if constant.is_finite is True and set(compact) <= constant.atoms(Float):
            integrated = integrate_principal_compositions(varying, limits, evaluate=evaluate)
            if integrated is not None:
                return require_expression(
                    replace_symbolic_nodes(Mul(constant, integrated, evaluate=False), {}),
                    position=1,
                )

        def masked_integral(packed: Basic) -> Expr:
            expression = require_expression(packed.args[0], position=1)
            boundary = (
                (
                    symbol,
                    require_expression(packed.args[1], position=1),
                    require_expression(packed.args[2], position=1),
                )
                if isinstance(limits, tuple)
                else symbol
            )
            result = integrate_principal_compositions(expression, boundary, evaluate=evaluate)
            return Integral(expression, boundary) if result is None else result

        return require_expression(
            transform_deferred(Tuple(value, *bounds), masked_integral, opaque_values=compact),
            position=1,
        )
    value = require_expression(
        replace_symbolic_nodes(value, bounded_float_replacements(value)), position=1
    )
    if isinstance(limits, tuple):
        rational_bounds = [
            require_expression(
                replace_symbolic_nodes(bound, bounded_float_replacements(bound)), position=1
            )
            for bound in limits[1:]
        ]
        limits = (symbol, rational_bounds[0], rational_bounds[1])
    waves = [
        wave
        for wave in value.atoms(atan)
        if _tangent_phase(wave) is not None and symbol in wave.free_symbols
    ]
    phases: list[_PrincipalPhase] = []
    for wave in waves:
        argument = _tangent_phase(wave)
        affine = None if argument is None else affine_coefficients(argument, symbol)
        if affine is None:
            return original
        shift, speed = affine
        if speed.is_zero is not False or any(part.is_finite is not True for part in affine):
            return original
        phases.append(_PrincipalPhase(wave, shift, speed))
    if isinstance(limits, tuple) and not all(
        part.is_extended_real is True
        for part in (
            *limits[1:],
            *(part for phase in phases for part in (phase.shift, phase.speed)),
        )
    ):
        return None
    if len(phases) == 1:
        result = _phase_primitive(value, limits, phases[0], evaluate=evaluate)
        if result is not None:
            return result
    if isinstance(limits, tuple):
        result = _split_real_interval(value, *limits, phases, evaluate=evaluate)
        if result is not None:
            return result
    return original


def _tangent_phase(wave: Expr) -> Expr | None:
    argument = require_expression(wave.args[0], position=1)
    factor, tangent = argument.as_coeff_Mul()
    if not isinstance(tangent, tan):
        return None
    argument = require_expression(tangent.args[0], position=1)
    if (factor - 1).is_zero is True:
        return argument
    return -argument if (factor + 1).is_zero is True else None


def _phase_primitive(
    value: Expr, limits: IntegrationLimits, phase: _PrincipalPhase, *, evaluate: Integration
) -> Expr | None:
    symbol = limits[0] if isinstance(limits, tuple) else limits
    height: Symbol = Dummy("principal_phase")
    cycle: Symbol = Dummy("phase_cycle", integer=True)
    body = require_expression(replace_symbolic_nodes(value, {phase.wave: height}), position=1)
    periodic = symbol not in body.free_symbols
    body = require_expression(
        substitute_symbols(body, {symbol: (height + pi * cycle - phase.shift) / phase.speed}),
        position=1,
    )
    try:
        coefficients = sparse_polynomial_coefficients(body, height)
    except ValueError:
        if isinstance(limits, tuple) and not periodic:
            return None
        primitive = evaluate(body, height)
        if primitive.has(*UNEVALUATED_SYMBOLIC_TYPES):
            return None
        residual = diff(primitive, height) - body
        admit_symbolic_expansion(residual)
        admit_dense_polynomial(residual)
        if cancel(residual) != 0:
            return None
        if isinstance(limits, tuple):
            interval = Interval(-pi / 2, pi / 2)
            try:
                if continuous_domain(primitive, height, interval) != interval:
                    return None
            except SYMBOLIC_FAILURES:
                return None
    else:
        primitive = Add(
            *(
                coefficient * Pow(height, Integer(degree + 1), evaluate=False) / (degree + 1)
                for degree, coefficient in coefficients.items()
            )
        )
        primitive = require_expression(replace_symbolic_nodes(primitive, {}), position=1)
    if not isinstance(limits, tuple):
        return (
            require_expression(
                substitute_symbols(
                    primitive,
                    {
                        height: phase.wave,
                        cycle: (phase.speed * symbol + phase.shift - phase.wave) / pi,
                    },
                    simultaneous=True,
                ),
                position=1,
            )
            / phase.speed
        )
    low, high = limits[1:]
    if not all(part.is_extended_real is True for part in (phase.shift, phase.speed, low, high)):
        return None
    endpoints: list[dict[Basic, Basic]] = []
    if all(endpoint.is_finite is True for endpoint in (low, high)):
        for endpoint in (low, high):
            angle = phase.speed * endpoint + phase.shift
            cycles = floor(angle / pi + Rational(1, 2))
            endpoints.append({cycle: cycles, height: angle - pi * cycles})
        if endpoints[0][cycle] == endpoints[1][cycle]:
            first, last = (
                require_expression(
                    substitute_symbols(primitive, point, simultaneous=True), position=1
                )
                for point in endpoints
            )
            result = (last - first) / phase.speed
            ensure_symbolic_value_within_budget(result)
            return result
    origin = require_expression(substitute_symbols(primitive, {height: -pi / 2}), position=1)
    area = require_expression(substitute_symbols(primitive, {height: pi / 2}), position=1) - origin
    if low.is_infinite is True or high.is_infinite is True:
        if not periodic or area.is_real is not True or not is_real_valued(body, height):
            return Integral(value, limits)
        if area.is_zero is True:
            return Integer(0) if body.is_zero is True else nan
        if area.is_positive is True or area.is_negative is True:
            orientation = 1 if area.is_positive is True else -1
            return orientation * (high - low)
        return Integral(value, limits)
    accumulated = _cycle_primitive(area, cycle)
    if accumulated is None:
        return None
    complete = accumulated + primitive - origin
    values: list[Expr] = []
    for point in endpoints:
        values.append(
            require_expression(
                substitute_symbols(complete, point, simultaneous=True),
                position=1,
            )
        )
    if not values:
        return Integral(value, limits)
    result = (values[1] - values[0]) / phase.speed
    ensure_symbolic_value_within_budget(result)
    return result


def _cycle_primitive(area: Expr, cycle: Symbol) -> Expr | None:
    if cycle not in area.free_symbols:
        return cycle * area
    try:
        coefficients = sparse_polynomial_coefficients(area, cycle)
    except ValueError:
        return None
    if max(coefficients, default=0) > MAX_STATEMENT_NODES:
        return None
    index = Dummy("completed_cycle", integer=True)
    summand = require_expression(substitute_symbols(area, {cycle: index}), position=1)
    primitive = summation(summand, (index, Integer(0), cycle - 1))
    if not isinstance(primitive, Expr) or primitive.has(*UNEVALUATED_SYMBOLIC_TYPES):
        return None
    ensure_symbolic_value_within_budget(primitive)
    next_value = require_expression(substitute_symbols(primitive, {cycle: cycle + 1}), position=1)
    if sparse_polynomial_coefficients(next_value - primitive - area, cycle):
        return None
    if substitute_symbols(primitive, {cycle: Integer(0)}) != 0:
        return None
    return primitive


def _split_real_interval(
    value: Expr,
    symbol: Symbol,
    low: Expr,
    high: Expr,
    phases: list[_PrincipalPhase],
    *,
    evaluate: Integration,
) -> Expr | None:
    if not all(
        part.is_real is True and part.is_finite is True
        for part in (low, high, *(part for phase in phases for part in (phase.shift, phase.speed)))
    ):
        return None
    increasing = (high - low).is_positive
    if increasing is None:
        return None
    start, end = (low, high) if increasing else (high, low)
    points = {start, end}
    for phase in phases:
        lower_cycle = floor((phase.speed * start + phase.shift) / pi + Rational(1, 2))
        upper_cycle = floor((phase.speed * end + phase.shift) / pi + Rational(1, 2))
        if not isinstance(lower_cycle, Integer) or not isinstance(upper_cycle, Integer):
            return None
        if abs(upper_cycle - lower_cycle) >= _MAX_INTERVALS:
            return None
        for index in range(
            min(int(lower_cycle), int(upper_cycle)), max(int(lower_cycle), int(upper_cycle)) + 1
        ):
            point = (pi * (index + Rational(1, 2)) - phase.shift) / phase.speed
            if (point - start).is_positive is True and (end - point).is_positive is True:
                points.add(point)
        if len(points) > _MAX_INTERVALS + 1:
            return None
    try:
        ordered = sorted(points)
    except SYMBOLIC_FAILURES:
        return None
    pieces: list[Expr] = []
    for first, last in zip(ordered, ordered[1:], strict=False):
        middle = (first + last) / 2
        replacements: dict[Basic, Basic] = {}
        for phase in phases:
            cycle = floor((phase.speed * middle + phase.shift) / pi + Rational(1, 2))
            if not isinstance(cycle, Integer):
                return None
            replacements[phase.wave] = phase.speed * symbol + phase.shift - pi * cycle
        branch = require_expression(replace_symbolic_nodes(value, replacements), position=1)
        pieces.append(evaluate(branch, (symbol, first, last)))
    return Add(*pieces) if increasing else -Add(*pieces)
