"""SoAI - Exceptional zero regions for point derivatives [backend/core/math/symbolic_magnitude_domains.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import Abs, Eq, Integer, Mul, Piecewise, Pow, Rational, acos, acosh, asin, false, true
from sympy.logic.boolalg import Or

from core.math.symbolic_piecewise_forms import boundary_points, is_real_valued
from core.math.symbolic_values import require_expression, scoped_arguments

if TYPE_CHECKING:
    from sympy import Basic, Expr, Symbol
    from sympy.logic.boolalg import Boolean

__all__ = ("derivative_zero_regions", "separate_magnitude_factors")


def separate_magnitude_factors(expression: Expr, symbol: Symbol) -> Expr:
    replacements: dict[Basic, Basic] = {}
    for magnitude in expression.atoms(Abs):
        argument = magnitude.args[0]
        if not isinstance(argument, Mul):
            continue
        constant, varying = argument.as_independent(symbol, as_Add=False)
        if constant.free_symbols:
            replacements[magnitude] = Abs(constant) * Abs(varying)
    return require_expression(expression.xreplace(replacements), position=1)


def derivative_zero_regions(
    expression: Expr, symbol: Symbol, *, at: Expr | None = None
) -> tuple[list[Expr], Boolean]:
    fixed: list[Boolean] = []
    unresolved: list[Boolean] = []
    pending: list[tuple[Basic, frozenset[Symbol]]] = [
        (expression, frozenset(expression.free_symbols))
    ]
    visited: set[tuple[Basic, frozenset[Symbol]]] = set()
    while pending:
        current, visible = pending.pop()
        if (current, visible) in visited:
            continue
        visited.add((current, visible))
        pending.extend(scoped_arguments(current, visible))
        if isinstance(current, Abs):
            argument = require_expression(current.args[0], position=1)
            if is_real_valued(argument, symbol):
                continue
        elif isinstance(current, Pow) and (
            symbol in current.exp.free_symbols
            or isinstance(current.exp, Rational)
            and current.exp.is_integer is False
            and current.exp.is_positive is True
        ):
            argument = current.base
        elif isinstance(current, asin | acos | acosh):
            argument = require_expression(current.args[0], position=1) ** 2 - 1
        else:
            continue
        if symbol not in argument.free_symbols or not argument.free_symbols <= visible:
            continue
        condition = Eq(argument, Integer(0))
        (unresolved if argument.free_symbols - {symbol} else fixed).append(condition)
    if at is not None:
        return ([at] if fixed or unresolved else []), false
    try:
        points = boundary_points(Piecewise((Integer(0), Or(*fixed)), (Integer(1), true)), symbol)
    except ValueError:
        unresolved.extend(fixed)
        points = []
    return points, Or(*unresolved)
