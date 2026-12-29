"""SoAI - Conditional zero sets that retain complex branch membership [backend/core/math/symbolic_condition_sets.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    Basic,
    Complement,
    ConditionSet,
    Contains,
    Eq,
    Equality,
    FiniteSet,
    Integer,
    Piecewise,
    Rel,
    S,
    Union,
)
from sympy.logic.boolalg import And, Boolean, Not, Or

from core.math.expression_limits import MAX_STATEMENT_NODES
from core.math.symbolic_integer_budget import replace_symbolic_nodes
from core.math.symbolic_undefined import condition_at, relation_residual
from core.math.symbolic_values import (
    SYMBOLIC_FAILURES,
    UNEVALUATED_SYMBOLIC_TYPES,
    require_expression,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from sympy import Expr, Set, Symbol

    type ZeroSetSolver = Callable[[Expr, Symbol, Set], Set]

__all__ = ("condition_set", "equation_residual", "piecewise_zero_set")


def equation_residual(equation: Equality) -> Expr | None:
    residual = relation_residual(equation)
    if residual is not None or _first_piecewise(equation) is None:
        return residual
    partitions = _piecewise_partitions(equation)
    if partitions is None:
        return None
    branches: list[tuple[Expr, Boolean]] = []
    for branch, reached in partitions:
        if branch == S.true:
            residual = Integer(0)
        elif branch == S.false:
            residual = Integer(1)
        else:
            residual = relation_residual(branch) if isinstance(branch, Equality) else None
        if residual is None:
            return None
        branches.append((residual, reached))
    return Piecewise(*branches, (Integer(1), S.true))


def condition_set(
    condition: Boolean, symbol: Symbol, domain: Set, *, find_zeros: ZeroSetSolver
) -> Set:
    if condition == S.true or domain == S.EmptySet:
        return domain
    if condition == S.false:
        return S.EmptySet
    if isinstance(domain, FiniteSet):
        kept: list[Set] = []
        for point in domain.args:
            reached = condition_at(condition, {symbol: point})
            if reached == S.true:
                kept.append(FiniteSet(point))
            elif reached != S.false:
                kept.append(ConditionSet(symbol, reached, FiniteSet(point)))
        return Union(*kept)
    if symbol not in condition.free_symbols:
        return ConditionSet(symbol, condition, domain)
    if isinstance(condition, And):
        for part in condition.args:
            if isinstance(part, Boolean):
                domain = condition_set(part, symbol, domain, find_zeros=find_zeros)
        return domain
    if isinstance(condition, Or):
        return Union(
            *(
                condition_set(part, symbol, domain, find_zeros=find_zeros)
                for part in condition.args
                if isinstance(part, Boolean)
            )
        )
    if isinstance(condition, Not) and isinstance(condition.args[0], Boolean):
        return Complement(
            domain, condition_set(condition.args[0], symbol, domain, find_zeros=find_zeros)
        )
    try:
        if isinstance(condition, Rel):
            if condition.rel_op in ("==", "!="):
                residual = relation_residual(condition)
                if residual is None:
                    return ConditionSet(symbol, condition, domain)
                zeros = find_zeros(residual, symbol, domain)
                return zeros if condition.rel_op == "==" else Complement(domain, zeros)
            if any(
                _real_operand_requires_real_symbol(operand, symbol)
                for operand in (condition.lhs, condition.rhs)
            ):
                domain = domain.intersect(S.Reals)
        if isinstance(condition, Contains) and condition.args[0] == symbol:
            return domain.intersect(condition.args[1])
        if domain.is_subset(S.Reals) is True and condition.free_symbols <= {symbol}:
            return domain.intersect(condition.as_set())
    except SYMBOLIC_FAILURES:
        return ConditionSet(symbol, condition, domain)
    return ConditionSet(symbol, condition, domain)


def _real_operand_requires_real_symbol(operand: Expr, symbol: Symbol) -> bool:
    offset, dependent = operand.as_independent(symbol, as_Add=True)
    scale, coordinate = dependent.as_independent(symbol, as_Add=False)
    return (
        coordinate == symbol
        and offset.is_real is True
        and scale.is_real is True
        and scale.is_zero is False
    )


def piecewise_zero_set(
    value: Expr, symbol: Symbol, domain: Set, *, find_zeros: ZeroSetSolver
) -> Set | None:
    if _first_piecewise(value) is None:
        return None
    partitions = _piecewise_partitions(value)
    if partitions is None:
        return ConditionSet(symbol, Eq(value, Integer(0), evaluate=False), domain)
    return Union(
        *(
            condition_set(
                reached,
                symbol,
                find_zeros(require_expression(expression, position=1), symbol, domain),
                find_zeros=find_zeros,
            )
            for expression, reached in partitions
        )
    )


def _piecewise_partitions(value: Basic) -> list[tuple[Basic, Boolean]] | None:
    pending: list[tuple[Basic, Boolean]] = [(value, S.true)]
    branches: list[tuple[Basic, Boolean]] = []
    partitions = 0
    while pending:
        expression, reached = pending.pop()
        conditional = _first_piecewise(expression)
        if conditional is None:
            branches.append((expression, reached))
            continue
        partitions += len(conditional.args)
        if partitions > MAX_STATEMENT_NODES:
            return None
        for branch in conditional.args:
            selected = And(reached, branch.cond)
            if selected != S.false:
                pending.append(
                    (replace_symbolic_nodes(expression, {conditional: branch.expr}), selected)
                )
            reached = And(reached, Not(branch.cond))
    return branches


def _first_piecewise(value: Basic) -> Piecewise | None:
    pending = [value]
    while pending:
        current = pending.pop()
        if isinstance(current, Piecewise):
            return current
        if not isinstance(current, UNEVALUATED_SYMBOLIC_TYPES):
            pending.extend(current.args)
    return None
