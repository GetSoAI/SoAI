"""SoAI - Common certified results for branches with unresolved local guards [backend/core/math/symbolic_common_branches.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import cache
from typing import TYPE_CHECKING

from sympy import AccumBounds, Piecewise, false, nan, oo, piecewise_fold, true
from sympy.logic.boolalg import And, Not, Or

from core.math.symbolic_bindings import transform_deferred
from core.math.symbolic_regions import near_condition, simplest_condition
from core.math.symbolic_spans import solved_condition
from core.math.symbolic_values import UNEVALUATED_SYMBOLIC_TYPES, require_expression
from core.math.symbolic_vanishing import UNDECIDED_CONDITION_MESSAGE

if TYPE_CHECKING:
    from collections.abc import Callable

    from sympy import Expr, Symbol
    from sympy.logic.boolalg import Boolean

__all__ = (
    "evaluate_branches",
    "exclusive_branches",
    "fold_limit_branches",
    "finite_limit_value",
    "tidy_limit_branches",
)


def evaluate_branches(
    expression: Piecewise,
    symbol: Symbol,
    target: Expr,
    side: str,
    evaluate: Callable[[Expr], Expr],
    *,
    maximum: int,
    normalize: Callable[[Expr], Expr | None],
) -> Expr:
    evaluate = cache(evaluate)
    branches: list[tuple[Expr, Boolean]] = []
    for branch in expression.args:
        try:
            reached = near_condition(branch.cond, symbol, target, side)
        except ValueError:
            return _common_branch_value(
                expression, symbol, target, side, evaluate, maximum=maximum, normalize=normalize
            )
        if reached == false:
            continue
        branches.append((evaluate(branch.expr), reached))
        if reached == true:
            break
    else:
        branches.append((nan, true))
    return fold_limit_branches(Piecewise(*branches))


def finite_limit_value(value: Expr) -> Expr | None:
    if value.has(*UNEVALUATED_SYMBOLIC_TYPES, AccumBounds):
        return None
    return value if value in (oo, -oo) or value.is_finite is True else None


def exclusive_branches(value: Expr) -> list[tuple[Expr, Boolean]]:
    if not isinstance(value, Piecewise):
        return [(value, true)]
    branches: list[tuple[Expr, Boolean]] = []
    earlier: list[Boolean] = []
    for pair in value.args:
        branches.append(
            (pair.expr, simplest_condition(And(pair.cond, *(Not(item) for item in earlier))))
        )
        earlier.append(pair.cond)
    return branches


def fold_limit_branches(expression: Expr) -> Expr:
    return require_expression(transform_deferred(expression, piecewise_fold), position=1)


def tidy_limit_branches(expression: Expr) -> Expr:
    if not isinstance(expression, Piecewise):
        return expression
    branches: list[tuple[Expr, Boolean]] = []
    earlier: list[Boolean] = []
    for pair in expression.args:
        exclusive = And(pair.cond, *(Not(item) for item in earlier))
        earlier.append(pair.cond)
        reached = simplest_condition(solved_condition(exclusive))
        if reached == false:
            continue
        if pair.cond == true:
            reached = true
        if branches and branches[-1][0] == pair.expr:
            branches[-1] = (pair.expr, Or(branches[-1][1], reached))
        else:
            branches.append((pair.expr, reached))
        if reached == true:
            break
    return Piecewise(*branches) if branches else nan


def _common_branch_value(
    expression: Piecewise,
    symbol: Symbol,
    target: Expr,
    side: str,
    evaluate: Callable[[Expr], Expr],
    *,
    maximum: int,
    normalize: Callable[[Expr], Expr | None],
) -> Expr:
    common: Expr | None = None
    count = 0
    for branch in expression.args:
        try:
            reached = near_condition(branch.cond, symbol, target, side)
        except ValueError:
            reached = None
        if reached == false:
            continue
        count += 1
        if count > maximum:
            break
        value = normalize(evaluate(branch.expr))
        if value is None:
            break
        if common is not None and common != value:
            break
        common = value
        if reached == true:
            return common
    raise ValueError(UNDECIDED_CONDITION_MESSAGE)
