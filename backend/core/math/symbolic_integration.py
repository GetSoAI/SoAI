"""SoAI - Complete native integration after elementary algorithm attempts [backend/core/math/symbolic_integration.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    Add,
    Contains,
    Dummy,
    Integer,
    Integral,
    Interval,
    Le,
    Mod,
    Mul,
    Ne,
    Piecewise,
    Pow,
    cos,
    exp,
    floor,
    integrate,
    oo,
    pi,
    sin,
    true,
)
from sympy.logic.boolalg import And, Not

from core.math.symbolic_bindings import substitute_symbols, transform_deferred
from core.math.symbolic_complex_admission import complex_numeric_constants
from core.math.symbolic_function_endpoints import retained_function_compositions
from core.math.symbolic_integer_budget import (
    prepare_symbolic_transformation,
    replace_symbolic_nodes,
)
from core.math.symbolic_integral_compositions import integrate_principal_compositions
from core.math.symbolic_parameter_specialization import parameter_poles
from core.math.symbolic_periodic import has_trigonometric_condition, real_affine_phase
from core.math.symbolic_polynomial_coefficients import affine_coefficients
from core.math.symbolic_undefined import finite_complex_condition
from core.math.symbolic_values import SYMBOLIC_FAILURES, require_expression

if TYPE_CHECKING:
    from sympy import Basic, Expr, Symbol

__all__ = ("integrate_expression", "periodic_branch_integral")


def integrate_expression(value: Expr, limits: Symbol | tuple[Symbol, Expr, Expr]) -> Expr:
    composed = integrate_principal_compositions(value, limits, evaluate=_integrate_native)
    if composed is not None:
        return composed
    periodic = periodic_branch_integral(value, limits)
    if periodic is not None:
        return periodic
    if constants := complex_numeric_constants(value):
        return require_expression(
            transform_deferred(
                value,
                lambda masked: _integrate_native(require_expression(masked, position=1), limits),
                opaque_values=constants,
            ),
            position=1,
        )
    return _integrate_native(value, limits)


def _integrate_native(value: Expr, limits: Symbol | tuple[Symbol, Expr, Expr]) -> Expr:
    coordinate = limits[0] if isinstance(limits, tuple) else limits
    if constants := retained_function_compositions(value, independent_of=coordinate):
        return require_expression(
            transform_deferred(
                value,
                lambda masked: _integrate_native(require_expression(masked, position=1), limits),
                opaque_values=constants,
                mask_pending=False,
            ),
            position=1,
        )
    if coordinate in value.free_symbols or (
        isinstance(limits, tuple) and all(bound.is_comparable for bound in limits[1:])
    ):
        value = require_expression(prepare_symbolic_transformation(value), position=1)
    parameters = value.free_symbols - {coordinate}
    if isinstance(limits, tuple):
        parameters |= limits[1].free_symbols | limits[2].free_symbols
        parameterized = _parameter_definite_integral(value, limits) if parameters else None
        if parameterized is not None:
            return parameterized
    if parameters or value.is_rational_function(coordinate):
        return integrate(value, limits)
    translated = _translated_exponential_integral(value, limits)
    if translated is not None:
        return translated
    try:
        result = integrate(value, limits, heurisch=False, meijerg=False)
    except SYMBOLIC_FAILURES:
        return integrate(value, limits)
    return integrate(value, limits) if result.has(Integral) else result


def _parameter_definite_integral(value: Expr, limits: tuple[Symbol, Expr, Expr]) -> Expr | None:
    coordinate, low, high = limits
    powers = [
        power
        for power in value.atoms(Pow)
        if power.base.free_symbols
        and coordinate not in power.base.free_symbols
        and coordinate in power.exp.free_symbols
    ]
    exponentials = [
        term
        for term in value.atoms(exp)
        if coordinate in term.free_symbols and term.free_symbols - {coordinate}
    ]
    if not powers and not exponentials:
        return None
    original = Integral(value, limits)
    if all(bound.is_finite is not False for bound in (low, high)) and _exponential_polynomial(
        value, coordinate
    ):
        primitive = integrate(value, coordinate)
        if not primitive.has(Integral):
            above = require_expression(
                substitute_symbols(primitive, {coordinate: high}), position=1
            )
            below = require_expression(substitute_symbols(primitive, {coordinate: low}), position=1)
            result = above - below
            parameters = (value.free_symbols | low.free_symbols | high.free_symbols) - {coordinate}
            regular = And(
                finite_complex_condition(low),
                finite_complex_condition(high),
                *(finite_complex_condition(parameter) for parameter in parameters),
                Not(parameter_poles(result, parameters)),
                *(
                    And(finite_complex_condition(power.base), Ne(power.base, Integer(0)))
                    for power in powers
                ),
            )
            return Piecewise((result, regular), (original, true))
    if powers:
        regular = And(
            *(
                And(Contains(power.base, Interval(Integer(0), oo)), Ne(power.base, Integer(0)))
                for power in powers
            )
        )
        return Piecewise((integrate(value, limits), regular), (original, true))
    return None


def _exponential_polynomial(value: Expr, coordinate: Symbol) -> bool:
    if coordinate not in value.free_symbols or value.is_polynomial(coordinate):
        return True
    if isinstance(value, Add | Mul):
        return all(
            _exponential_polynomial(require_expression(argument, position=1), coordinate)
            for argument in value.args
        )
    if isinstance(value, Pow):
        if coordinate not in value.base.free_symbols:
            return value.exp.is_polynomial(coordinate)
        return (
            isinstance(value.exp, Integer)
            and value.exp.is_nonnegative is True
            and _exponential_polynomial(value.base, coordinate)
        )
    return isinstance(value, exp) and require_expression(value.args[0], position=1).is_polynomial(
        coordinate
    )


def _translated_exponential_integral(
    value: Expr, limits: Symbol | tuple[Symbol, Expr, Expr]
) -> Expr | None:
    coordinate = limits[0] if isinstance(limits, tuple) else limits
    exponentials = [term for term in value.atoms(exp) if coordinate in term.free_symbols]
    if len(exponentials) != 1:
        return None
    exponential = exponentials[0]
    offset = require_expression(exponential.args[0], position=1) - coordinate
    if (
        offset.is_zero is not False
        or offset.free_symbols
        or offset.is_real is not True
        or offset.is_finite is not True
    ):
        return None
    shifted = (
        Dummy(coordinate.name, real=True) if coordinate.is_real is True else Dummy(coordinate.name)
    )
    replacement: dict[Basic, Basic] = {exponential: exp(shifted)}
    transformed = require_expression(substitute_symbols(value, replacement), position=1)
    if coordinate in transformed.free_symbols:
        return None
    shifted_limits = (
        (shifted, limits[1] + offset, limits[2] + offset) if isinstance(limits, tuple) else shifted
    )
    try:
        result = integrate_expression(transformed, shifted_limits)
    except SYMBOLIC_FAILURES:
        return None
    if result.has(Integral):
        return None
    original_coordinate: dict[Symbol, Expr] = {shifted: coordinate + offset}
    return require_expression(substitute_symbols(result, original_coordinate), position=1)


def periodic_branch_integral(
    value: Expr, limits: Symbol | tuple[Symbol, Expr, Expr], *, original: Integral | None = None
) -> Expr | None:
    symbol = limits[0] if isinstance(limits, tuple) else limits
    if not value.has(Piecewise) or not has_trigonometric_condition(value, symbol):
        return None
    if isinstance(limits, tuple):
        evaluated = _half_period_integral(value, *limits)
        if evaluated is not None:
            return evaluated
    return original if original is not None else Integral(value, limits)


def _half_period_integral(value: Expr, symbol: Symbol, low: Expr, high: Expr) -> Expr | None:
    waves = [wave for wave in value.atoms(sin, cos) if symbol in wave.free_symbols]
    if len(waves) != 1 or not all(endpoint.is_extended_real is True for endpoint in (low, high)):
        return None
    wave = waves[0]
    affine = real_affine_phase(wave, symbol)
    if affine is None:
        return None
    shift, speed = affine
    if isinstance(wave, cos):
        shift += pi / 2
    height = Dummy("wave", positive=True)

    def half_wave(sign: Integer) -> tuple[Expr, Expr] | None:
        branch = require_expression(
            replace_symbolic_nodes(value, {wave: sign * height}), position=1
        )
        if branch.free_symbols - {height} or branch.has(Piecewise):
            return None
        terms = affine_coefficients(branch, height)
        if terms is None or any(term.is_finite is not True for term in terms):
            return None
        constant, slope = terms
        return constant, sign * slope

    positive, negative = half_wave(Integer(1)), half_wave(Integer(-1))
    if positive is None or negative is None:
        return None
    if all(term.is_zero for term in (*positive, *negative)):
        return Integer(0)
    above, rising = positive
    below, falling = negative
    area = pi * (above + below) + 2 * (rising - falling)

    def primitive(endpoint: Expr) -> Expr | None:
        angle = speed * endpoint + shift
        if angle in (oo, -oo):
            if area.is_positive is True:
                return angle
            if area.is_negative is True:
                return -angle
            return None
        cycles = floor(angle / (2 * pi))
        remainder = Mod(angle, 2 * pi)
        first = above * remainder + rising * (1 - cos(remainder))
        last = above * pi + 2 * rising + below * (remainder - pi) - falling * (1 + cos(remainder))
        return cycles * area + Piecewise((first, Le(remainder, pi)), (last, true))

    start, end = primitive(low), primitive(high)
    return None if start is None or end is None else (end - start) / speed
