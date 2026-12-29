"""SoAI - Symbolic equation solving with explicit outcomes [backend/core/math/symbolic_solving.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from sympy import (
    Contains,
    Dummy,
    Eq,
    Equality,
    Expr,
    FiniteSet,
    Integer,
    Ne,
    Order,
    Rel,
    S,
    Symbol,
    atan,
    atanh,
    default_sort_key,
    solve,
)
from sympy.logic.boolalg import And, Boolean, Not, Or

from core.math.result_projection import OUTCOME_ALL_VALUES, OUTCOME_NO_SOLUTION
from core.math.symbolic_condition_cases import resolve_condition_cases
from core.math.symbolic_condition_sets import equation_residual
from core.math.symbolic_domain import (
    active_restrictions,
    localize_restrictions,
    region_condition,
    region_restriction,
    required_condition,
    restriction_points,
    undefined_condition,
)
from core.math.symbolic_expansion_admission import admit_dense_polynomial
from core.math.symbolic_integer_budget import prepare_symbolic_transformation
from core.math.symbolic_parameter_cases import resolve_parameter_cases
from core.math.symbolic_periodic import has_trigonometric_condition
from core.math.symbolic_piecewise_forms import undefined_region
from core.math.symbolic_solution_sets import (
    all_values,
    attach_item_restrictions,
    no_solution,
    solve_single_unknown,
    undetermined,
)
from core.math.symbolic_solver_certificates import as_expression, is_equation_identity
from core.math.symbolic_solver_predicates import (
    filter_solution_condition,
    real_solution_domain,
    solve_boolean_condition,
)
from core.math.symbolic_systems import solve_system
from core.math.symbolic_undefined import (
    condition_at,
    finite_complex_condition,
    oscillation_condition,
    relation_residual,
)
from core.math.symbolic_values import SymbolicOutcome, require_symbol

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sympy import Set

    from core.math.symbolic_values import DomainRestriction, SymbolicValue

__all__ = ("solve_equations",)

_MAX_CASE_DEPTH = 3
_CONDITIONAL_EXCLUSION_MESSAGE = "the inequality could not be combined with the points where the original expression is undefined"


def solve_equations(
    equations: SymbolicValue,
    unknowns: SymbolicValue | None = None,
    *,
    excluded: Sequence[DomainRestriction] = (),
) -> SymbolicValue:
    entries = equations if isinstance(equations, list) else [equations]
    targets = [_equation(item, position=1) for item in entries]
    if not targets:
        raise ValueError("argument 1 must contain at least one equation")
    symbols = _unknowns(unknowns)
    if any(oscillation_condition(target) != S.false for target in targets):
        return undetermined("an oscillating result has no single value")
    if any(target.has(Order) for target in targets):
        determined: list[SymbolicValue] = [target for target in targets if not target.has(Order)]
        if determined:
            checked = solve_equations(determined, unknowns, excluded=excluded)
            if isinstance(checked, SymbolicOutcome) and checked.outcome == OUTCOME_NO_SOLUTION:
                return checked
        return undetermined("a local series remainder does not determine the solutions")
    restrictions = [
        (
            region_restriction(undefined_region(restriction))
            if isinstance(restriction.term, atan | atanh)
            else restriction
        )
        for restriction in excluded
    ]
    has_inequalities = any(_is_inequality(target) for target in targets)
    residual_of = relation_residual if has_inequalities else equation_residual
    predicates = [
        target for target in targets if isinstance(target, Equality) and residual_of(target) is None
    ]
    if predicates:
        symbols = symbols or _infer_unknowns(targets, restrictions)
        remaining = [target for target in targets if target not in predicates]
        if not has_inequalities:
            generic = _solve_targets(
                remaining, restrictions, (), remaining, symbols=symbols, depth=0
            )
            filtered = filter_solution_condition(generic, symbols, And(*predicates))
            if filtered is not None:
                return filtered
        return And(
            *(Eq(target, Integer(0)) if isinstance(target, Expr) else target for target in targets),
            *_exclusion_constraints(restrictions, symbols, domain=S.Complexes),
            *(finite_complex_condition(symbol) for symbol in symbols),
        )
    if has_inequalities:
        return _solve_inequalities(targets, symbols, restrictions)
    return _solve_targets(targets, restrictions, (), targets, symbols=symbols, depth=0)


def _solve_targets(
    targets: list[Expr | Boolean],
    restrictions: list[DomainRestriction],
    assumptions: tuple[Boolean, ...],
    source_targets: list[Expr | Boolean],
    *,
    symbols: list[Symbol],
    depth: int,
) -> SymbolicOutcome:
    system = len(targets) > 1
    if any(_is_contradiction(target) for target in targets):
        return no_solution(system=system)
    retained = [
        (target, source)
        for target, source in zip(targets, source_targets, strict=True)
        if not is_equation_identity(target)
    ]
    remaining = [target for target, _source in retained]
    sources = [source for _target, source in retained]
    unknowns = symbols or _infer_unknowns(remaining, active_restrictions(restrictions, remaining))
    localized = localize_restrictions(restrictions, unknowns)
    solve_case = (
        partial(_solve_targets, symbols=unknowns, depth=depth + 1)
        if depth < _MAX_CASE_DEPTH
        else None
    )
    split = resolve_condition_cases(
        remaining,
        unknowns,
        localized,
        assumptions,
        solve_case=solve_case,
        source_targets=sources,
    )
    if split is not None:
        return split
    active = active_restrictions(localized, remaining)
    if not remaining:
        generic = all_values(unknowns, active)
    elif any(not target.free_symbols & set(unknowns) for target in remaining):
        generic = no_solution(system=system)
    elif len(remaining) == 1 and len(unknowns) == 1:
        generic = solve_single_unknown(as_expression(remaining[0]), unknowns[0], active)
    else:
        generic = solve_system(remaining, unknowns, localized, source_targets=sources)
    if remaining and localized and generic.outcome == OUTCOME_ALL_VALUES:
        generic = all_values(unknowns, active_restrictions(localized, ()))
    return resolve_parameter_cases(
        remaining,
        unknowns,
        localized,
        attach_item_restrictions(generic, unknowns, localized),
        assumptions,
        solve_case=solve_case,
        source_targets=sources,
    )


def _infer_unknowns(
    targets: Sequence[Expr | Boolean], restrictions: Sequence[DomainRestriction]
) -> list[Symbol]:
    sources = targets or [restriction.zero for restriction in restrictions]
    return sorted(
        {symbol for source in sources for symbol in source.free_symbols}, key=default_sort_key
    )


def _solve_inequalities(
    targets: list[Expr | Boolean],
    symbols: list[Symbol],
    restrictions: Sequence[DomainRestriction],
) -> Boolean:
    unknowns = symbols or _infer_unknowns(targets, restrictions)
    ordered = [
        relation
        for target in targets
        for relation in target.atoms(Rel)
        if relation.rel_op not in ("==", "!=")
    ]
    for relation in ordered:
        admit_dense_polynomial(relation.lhs - relation.rhs, *unknowns)
    complex_conditions = not ordered or any(
        isinstance(target, And | Or | Not) for target in targets
    )
    considered = restrictions if complex_conditions else active_restrictions(restrictions, targets)
    exclusions = _exclusion_constraints(
        considered, unknowns, domain=S.Complexes if complex_conditions else S.Reals
    )
    if complex_conditions:
        condition = And(
            *(Eq(target, Integer(0)) if isinstance(target, Expr) else target for target in targets)
        )
        return And(
            solve_boolean_condition(condition, unknowns),
            *exclusions,
            *(finite_complex_condition(symbol) for symbol in unknowns),
        )
    constraints = [*targets, *exclusions]
    result: list[dict[Symbol, Expr]] | Boolean
    if any(
        isinstance(target, And | Or | Not | Contains)
        or not target.free_symbols.issubset(unknowns)
        or any(has_trigonometric_condition(target, symbol) for symbol in unknowns)
        for target in constraints
    ):
        result = solve_boolean_condition(
            And(
                *(
                    Eq(target, Integer(0)) if isinstance(target, Expr) else target
                    for target in targets
                )
            ),
            unknowns,
        )
        result = And(result, *exclusions)
    else:
        constraints = [
            _equation(prepare_symbolic_transformation(target), position=1) for target in constraints
        ]
        for target in exclusions:
            for relation in target.atoms(Rel):
                admit_dense_polynomial(relation.lhs - relation.rhs, *unknowns)
        if len(constraints) == 1:
            result = solve(constraints[0], *symbols)
        else:
            result = solve(constraints, symbols) if symbols else solve(constraints)
    if isinstance(result, Boolean):
        return And(
            real_solution_domain(result, unknowns),
            *(
                Contains(symbol, S.Reals)
                for symbol in unknowns
                if not any(symbol in target.free_symbols for target in targets)
            ),
            *_parameter_constraints(considered, unknowns),
        )
    raise ValueError("inequalities can be solved for one unknown at a time")


def _parameter_constraints(
    restrictions: Sequence[DomainRestriction], unknowns: Sequence[Symbol]
) -> list[Boolean]:
    constraints: list[Boolean] = []
    for restriction in restrictions:
        if restriction.zero.free_symbols & set(unknowns):
            continue
        if restriction.condition != S.true:
            raise ValueError(_CONDITIONAL_EXCLUSION_MESSAGE)
        constraints.append(required_condition(restriction))
    return constraints


def _exclusion_constraints(
    restrictions: Sequence[DomainRestriction], unknowns: Sequence[Symbol], *, domain: Set
) -> list[Boolean]:
    constraints: list[Boolean] = []
    real_unknowns = {symbol: Dummy(symbol.name, real=True) for symbol in unknowns}
    for restriction in restrictions:
        if (
            domain == S.Reals
            and region_condition(restriction.zero) is not None
            and undefined_condition([restriction], real_unknowns) == S.false
        ):
            continue
        involved = [symbol for symbol in unknowns if symbol in restriction.zero.free_symbols]
        if not involved and domain == S.Reals:
            continue
        if len(involved) == 1 and region_condition(restriction.zero) is None:
            (symbol,) = involved
            points = restriction_points(restriction, symbol, domain=domain)
            if points == S.EmptySet:
                continue
            if isinstance(points, FiniteSet):
                for point in points.args:
                    condition = condition_at(restriction.condition, {symbol: point})
                    if condition == S.false:
                        continue
                    if condition != S.true and domain == S.Reals:
                        raise ValueError(_CONDITIONAL_EXCLUSION_MESSAGE)
                    constraints.append(Or(Not(condition), Ne(symbol, point)))
                continue
        if restriction.condition != S.true and domain == S.Reals:
            raise ValueError(_CONDITIONAL_EXCLUSION_MESSAGE)
        constraints.append(Or(Not(restriction.condition), required_condition(restriction)))
    return constraints


def _equation(value: SymbolicValue, *, position: int) -> Expr | Boolean:
    if isinstance(value, Expr | Boolean):
        return value
    raise ValueError(f"argument {position} must be an equation such as x**2 == 4 or an expression")


def _unknowns(value: SymbolicValue | None) -> list[Symbol]:
    if value is None:
        return []
    if isinstance(value, list):
        symbols = [require_symbol(item, position=2) for item in value]
        if not symbols or len(set(symbols)) != len(symbols):
            raise ValueError("argument 2 must contain a nonempty list of distinct unknowns")
        return symbols
    return [require_symbol(value, position=2)]


def _is_inequality(target: Expr | Boolean) -> bool:
    return isinstance(target, And | Or | Not | Contains) or (
        isinstance(target, Rel) and not isinstance(target, Equality)
    )


def _is_contradiction(target: Expr | Boolean) -> bool:
    if target == S.false:
        return True
    return isinstance(target, Expr) and target.is_number and target.is_zero is False
