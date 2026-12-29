"""SoAI - Poles that a definite integral crosses for some parameter values [backend/core/math/symbolic_poles.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    Abs,
    Dummy,
    Expr,
    Float,
    Integer,
    Ne,
    atan,
    atan2,
    atanh,
    false,
    fraction,
    limit,
    log,
    oo,
    together,
)
from sympy.logic.boolalg import And, Boolean, Or

from core.math.symbolic_complex_admission import admitted_complex_components
from core.math.symbolic_complex_expansion import ComplexDecompositionLimit
from core.math.symbolic_domain import region_condition
from core.math.symbolic_factors import zero_factors
from core.math.symbolic_piecewise_forms import real_piecewise
from core.math.symbolic_polynomial_roots import polynomial_roots
from core.math.symbolic_regions import near_condition
from core.math.symbolic_spans import infinite_axis, span_contains
from core.math.symbolic_undefined import condition_at
from core.math.symbolic_values import SYMBOLIC_FAILURES, require_expression

if TYPE_CHECKING:
    from sympy import Symbol

    from core.math.symbolic_values import DomainRestriction

__all__ = ("crossed_poles",)

_UNLOCATED_POLE_MESSAGE = "the integral may cross a point where the integrand is undefined, at a position that depends on the parameters; substitute values for the parameters first"
_UNDECIDED_CONVERGENCE_MESSAGE = "convergence at a parameter-dependent singularity could not be determined; substitute values for the parameters or split the interval at the singularity"


def crossed_poles(
    restriction: DomainRestriction, symbol: Symbol, integrand: Expr, low: Expr, high: Expr
) -> Boolean:
    zero = restriction.zero
    nonempty = Ne(low, high)
    if (
        nonempty == false
        or region_condition(zero) is not None
        or (
            isinstance(restriction.term, atan2)
            and any(coordinate in (oo, -oo) for coordinate in restriction.term.args)
        )
        or not ((zero.free_symbols | low.free_symbols | high.free_symbols) - {symbol})
    ):
        return false
    numerator, _denominator = fraction(together(zero))
    roots: list[Expr] = []
    for factor in zero_factors(numerator):
        if symbol not in factor.free_symbols:
            continue
        found = (
            polynomial_roots(factor, symbol, real_only=False)
            if factor.is_polynomial(symbol)
            else None
        )
        if found is None:
            raise ValueError(_UNLOCATED_POLE_MESSAGE)
        roots.extend(found)
    path_direction = high - low
    axis = infinite_axis(low, high)
    if axis is not None:
        path_direction = axis
    elif path_direction.is_extended_real is True:
        path_direction = Integer(1)
    direction = (
        path_direction if path_direction.is_number else Dummy("direction", finite=True, zero=False)
    )
    step = Dummy("step", positive=True)
    crossings: list[Boolean] = []
    for point in roots:
        reached = And(
            condition_at(restriction.condition, {symbol: point}),
            span_contains(point, low, high),
        )
        if reached == false:
            continue
        point_crossings: list[Boolean] = []
        for side in (1, -1):
            approached = And(
                reached,
                near_condition(
                    span_contains(point + side * path_direction * step, low, high, strict=True),
                    step,
                    Integer(0),
                    "+",
                ),
            )
            if approached != false and not _integrable(integrand, symbol, point, side * direction):
                point_crossings.append(approached)
        crossings.extend([reached] if len(point_crossings) == 2 else point_crossings)
    return Or(*crossings)


def _integrable(function: Expr, symbol: Symbol, point: Expr, direction: Expr) -> bool:
    if _rational_pole(function, symbol, point, direction):
        return False
    step = Dummy("step", positive=True)
    try:
        function = require_expression(
            function.xreplace(
                {inverse: inverse.rewrite(log) for inverse in function.atoms(atan, atanh)}
            ),
            position=1,
        )
        shifted = require_expression(function.subs(symbol, point + direction * step), position=1)
        shifted = real_piecewise(shifted, step)
        magnitude = Abs(shifted)
        if limit(magnitude, step, Integer(0), "+").is_finite is True:
            return True
        order = limit(log(magnitude) / log(step), step, Integer(0), "+")
        if (order + 1).is_extended_positive is True or shifted == 0:
            return True
        if (order + 1).is_extended_negative is True or order == -1:
            if (order + 1).is_extended_negative is True and shifted.free_symbols <= {step}:
                phase = limit(shifted / magnitude, step, Integer(0), "+")
                if phase.is_finite is True and phase.is_zero is False:
                    return False
            leading = limit(step ** (-order) * shifted, step, Integer(0), "+")
            if leading.is_finite is True and leading.is_zero is False:
                return False
            if order == -1:
                logarithmic_order = limit(
                    log(step * Abs(shifted)) / log(-log(step)), step, Integer(0), "+"
                )
                if (logarithmic_order + 1).is_extended_negative is True:
                    return True
        raise ValueError(_UNDECIDED_CONVERGENCE_MESSAGE)
    except SYMBOLIC_FAILURES as exception:
        raise ValueError(_UNDECIDED_CONVERGENCE_MESSAGE) from exception


def _rational_pole(function: Expr, symbol: Symbol, point: Expr, direction: Expr) -> bool:
    if (
        point.is_finite is not True
        or direction.is_finite is not True
        or direction.is_zero is not False
        or not function.is_rational_function(symbol)
    ):
        return False
    if any(value.has(Float) for value in (function, point, direction)):
        return False
    try:
        numerator, denominator = fraction(together(function))
        coefficient = require_expression(numerator.subs(symbol, point), position=1)
        if coefficient.is_finite is not True or coefficient.is_zero is not False:
            return False
        zero = require_expression(denominator.subs(symbol, point), position=1)
        if zero.is_zero is not None:
            return zero.is_zero
        real, imaginary = admitted_complex_components(zero)
        return real.is_zero is True and imaginary.is_zero is True
    except (*SYMBOLIC_FAILURES, ComplexDecompositionLimit):
        return False
