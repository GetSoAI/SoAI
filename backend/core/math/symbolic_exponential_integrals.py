"""SoAI - Certified branches and decay endpoints of exponential integrals [backend/core/math/symbolic_exponential_integrals.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    Dummy,
    Ei,
    Eq,
    Expr,
    Gt,
    I,
    Integer,
    Lt,
    Mul,
    expint,
    nan,
    oo,
    pi,
    true,
    unpolarify,
    zoo,
)

from core.math.symbolic_bindings import transform_deferred
from core.math.symbolic_complex_admission import admitted_complex_components
from core.math.symbolic_integer_budget import replace_symbolic_nodes
from core.math.symbolic_values import require_expression

if TYPE_CHECKING:
    from collections.abc import Callable

    from sympy import Basic
    from sympy.logic.boolalg import Boolean

__all__ = (
    "exponential_component_difference",
    "exponential_integral_arguments",
    "exponential_integral_components",
    "exponential_integral_rotation",
    "normalize_exponential_integral",
    "resolve_exponential_integral_constants",
)


def exponential_integral_arguments(value: Ei | expint) -> tuple[Expr, Expr]:
    argument = require_expression(value.args[-1], position=1)
    return argument, require_expression(unpolarify(argument), position=1)


def normalize_exponential_integral(
    value: Ei | expint,
    *,
    local: Callable[[Expr], Expr],
    reached: Callable[[Boolean], Boolean],
) -> Expr:
    argument, principal = exponential_integral_arguments(value)
    if isinstance(value, expint) and (value.args[0] != Integer(1) or argument != principal):
        return value
    real, imaginary = admitted_complex_components(local(principal))
    on_axis = reached(Eq(imaginary, Integer(0))) == true
    if isinstance(value, expint):
        return -Ei(-principal) if on_axis and reached(Gt(real, Integer(0))) == true else value
    if on_axis:
        correction = _real_ei_correction(argument, principal, real, reached=reached)
        return value if argument == principal or correction is None else Ei(principal) + correction
    if argument != principal or reached(Lt(real, Integer(0))) != true:
        return value
    if reached(Gt(imaginary, Integer(0))) == true:
        return -expint(Integer(1), -principal) + I * pi
    if reached(Lt(imaginary, Integer(0))) == true:
        return -expint(Integer(1), -principal) - I * pi
    return value


def _real_ei_correction(
    argument: Expr,
    principal: Expr,
    real: Expr,
    *,
    reached: Callable[[Boolean], Boolean] | None = None,
) -> Expr | None:
    if argument == principal:
        return Integer(0)
    residue, rotations = argument.extract_branch_factor(allow_half=True)
    if 2 * rotations != 1 or residue != -principal:
        return None
    if real.is_extended_negative is True:
        return I * pi
    if real.is_extended_positive is True:
        return Integer(0)
    if reached is not None:
        if reached(Lt(real, Integer(0))) == true:
            return I * pi
        if reached(Gt(real, Integer(0))) == true:
            return Integer(0)
    return None


def exponential_integral_components(value: Expr) -> tuple[Expr, Expr]:
    masks: dict[Basic, Basic] = {}
    restore: dict[Basic, Basic] = {}
    for integral in value.atoms(Ei):
        argument, principal = exponential_integral_arguments(integral)
        if principal.is_real is not True:
            continue
        correction = _real_ei_correction(argument, principal, principal)
        if correction is None:
            continue
        marker = Dummy("real_exponential_integral", real=True)
        masks[integral] = marker + correction
        restore[marker] = Ei(principal)
    masked = require_expression(replace_symbolic_nodes(value, masks), position=1)
    real, imaginary = admitted_complex_components(masked)
    return (
        require_expression(replace_symbolic_nodes(real, restore), position=1),
        require_expression(replace_symbolic_nodes(imaginary, restore), position=1),
    )


def exponential_integral_rotation(
    primitive: Mul, symbol: Basic, difference_of: Callable[[Expr], Expr]
) -> Expr | None:
    factor, varying = primitive.as_independent(symbol, as_Add=False)
    if not (
        isinstance(varying, Ei | expint) and factor.is_finite is True and factor.is_real is False
    ):
        return None
    difference = difference_of(varying)
    if difference not in (oo, -oo):
        return factor * difference
    real, imaginary = admitted_complex_components(factor)
    return (Integer(0) if real.is_zero is True else real * difference) + I * (
        imaginary * difference
    )


def exponential_component_difference(below: Expr, above: Expr) -> Expr:
    if above in (oo, -oo) and below.is_infinite is not True:
        divergent, endpoint, orientation = above, below, -1
    elif below in (oo, -oo) and above.is_infinite is not True:
        divergent, endpoint, orientation = below, above, 1
    else:
        return below - above
    replacements: dict[Basic, Basic] = {}
    for integral in endpoint.atoms(Ei):
        argument, principal = exponential_integral_arguments(integral)
        if argument == principal and principal.is_real is True and principal.is_zero is False:
            replacements[integral] = Dummy("finite_exponential_integral", real=True)
    finite = require_expression(replace_symbolic_nodes(endpoint, replacements), position=1)
    if finite.is_finite is not True:
        return below - above
    result = divergent - finite
    return (
        require_expression(
            replace_symbolic_nodes(
                result, {marker: original for original, marker in replacements.items()}
            ),
            position=1,
        )
        * orientation
    )


def resolve_exponential_integral_constants(value: Expr) -> Expr:
    if not value.has(Ei, expint):
        return value
    return require_expression(transform_deferred(value, _constant_branches), position=1)


def _constant_branches(value: Basic) -> Basic:
    replacements: dict[Basic, Basic] = {}
    integrals: set[Ei | expint] = value.atoms(Ei, expint)
    for integral in integrals:
        argument, principal = exponential_integral_arguments(integral)
        if argument.free_symbols:
            continue
        if isinstance(integral, Ei):
            if argument != principal and principal.is_extended_real is True:
                correction = _real_ei_correction(argument, principal, principal)
                if correction is not None:
                    replacements[integral] = Ei(principal) + correction
            continue
        if integral.args[0] != Integer(1) or argument != principal:
            continue
        real, imaginary = admitted_complex_components(argument)
        if real == oo and not imaginary.has(zoo, nan):
            replacements[integral] = Integer(0)
    return replace_symbolic_nodes(value, replacements) if replacements else value
