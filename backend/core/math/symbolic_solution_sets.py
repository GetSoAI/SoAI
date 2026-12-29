"""SoAI - Solution sets of one equation in one unknown, with excluded points [backend/core/math/symbolic_solution_sets.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from sympy import (
    Basic,
    Complement,
    ConditionSet,
    Dict,
    Expr,
    FiniteSet,
    Float,
    Integer,
    S,
    Symbol,
    default_sort_key,
    solve,
)
from sympy.logic.boolalg import And, Boolean, Not

from core.math.result_projection import (
    OUTCOME_ALL_VALUES,
    OUTCOME_CONDITIONAL,
    OUTCOME_INFINITELY_MANY,
    OUTCOME_NO_SOLUTION,
    OUTCOME_PARTIAL_SOLUTIONS,
    OUTCOME_SOLUTIONS,
    OUTCOME_UNDETERMINED,
)
from core.math.symbolic_domain import (
    active_restrictions,
    extend_restrictions,
    is_excluded,
    region_restriction,
    substitute_restrictions,
)
from core.math.symbolic_exclusions import describe_exclusions
from core.math.symbolic_identity_domains import identity_domain, identity_parameter_domain
from core.math.symbolic_integer_budget import prepare_symbolic_transformation
from core.math.symbolic_solution_checks import as_relations, finite_solutions, solution_validity
from core.math.symbolic_solution_families import checked_solution_families, family_outcome
from core.math.symbolic_solver_certificates import (
    certified_scalar_problem,
    rounded_scalar_roots,
)
from core.math.symbolic_text import describe_condition, format_symbolic_text
from core.math.symbolic_undefined import finite_complex_condition
from core.math.symbolic_values import SYMBOLIC_FAILURES, SymbolicOutcome, require_expression
from core.math.symbolic_vanishing import zero_set

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sympy import Set

    from core.math.symbolic_values import DomainRestriction, SymbolicValue

__all__ = (
    "all_values",
    "attach_item_restrictions",
    "conditional_outcome",
    "guard_identity_outcome",
    "no_solution",
    "solution_point",
    "solve_single_unknown",
    "undetermined",
)


def conditional_outcome(
    cases: Sequence[tuple[str, SymbolicOutcome]], *, approximate_numbers: Sequence[Float] = ()
) -> SymbolicOutcome:
    return SymbolicOutcome(
        outcome=OUTCOME_CONDITIONAL,
        text="; ".join(f"{_case_text(case)} when {condition}" for condition, case in cases),
        note="the solutions depend on the parameters, so each case states the condition it needs",
        cases=tuple(cases),
        approximate_numbers=tuple(approximate_numbers),
    )


def no_solution(*, system: bool, real_only: bool = False) -> SymbolicOutcome:
    if system:
        note = "the equations contradict each other, so no values satisfy all of them"
    elif real_only:
        note = "no real value satisfies the equation"
    else:
        note = "no value satisfies the equation, not even a complex one"
    return SymbolicOutcome(outcome=OUTCOME_NO_SOLUTION, text="no solution", note=note)


def undetermined(reason: str) -> SymbolicOutcome:
    return SymbolicOutcome(
        outcome=OUTCOME_UNDETERMINED,
        text="unknown",
        note=f"{reason}; rewrite the equation or estimate a root numerically",
    )


def all_values(
    unknowns: Sequence[Symbol],
    restrictions: Sequence[DomainRestriction],
    *,
    suffix: str = "",
    approximate_numbers: Sequence[Float] = (),
) -> SymbolicOutcome:
    names = ", ".join(format_symbolic_text(unknown) for unknown in unknowns)
    numbers = set(approximate_numbers)
    excluded = describe_exclusions(unknowns, restrictions, approximate_numbers=numbers)
    if not excluded:
        return SymbolicOutcome(
            outcome=OUTCOME_ALL_VALUES,
            text="all values",
            note=(
                f"the equation holds for every value of {names}{suffix}"
                if names
                else "the equation is identically true"
            ),
            approximate_numbers=tuple(numbers),
        )
    domain = identity_domain(unknowns, restrictions)
    if domain.points is not None:
        if not domain.points:
            return replace(
                no_solution(system=len(unknowns) > 1), approximate_numbers=tuple(numbers)
            )
        if len(unknowns) == 1:
            result = finite_solutions(
                FiniteSet(*(point[unknowns[0]] for point in domain.points)),
                Integer(0),
                unknowns[0],
                restrictions,
                real_only=False,
                requirement=S.true,
                condition="",
            )
            return replace(result, approximate_numbers=(*result.approximate_numbers, *numbers))
        items = tuple(Dict(point) for point in domain.points)
        return SymbolicOutcome(
            outcome=OUTCOME_SOLUTIONS,
            text=format_symbolic_text(list(items)),
            note="all solutions satisfying the original expression's domain restrictions",
            items=items,
            approximate_numbers=tuple(numbers),
        )
    return SymbolicOutcome(
        outcome=OUTCOME_INFINITELY_MANY if domain.infinite else OUTCOME_UNDETERMINED,
        text=f"all values except {excluded}",
        note=f"the equation holds for every value of {names}{suffix} except {excluded}, where the original expression is undefined"
        + ("" if domain.infinite else "; the admitted set's cardinality is undetermined"),
        approximate_numbers=tuple(numbers),
    )


def solve_single_unknown(
    expression: Expr,
    symbol: Symbol,
    restrictions: Sequence[DomainRestriction],
) -> SymbolicOutcome:
    offset, coordinate = expression.as_independent(symbol, as_Add=True)
    if isinstance(offset, Float) and coordinate in (symbol, -symbol):
        points = FiniteSet(-offset if coordinate == symbol else offset)
        return _describe_solution_set(points, expression, symbol, restrictions, real_only=False)
    source = expression
    expression, restrictions = certified_scalar_problem(source, symbol, restrictions)
    try:
        solution_set = zero_set(expression, symbol, domain=S.Complexes)
    except SYMBOLIC_FAILURES:
        real = _describe_solution_set(
            zero_set(expression, symbol, domain=S.Reals),
            expression,
            symbol,
            restrictions,
            real_only=True,
        )
        if real.outcome == OUTCOME_NO_SOLUTION:
            return undetermined(
                "there are no real solutions and the complex solutions are undetermined"
            )
        if real.outcome in (OUTCOME_ALL_VALUES, OUTCOME_INFINITELY_MANY):
            scope = OUTCOME_INFINITELY_MANY
        elif real.items or real.outcome in (OUTCOME_SOLUTIONS, OUTCOME_PARTIAL_SOLUTIONS):
            scope = OUTCOME_PARTIAL_SOLUTIONS
        else:
            scope = OUTCOME_UNDETERMINED
        return replace(
            real,
            outcome=scope,
            text="all real values" if real.outcome == OUTCOME_ALL_VALUES else real.text,
            note=f"{real.note}; additional complex solutions could not be determined",
        )
    result = _describe_solution_set(solution_set, expression, symbol, restrictions, real_only=False)
    if source.has(Float) and not expression.has(Float):
        return rounded_scalar_roots(result, source, symbol, restricted=bool(restrictions))
    return result


def guard_identity_outcome(
    generic: SymbolicOutcome, unknowns: Sequence[Symbol], restrictions: Sequence[DomainRestriction]
) -> SymbolicOutcome:
    coordinate_restrictions, excluded = identity_parameter_domain(unknowns, restrictions)
    if excluded == S.false:
        return generic
    rejected = no_solution(system=len(unknowns) > 1)
    if excluded == S.true:
        return rejected
    return conditional_outcome(
        [
            (describe_condition(Not(excluded)), all_values(unknowns, coordinate_restrictions)),
            (describe_condition(excluded), rejected),
        ],
        approximate_numbers=tuple(excluded.atoms(Float)),
    )


def _case_text(case: SymbolicOutcome) -> str:
    return f"({case.text})" if case.outcome == OUTCOME_CONDITIONAL else case.text


def _describe_solution_set(
    solution_set: Set,
    expression: Expr,
    symbol: Symbol,
    restrictions: Sequence[DomainRestriction],
    *,
    real_only: bool,
    requirement: Boolean = S.true,
) -> SymbolicOutcome:
    scope = " over the real numbers" if real_only else ""
    if isinstance(solution_set, ConditionSet):
        if symbol in solution_set.condition.free_symbols:
            return _fallback_solutions(expression, symbol, restrictions)
        return _describe_solution_set(
            solution_set.base_set,
            expression,
            symbol,
            restrictions,
            real_only=real_only,
            requirement=And(requirement, as_relations(solution_set.condition)),
        )
    if isinstance(solution_set, Complement):
        base, removed = solution_set.args
        if isinstance(base, FiniteSet):
            requirement = And(requirement, Not(removed.contains(symbol)))
            solution_set = base
    condition = "" if requirement == S.true else f" when {describe_condition(requirement)}"
    if solution_set == S.EmptySet:
        return no_solution(system=False, real_only=real_only)
    if solution_set in (S.Complexes, S.Reals):
        return all_values(
            [symbol],
            restrictions,
            suffix=f"{scope}{condition}",
            approximate_numbers=tuple(requirement.atoms(Float)),
        )
    if isinstance(solution_set, FiniteSet):
        return finite_solutions(
            solution_set,
            expression,
            symbol,
            restrictions,
            real_only=real_only,
            requirement=requirement,
            condition=condition,
        )
    checked, admitted = checked_solution_families(
        solution_set, expression, symbol, restrictions, requirement
    )
    if admitted == S.EmptySet or isinstance(admitted, FiniteSet):
        return _describe_solution_set(
            admitted, expression, symbol, restrictions, real_only=real_only, requirement=requirement
        )
    return family_outcome(
        checked, admitted, symbol, restrictions, real_only=real_only, requirement=requirement
    )


def solution_point(item: SymbolicValue, unknowns: Sequence[Symbol]) -> dict[Symbol, Expr] | None:
    if isinstance(item, Dict):
        return dict(item.items())
    if isinstance(item, Expr) and len(unknowns) == 1:
        return {unknowns[0]: item}
    return None


def attach_item_restrictions(
    outcome: SymbolicOutcome,
    unknowns: Sequence[Symbol],
    restrictions: Sequence[DomainRestriction],
) -> SymbolicOutcome:
    translated: list[tuple[DomainRestriction, ...]] = []
    for item in outcome.items:
        kept = list(outcome.restrictions_of(item))
        if isinstance(item, Basic) and (point := solution_point(item, unknowns)):
            values = [*point.values(), *(symbol for symbol in unknowns if symbol not in point)]
            extend_restrictions(
                kept, active_restrictions(substitute_restrictions(restrictions, point), [item])
            )
            extend_restrictions(
                kept,
                [
                    region_restriction(Not(finite_complex_condition(value)))
                    for value in values
                    if value.free_symbols and value.is_finite is not True
                ],
            )
        translated.append(tuple(kept))
    if not any(translated):
        return outcome
    return replace(outcome, item_restrictions=tuple(translated))


def _fallback_solutions(
    expression: Expr, symbol: Symbol, restrictions: Sequence[DomainRestriction]
) -> SymbolicOutcome:
    try:
        expression = require_expression(prepare_symbolic_transformation(expression), position=1)
        found = solve(expression, symbol, dict=True)
    except SYMBOLIC_FAILURES:
        found = []
    candidates = [] if isinstance(found, Boolean) else found
    validity = {
        solution[symbol]: solution_validity(expression, solution)
        for solution in candidates
        if symbol in solution and not is_excluded(restrictions, solution)
    }
    solutions = tuple(
        sorted(
            (value for value, valid in validity.items() if valid is not None), key=default_sort_key
        )
    )
    if not solutions:
        return undetermined("the solver could not determine the solutions")
    return SymbolicOutcome(
        outcome=OUTCOME_PARTIAL_SOLUTIONS,
        text=format_symbolic_text(list(solutions)),
        note="the solver found these solutions but could not prove that there are no others",
        items=solutions,
        item_restrictions=tuple(validity[value] or () for value in solutions),
    )
