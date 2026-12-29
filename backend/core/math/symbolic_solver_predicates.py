"""SoAI - Boolean solution predicates with explicit scalar domains [backend/core/math/symbolic_solver_predicates.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from sympy import (
    Basic,
    ConditionSet,
    Contains,
    Dummy,
    Eq,
    FiniteSet,
    Ge,
    Integer,
    Lt,
    Mod,
    Rel,
    S,
    reduce_inequalities,
)
from sympy.calculus.util import periodicity
from sympy.logic.boolalg import And, Boolean, Not, Or

from core.math.result_projection import (
    OUTCOME_NO_SOLUTION,
    OUTCOME_PARTIAL_SOLUTIONS,
    OUTCOME_SOLUTIONS,
)
from core.math.symbolic_bindings import transform_deferred
from core.math.symbolic_domain import extend_restrictions
from core.math.symbolic_expansion_admission import admit_dense_polynomial, admitted_polynomial
from core.math.symbolic_guard_logic import connect_condition
from core.math.symbolic_periodic import has_trigonometric_condition
from core.math.symbolic_polynomial_coefficients import affine_coefficients
from core.math.symbolic_solution_checks import solution_validity
from core.math.symbolic_solution_sets import (
    no_solution,
    solution_point,
    undetermined,
)
from core.math.symbolic_text import format_symbolic_text
from core.math.symbolic_undefined import condition_at, relation_residual
from core.math.symbolic_values import SYMBOLIC_FAILURES, SymbolicOutcome, require_boolean_condition
from core.math.symbolic_vanishing import zero_set

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sympy import Expr, Symbol

    from core.math.symbolic_values import DomainRestriction

__all__ = ("filter_solution_condition", "real_solution_domain", "solve_boolean_condition")


def filter_solution_condition(
    outcome: SymbolicOutcome, unknowns: Sequence[Symbol], condition: Boolean
) -> SymbolicOutcome | None:
    if outcome.outcome == OUTCOME_NO_SOLUTION or condition == S.true:
        return outcome
    if outcome.outcome not in (OUTCOME_SOLUTIONS, OUTCOME_PARTIAL_SOLUTIONS):
        return None
    items: list[Basic] = []
    restrictions: list[tuple[DomainRestriction, ...]] = []
    for item in outcome.items:
        point = solution_point(item, unknowns)
        if (
            not isinstance(item, Basic)
            or point is None
            or set(point) != set(unknowns)
            or any(value.free_symbols.intersection(unknowns) for value in point.values())
        ):
            return None
        validity = solution_validity(Integer(0), point, condition_at(condition, point))
        if validity is None:
            continue
        kept = list(outcome.restrictions_of(item))
        extend_restrictions(kept, validity)
        items.append(item)
        restrictions.append(tuple(kept))
    if not items:
        result = (
            no_solution(system=True)
            if outcome.outcome == OUTCOME_SOLUTIONS
            else undetermined("the known candidates do not satisfy all the original equations")
        )
        return replace(result, approximate_numbers=outcome.approximate_numbers)
    return replace(
        outcome,
        text=format_symbolic_text(items),
        items=tuple(items),
        item_precision=(
            tuple(outcome.item_precision[outcome.items.index(item)] for item in items)
            if outcome.item_precision
            else ()
        ),
        item_restrictions=tuple(restrictions),
    )


def solve_boolean_condition(condition: Boolean, unknowns: Sequence[Symbol]) -> Boolean:
    if isinstance(condition, Not):
        condition = require_boolean_condition(
            transform_deferred(
                condition,
                lambda masked: require_boolean_condition(masked).to_nnf(),
                opaque_values=condition.atoms(Contains),
            )
        )
    if isinstance(condition, Contains):
        return condition
    if isinstance(condition, And | Or | Not):
        return connect_condition(
            condition,
            [
                solve_boolean_condition(part, unknowns)
                for part in condition.args
                if isinstance(part, Boolean)
            ],
        )
    involved = [symbol for symbol in unknowns if symbol in condition.free_symbols]
    if isinstance(condition, Rel) and not involved:
        return condition
    if isinstance(condition, Rel) and condition.rel_op in ("==", "!="):
        expression = relation_residual(condition)
        if expression is None:
            return condition
        if len(involved) != 1:
            raise ValueError(
                "each Boolean equation must involve only one unknown; solve coupled equations as a list"
            )
        (symbol,) = involved
        if expression.free_symbols - {symbol} and (
            not expression.is_polynomial(symbol)
            or admitted_polynomial(expression, symbol).LC().is_zero is not False
        ):
            raise ValueError(
                "the Boolean equation may have additional solutions for special parameter values; substitute values for the parameters or solve its equations separately"
            )
        solutions = zero_set(expression, symbol, domain=S.Complexes)
        if solutions.has(ConditionSet):
            raise ValueError(
                "the complex solutions of this Boolean equation could not be determined; solve its equations separately"
            )
        result: Boolean = (
            Or(*(Eq(symbol, value) for value in solutions.args))
            if isinstance(solutions, FiniteSet)
            else Contains(symbol, solutions)
        )
        return Not(result) if condition.rel_op == "!=" else result
    if isinstance(condition, Rel) and len(involved) == 1:
        (symbol,) = involved
        if has_trigonometric_condition(condition, symbol):
            global_condition = And(condition, Contains(symbol, S.Reals))
            if condition.free_symbols == {symbol}:
                coordinate = Dummy(symbol.name, real=True)
                try:
                    period = periodicity(condition.lhs - condition.rhs, symbol)
                    if period is not None and period.is_positive and period.is_finite:
                        cell = reduce_inequalities(
                            [
                                condition_at(condition, {symbol: coordinate}),
                                Ge(coordinate, 0),
                                Lt(coordinate, period),
                            ],
                            [coordinate],
                        )
                        translations: dict[Symbol, Expr] = {coordinate: Mod(symbol, period)}
                        return And(
                            Contains(symbol, S.Reals),
                            condition_at(cell, translations),
                        )
                except SYMBOLIC_FAILURES:
                    return global_condition
            return global_condition
    if isinstance(condition, Rel) and condition.free_symbols.difference(unknowns):
        if len(involved) != 1:
            raise ValueError("inequalities can be solved for one unknown at a time")
        (symbol,) = involved
        affine = affine_coefficients(condition.lhs - condition.rhs, symbol)
        if affine is None:
            return And(condition, Contains(symbol, S.Reals))
        constant, slope = affine
        if (
            not slope.free_symbols
            and slope.is_finite is True
            and (slope.is_positive is True or slope.is_negative is True)
        ):
            bound = -constant / slope
            operands = (symbol, bound) if slope.is_positive is True else (bound, symbol)
            reduced = condition.func(*operands)
            if isinstance(reduced, Boolean):
                condition = reduced
        return And(condition, Contains(symbol, S.Reals))
    if isinstance(condition, Rel):
        admit_dense_polynomial(condition.lhs - condition.rhs, *involved)
    result = reduce_inequalities([condition], list(unknowns))
    return real_solution_domain(result, involved) if isinstance(condition, Rel) else result


def real_solution_domain(result: Boolean, unknowns: Sequence[Symbol]) -> Boolean:
    return And(
        result,
        *(Contains(symbol, S.Reals) for symbol in unknowns if symbol not in result.free_symbols),
    )
