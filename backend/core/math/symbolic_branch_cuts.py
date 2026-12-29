"""SoAI - Real-coordinate crossings of principal complex branches [backend/core/math/symbolic_branch_cuts.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    Complement,
    Dummy,
    Ei,
    Expr,
    FiniteSet,
    Ge,
    Integer,
    Interval,
    Le,
    Lt,
    Pow,
    S,
    Union,
    acos,
    acosh,
    asin,
    asinh,
    atan,
    atan2,
    atanh,
    default_sort_key,
    expint,
    false,
    log,
    oo,
    true,
)
from sympy.logic.boolalg import Boolean

from core.math.symbolic_complex_admission import admitted_complex_components
from core.math.symbolic_exponential_integrals import exponential_integral_arguments
from core.math.symbolic_piecewise_forms import real_piecewise
from core.math.symbolic_polynomial_roots import polynomial_roots
from core.math.symbolic_undefined import condition_at
from core.math.symbolic_values import require_expression
from core.math.symbolic_vanishing import zero_set

if TYPE_CHECKING:
    from sympy import Set, Symbol

__all__ = ("branch_cut_points",)

_MAX_CROSSINGS = 16
_UNCHECKED_MESSAGE = "the expression could not be checked across its complex branch cuts; substitute values for the parameters or rewrite it; for integration, split the path into intervals that avoid the cuts"


def branch_cut_points(
    expression: Expr, symbol: Symbol, *, domain: Set | None = None
) -> tuple[Expr, ...]:
    coordinate: Symbol
    if domain is not None and domain.is_subset(Interval(Integer(0), oo)) is True:
        coordinate = Dummy(symbol.name, positive=True)
    elif domain is not None and domain.is_subset(Interval(-oo, Integer(0))) is True:
        coordinate = Dummy(symbol.name, negative=True)
    else:
        coordinate = Dummy(symbol.name, real=True)
    probed = expression.subs(symbol, coordinate)
    branches: list[Expr] = list(
        probed.atoms(log, asin, acos, atan, atan2, asinh, acosh, atanh, Ei, expint)
    )
    branches.extend(power for power in probed.atoms(Pow) if power.exp.is_integer is not True)
    points: set[Expr] = set()
    for branch in branches:
        argument = (
            exponential_integral_arguments(branch)[1]
            if isinstance(branch, Ei | expint)
            else require_expression(branch.args[0], position=1)
        )
        if coordinate not in argument.free_symbols:
            continue
        real, imaginary = admitted_complex_components(argument)
        reached = _cut_region(branch, real, imaginary)
        if reached == false:
            continue
        normal = (
            argument
            if isinstance(branch, atan2)
            else real if isinstance(branch, atan | asinh) else imaginary
        )
        if coordinate not in normal.free_symbols or (domain is None and normal.is_zero is False):
            continue
        if domain is not None:
            normal = real_piecewise(normal, coordinate)
        roots = _cut_roots(normal, coordinate, domain)
        if roots is None:
            raise ValueError(_UNCHECKED_MESSAGE)
        for point in roots:
            substitution: dict[Symbol, Expr] = {coordinate: point}
            if condition_at(reached, substitution) != false and (
                domain is None or domain.contains(point) != false
            ):
                points.add(point)
        if len(points) > _MAX_CROSSINGS:
            raise ValueError(_UNCHECKED_MESSAGE)
    return tuple(sorted(points, key=default_sort_key))


def _cut_roots(normal: Expr, coordinate: Symbol, domain: Set | None) -> list[Expr] | None:
    roots: list[Expr] | None = None
    if normal.is_zero is False:
        roots = []
    elif normal.is_polynomial(coordinate):
        roots = polynomial_roots(normal, coordinate)
    elif domain is not None:
        found = zero_set(normal, coordinate, domain=domain)
        if isinstance(found, Interval | Union | Complement):
            found = found.boundary
        if found == S.EmptySet:
            roots = []
        elif isinstance(found, FiniteSet):
            roots = list(found.args)
    if roots is not None and domain is not None and isinstance(domain.boundary, FiniteSet):
        roots.extend(
            point
            for point in domain.boundary.args
            if require_expression(normal.subs(coordinate, point), position=1).is_zero is True
        )
    return roots


def _cut_region(branch: Expr, real: Expr, imaginary: Expr) -> Boolean:
    if isinstance(branch, atan2):
        abscissa = require_expression(branch.args[1], position=2)
        return Lt(abscissa, Integer(0)) if abscissa.is_extended_real is True else true
    if isinstance(branch, atan | asinh):
        return Ge(imaginary**2, Integer(1))
    if isinstance(branch, log | Pow | Ei | expint):
        return Le(real, Integer(0))
    if isinstance(branch, acosh):
        return Le(real, Integer(1))
    return Ge(real**2, Integer(1))
