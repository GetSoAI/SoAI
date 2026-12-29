"""SoAI - Case analysis for equations whose solutions depend on parameters [backend/core/math/symbolic_parameter_cases.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from sympy import (
    Basic,
    Eq,
    Expr,
    Float,
    ImmutableMatrix,
    Ne,
    Rel,
    Symbol,
    default_sort_key,
    false,
    fraction,
    linear_eq_to_matrix,
    solve,
    together,
    true,
)
from sympy.logic.boolalg import Boolean, Not

from core.math.result_projection import (
    OUTCOME_NO_SOLUTION,
    OUTCOME_PARTIAL_SOLUTIONS,
    OUTCOME_SOLUTIONS,
)
from core.math.symbolic_domain import (
    active_restrictions,
    applies_at,
    substitute_restrictions,
)
from core.math.symbolic_expansion_admission import admit_dense_polynomial, admitted_polynomial
from core.math.symbolic_factors import zero_factors
from core.math.symbolic_integer_budget import prepare_symbolic_transformation
from core.math.symbolic_matrix_algebra import certified_matrix_value, matrix_determinant
from core.math.symbolic_parameter_loci import (
    ParameterLocus,
    critical_parameter_loci,
    generated_solution_conditions,
)
from core.math.symbolic_polynomial_components import (
    polynomial_solutions_cover,
    solve_polynomial_components,
)
from core.math.symbolic_solution_sets import (
    conditional_outcome,
    guard_identity_outcome,
    solution_point,
    undetermined,
)
from core.math.symbolic_solver_certificates import (
    as_expression,
    coefficient_certificate_numbers,
    is_polynomial_in,
    specialize_equations,
    substitute_target,
)
from core.math.symbolic_text import describe_condition, format_symbolic_text
from core.math.symbolic_undefined import condition_at, undefined_branches
from core.math.symbolic_values import SYMBOLIC_FAILURES, SymbolicOutcome, require_expression

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from core.math.symbolic_values import DomainRestriction

    type Assumptions = tuple[Boolean, ...]
    type CaseSolver = Callable[
        [list[Expr | Boolean], list[DomainRestriction], Assumptions, list[Expr | Boolean]],
        SymbolicOutcome,
    ]

__all__ = ("resolve_parameter_cases",)

_MAX_PARAMETER_CASES = 4


def resolve_parameter_cases(
    targets: Sequence[Expr | Boolean],
    unknowns: Sequence[Symbol],
    restrictions: Sequence[DomainRestriction],
    generic: SymbolicOutcome,
    assumptions: Assumptions,
    *,
    solve_case: CaseSolver | None,
    source_targets: Sequence[Expr | Boolean],
) -> SymbolicOutcome:
    active = active_restrictions(restrictions, targets)
    zeros = [restriction.zero for restriction in active]
    branches = [restriction.condition for restriction in active]
    parameters = sorted(
        {symbol for item in (*targets, *zeros, *branches) for symbol in item.free_symbols}
        - set(unknowns),
        key=default_sort_key,
    )
    if not parameters:
        return generic
    if solve_case is None:
        if not targets:
            generic = guard_identity_outcome(generic, unknowns, active)
        return _unproven(generic, parameters)
    certificates: list[Expr] = []
    conditions, proven = _critical_conditions(targets, unknowns, zeros, generic, certificates)
    certificate_numbers: set[Float] = set()
    joint: list[dict[Symbol, Expr]] = []
    if not proven and generic.outcome == OUTCOME_NO_SOLUTION:
        joint, proven = _joint_parameter_values(
            targets, unknowns, parameters, certificate_numbers, source_targets
        )
    candidates, solved = critical_parameter_loci(conditions, joint, maximum=_MAX_PARAMETER_CASES)
    critical = [locus for locus in candidates if _admits(assumptions, locus.values)]
    generic_case = generic if proven and solved else _unproven(generic, parameters)
    if not critical:
        return generic_case
    for locus in critical:
        certificate_numbers.update(coefficient_certificate_numbers(certificates, locus.values))
    cases = [(_generic_condition(critical), generic_case)]
    cases.extend(
        (
            _case_condition(locus.condition),
            _special_case(
                targets,
                unknowns,
                restrictions,
                locus.values,
                (*assumptions, locus.condition),
                solve_case,
                source_targets,
            ),
        )
        for locus in critical
    )
    return conditional_outcome(
        cases,
        approximate_numbers=(
            *certificate_numbers,
            *(
                number
                for value in (
                    *conditions,
                    *(value for locus in critical for value in locus.values.values()),
                )
                for number in value.atoms(Float)
            ),
        ),
    )


def _critical_conditions(
    targets: Sequence[Expr | Boolean],
    unknowns: Sequence[Symbol],
    zeros: Sequence[Expr],
    generic: SymbolicOutcome,
    certificates: list[Expr],
) -> tuple[list[Expr], bool]:
    unknown_set = set(unknowns)
    singular = list(zeros)
    numerators: list[Expr] = []
    for target in targets:
        prepared = require_expression(
            prepare_symbolic_transformation(as_expression(target)), position=1
        )
        numerator, denominator = fraction(together(prepared))
        singular.append(denominator)
        numerators.append(numerator)
    conditions: list[Basic] = [*singular]
    for term in singular:
        conditions.extend(zero_factors(term))
        if term.free_symbols & unknown_set and term.is_polynomial(*unknowns):
            conditions.append(admitted_polynomial(term, *unknowns).LC())
    conditions.extend(
        numerator for numerator in numerators if not numerator.free_symbols & unknown_set
    )
    involved = [numerator.free_symbols & unknown_set for numerator in numerators]
    pivots = [next(iter(symbols)) for symbols in involved if len(symbols) == 1]
    proven = True
    if len(pivots) == len([symbols for symbols in involved if symbols]) == len(set(pivots)):
        for numerator, symbols in zip(numerators, involved, strict=True):
            if not symbols:
                continue
            (symbol,) = symbols
            if numerator.is_polynomial(symbol):
                conditions.append(admitted_polynomial(numerator, symbol).LC())
            else:
                proven = False
    elif len(numerators) == len(unknowns) and all(
        numerator.is_polynomial(*unknowns)
        and admitted_polynomial(numerator, *unknowns).total_degree() <= 1
        for numerator in numerators
    ):
        matrix, _constants = linear_eq_to_matrix(numerators, list(unknowns))
        original = ImmutableMatrix(matrix.tolist())
        certificate = certified_matrix_value(original, exact_floats=original.has(Float))
        determinant = certificate.det()
        if certificate != original:
            certificates.append(matrix_determinant(original))
        conditions.append(determinant)
        proven = determinant.is_zero is not True
    else:
        proven = False
    points = [
        point for item in generic.items if (point := solution_point(item, unknowns)) is not None
    ]
    generated, complete = generated_solution_conditions(points, targets, unknown_set)
    conditions.extend(generated)
    for point in points:
        conditions.extend(item.subs(point) for item in singular if item.free_symbols & unknown_set)
    return [
        condition
        for condition in conditions
        if isinstance(condition, Expr)
        and condition.free_symbols
        and not condition.free_symbols & unknown_set
    ], proven and complete


def _joint_parameter_values(
    targets: Sequence[Expr | Boolean],
    unknowns: Sequence[Symbol],
    parameters: Sequence[Symbol],
    certificate_numbers: set[Float],
    source_targets: Sequence[Expr | Boolean],
) -> tuple[list[dict[Symbol, Expr]], bool]:
    symbols = [*unknowns, *parameters]
    equations = certified_matrix_value(
        ImmutableMatrix([as_expression(target) for target in targets]),
        exact_floats=targets != source_targets,
    )
    if not all(is_polynomial_in(target, symbols) for target in equations):
        return [], False
    for equation in equations:
        admit_dense_polynomial(equation, *symbols)
    try:
        solutions = solve(list(equations), symbols, dict=True)
    except SYMBOLIC_FAILURES:
        return [], False
    if isinstance(solutions, Boolean):
        return [], False
    complete = polynomial_solutions_cover(list(equations), solutions, symbols)
    if solutions and not complete:
        try:
            components = solve_polynomial_components(list(equations), symbols)
        except SYMBOLIC_FAILURES:
            components = None
        if components is not None:
            candidates, complete = components
            solutions.extend(candidate for candidate in candidates if candidate not in solutions)
    unknown_set = set(unknowns)
    found: list[dict[Symbol, Expr]] = []
    for solution in solutions:
        values = {symbol: value for symbol, value in solution.items() if symbol in parameters}
        if not values or any(value.free_symbols & unknown_set for value in values.values()):
            complete = False
            continue
        if values not in found:
            found.append(values)
        certificate_numbers.update(coefficient_certificate_numbers(source_targets, solution))
    return found, complete


def _special_case(
    targets: Sequence[Expr | Boolean],
    unknowns: Sequence[Symbol],
    restrictions: Sequence[DomainRestriction],
    values: dict[Symbol, Expr],
    assumptions: Assumptions,
    solve_case: CaseSolver,
    source_targets: Sequence[Expr | Boolean],
) -> SymbolicOutcome:
    substituted, original = specialize_equations(targets, source_targets, values)
    undefined = SymbolicOutcome(
        outcome=OUTCOME_NO_SOLUTION,
        text="no solution",
        note="the original expression is undefined for these parameter values",
    )
    if any(
        condition_at(undefined_branches(target), {}) == true for target in (*original, *substituted)
    ):
        return undefined
    kept: list[DomainRestriction] = []
    for restriction in substitute_restrictions(restrictions, values):
        condition = restriction.condition
        if restriction.zero.free_symbols or not applies_at(restriction, {}):
            kept.append(restriction)
            continue
        if not condition.free_symbols & set(unknowns):
            return undefined
        if isinstance(condition, Rel) and condition.rel_op == "==":
            kept.append(replace(restriction, zero=condition.lhs - condition.rhs, condition=true))
        elif isinstance(condition, Rel) and condition.rel_op == "!=":
            decision: dict[Basic, Basic] = {condition: false, Not(condition): true}
            substituted = [substitute_target(target, decision) for target in substituted]
            original = [substitute_target(target, decision) for target in original]
            substituted.append(Eq(condition.lhs, condition.rhs))
            original.append(Eq(condition.lhs, condition.rhs))
        else:
            return undetermined(
                f"for these parameter values the original expression is undefined wherever {describe_condition(condition)}, which the solver cannot combine with the equations"
            )
    remaining = tuple(
        condition
        for assumption in assumptions
        if (condition := condition_at(assumption, values)) != true
    )
    return solve_case(substituted, kept, remaining, original)


def _admits(assumptions: Assumptions, values: dict[Symbol, Expr]) -> bool:
    return all(condition_at(assumption, values) != false for assumption in assumptions)


def _unproven(generic: SymbolicOutcome, parameters: Sequence[Symbol]) -> SymbolicOutcome:
    names = ", ".join(format_symbolic_text(parameter) for parameter in parameters)
    caveat = f"this holds for generic values of {names}; particular values of {names} were not all checked and can behave differently"
    note = f"{generic.note}; {caveat}"
    if generic.outcome == OUTCOME_SOLUTIONS:
        return replace(generic, outcome=OUTCOME_PARTIAL_SOLUTIONS, note=note)
    if generic.outcome == OUTCOME_NO_SOLUTION:
        return undetermined(
            f"the solver could not determine the solutions for every value of {names}"
        )
    return replace(generic, note=note)


def _case_condition(condition: Boolean) -> str:
    if isinstance(condition, Rel):
        return describe_condition(condition)
    return " and ".join(
        describe_condition(part) if isinstance(part, Boolean) else format_symbolic_text(part)
        for part in condition.args
    )


def _generic_condition(critical: Sequence[ParameterLocus]) -> str:
    negations: list[str] = []
    for locus in critical:
        condition = locus.condition
        if isinstance(condition, Rel) and condition.rel_op == "==":
            negations.append(describe_condition(Ne(condition.lhs, condition.rhs, evaluate=False)))
        else:
            negations.append(f"not ({_case_condition(condition)})")
    return " and ".join(negations)
