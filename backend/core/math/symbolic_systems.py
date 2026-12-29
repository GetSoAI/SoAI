"""SoAI - Symbolic solving of equation systems with honest completeness [backend/core/math/symbolic_systems.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import itertools
import math
from dataclasses import replace
from typing import TYPE_CHECKING

from sympy import (
    Dict,
    Expr,
    Float,
    ImmutableMatrix,
    S,
    Symbol,
    fraction,
    solve,
    together,
)
from sympy.logic.boolalg import Boolean

from core.math.result_projection import (
    OUTCOME_ALL_VALUES,
    OUTCOME_INFINITELY_MANY,
    OUTCOME_NO_SOLUTION,
    OUTCOME_PARTIAL_SOLUTIONS,
    OUTCOME_SOLUTIONS,
    OUTCOME_UNDETERMINED,
)
from core.math.symbolic_complex_admission import complex_numeric_constants
from core.math.symbolic_domain import active_restrictions, extend_restrictions, undefined_condition
from core.math.symbolic_exclusions import describe_exclusions
from core.math.symbolic_expansion_admission import admitted_polynomial
from core.math.symbolic_polynomial_components import (
    prepare_system_equations,
    solve_polynomial_components,
)
from core.math.symbolic_solution_checks import solution_validity
from core.math.symbolic_solution_domains import resolve_solution_domains
from core.math.symbolic_solution_sets import (
    all_values,
    no_solution,
    solve_single_unknown,
    undetermined,
)
from core.math.symbolic_solver_certificates import (
    as_expression,
    combined_point_precision,
    is_polynomial_in,
    rounded_system_points,
    solution_numbers,
)
from core.math.symbolic_text import format_symbolic_text
from core.math.symbolic_values import SymbolicOutcome

if TYPE_CHECKING:
    from collections.abc import Sequence

    from core.math.symbolic_values import DomainRestriction, SymbolicPrecisionEvidence

__all__ = ("solve_system",)

_MAX_COMBINED_SOLUTIONS = 64
_FAMILY_NOTE = "unknowns that are missing or appear on the right side are free, subject to each solution's constraints"


def solve_system(
    targets: Sequence[Expr | Boolean],
    unknowns: Sequence[Symbol],
    restrictions: Sequence[DomainRestriction],
    *,
    source_targets: Sequence[Expr | Boolean],
) -> SymbolicOutcome:
    active = active_restrictions(restrictions, targets)
    decoupled = _solve_decoupled(targets, unknowns, active)
    if decoupled is not None:
        return decoupled
    original = ImmutableMatrix([as_expression(target) for target in source_targets])
    prepared = prepare_system_equations(
        [as_expression(target) for target in targets],
        unknowns,
        specialized=targets != source_targets,
        restricted=bool(active),
    )
    if isinstance(prepared, SymbolicOutcome):
        return prepared
    targets = list(prepared)
    complete = all(is_polynomial_in(target, unknowns) for target in targets)
    found: list[dict[Symbol, Expr]] | Boolean
    nonlinear = complete and any(
        admitted_polynomial(fraction(together(as_expression(target)))[0], *unknowns).total_degree()
        > 1
        for target in targets
    )
    if nonlinear:
        solved = solve_polynomial_components(
            [as_expression(target) for target in targets], unknowns
        )
        if solved is None:
            return undetermined("the system solver could not express every solution family")
        found, complete = solved
    else:
        found = solve(list(prepared), list(unknowns), dict=True)
    if isinstance(found, Boolean):
        return all_values(unknowns, active) if bool(found) else no_solution(system=True)
    checked = [
        (solution, validity)
        for solution in found
        if undefined_condition(active, solution) != S.true
        and (validity := _point_validity(targets, solution)) is not None
    ]
    checked, infinite, domain_numbers = resolve_solution_domains(checked, unknowns, active)
    solutions = [solution for solution, _validity in checked]
    item_restrictions = tuple(validity for _solution, validity in checked)
    precision: tuple[SymbolicPrecisionEvidence, ...] = ()
    if prepared != original and original.has(Float):
        solutions, precision = rounded_system_points(
            solutions, original, unknowns, restricted=bool(active) or any(item_restrictions)
        )
    if not solutions:
        if original.has(Float) and prepared != original and not complex_numeric_constants(original):
            domain_numbers = (*domain_numbers, *original.atoms(Float))
        if complete:
            return replace(no_solution(system=True), approximate_numbers=domain_numbers)
        return replace(
            undetermined("the solver found no solution but could not prove that none exists"),
            approximate_numbers=domain_numbers,
        )
    items = tuple(Dict(solution) for solution in solutions)
    unknown_set = set(unknowns)
    families = any(
        set(solution) != unknown_set
        or any(value.free_symbols & unknown_set for value in solution.values())
        for solution in solutions
    )
    family_numbers = set(domain_numbers)
    family = (
        _family_note(unknowns, restrictions, approximate_numbers=family_numbers) if families else ""
    )
    if not complete:
        detail = f"; {family}" if family else ""
        return SymbolicOutcome(
            outcome=OUTCOME_PARTIAL_SOLUTIONS,
            text=format_symbolic_text(list(items)),
            note=f"the solver found these solutions but could not prove that there are no others{detail}",
            items=items,
            item_restrictions=item_restrictions,
            item_precision=precision,
            approximate_numbers=tuple(family_numbers),
        )
    if families:
        return SymbolicOutcome(
            outcome=OUTCOME_INFINITELY_MANY if infinite else OUTCOME_UNDETERMINED,
            text=format_symbolic_text(list(items)),
            note=(
                f"infinitely many solutions: {family}"
                if infinite
                else f"the admitted solution families have undetermined cardinality: {family}"
            ),
            items=items,
            item_restrictions=item_restrictions,
            item_precision=precision,
            approximate_numbers=tuple(family_numbers),
        )
    return SymbolicOutcome(
        outcome=OUTCOME_SOLUTIONS,
        text=format_symbolic_text(list(items)),
        note="all solutions of the system, including complex ones",
        items=items,
        item_restrictions=item_restrictions,
        item_precision=precision,
        approximate_numbers=domain_numbers,
    )


def _point_validity(
    targets: Sequence[Expr | Boolean], point: dict[Symbol, Expr]
) -> tuple[DomainRestriction, ...] | None:
    combined: list[DomainRestriction] = []
    for target in targets:
        validity = solution_validity(as_expression(target), point)
        if validity is None:
            return None
        extend_restrictions(combined, validity)
    return tuple(combined)


def _family_note(
    unknowns: Sequence[Symbol],
    restrictions: Sequence[DomainRestriction],
    *,
    approximate_numbers: set[Float] | None = None,
) -> str:
    excluded = describe_exclusions(unknowns, restrictions, approximate_numbers=approximate_numbers)
    if not excluded:
        return _FAMILY_NOTE
    return f"{_FAMILY_NOTE}; values with {excluded} are excluded because the original expression is undefined there"


def _solve_decoupled(
    targets: Sequence[Expr | Boolean],
    unknowns: Sequence[Symbol],
    restrictions: Sequence[DomainRestriction],
) -> SymbolicOutcome | None:
    unknown_set = set(unknowns)
    equations: dict[Symbol, Expr] = {}
    for target in targets:
        involved = target.free_symbols & unknown_set
        if len(involved) != 1:
            return None
        (symbol,) = involved
        if symbol in equations:
            return None
        equations[symbol] = as_expression(target)
    if any(
        len((item.zero.free_symbols | item.condition.free_symbols) & unknown_set) > 1
        for item in restrictions
    ):
        return None
    separated = {
        symbol: [
            item
            for item in restrictions
            if not (item.zero.free_symbols | item.condition.free_symbols) & (unknown_set - {symbol})
        ]
        for symbol in unknowns
    }
    parts = {
        symbol: solve_single_unknown(expression, symbol, separated[symbol])
        for symbol, expression in equations.items()
    }
    free = {
        unknown: all_values([unknown], separated[unknown])
        for unknown in unknowns
        if unknown not in equations
    }
    return _combine_parts(parts, free, unknowns)


def _combine_parts(
    parts: dict[Symbol, SymbolicOutcome],
    free: dict[Symbol, SymbolicOutcome],
    unknowns: Sequence[Symbol],
) -> SymbolicOutcome:
    finite = {symbol: part for symbol, part in free.items() if part.items}
    parts = {**parts, **finite}
    free = {symbol: part for symbol, part in free.items() if symbol not in finite}
    for symbol, part in (*parts.items(), *free.items()):
        if part.outcome == OUTCOME_NO_SOLUTION:
            return SymbolicOutcome(
                outcome=OUTCOME_NO_SOLUTION,
                text="no solution",
                note=f"no value of {symbol} satisfies its equation ({part.note}), so the system has no solution",
                approximate_numbers=part.approximate_numbers,
            )
    details = "; ".join(f"{symbol}: {part.note}" for symbol, part in parts.items())
    note = f"the equations are independent, so each unknown is solved separately: {details}"
    outcomes = {part.outcome for part in (*parts.values(), *free.values())}
    count = math.prod(len(part.items) for part in parts.values())
    listed = all(part.items for part in parts.values())
    every_part = {**parts, **free}
    approximate_numbers = {
        number for part in every_part.values() for number in part.approximate_numbers
    }
    if (
        listed
        and not free
        and outcomes <= {OUTCOME_SOLUTIONS, OUTCOME_PARTIAL_SOLUTIONS}
        and count <= _MAX_COMBINED_SOLUTIONS
    ):
        symbols = list(parts)
        choices = [
            [(item, part.restrictions_of(item)) for item in part.items if isinstance(item, Expr)]
            for part in parts.values()
        ]
        combinations = list(itertools.product(*choices))
        items = tuple(
            Dict(dict(zip(symbols, (item for item, _kept in combination), strict=True)))
            for combination in combinations
        )
        outcome = (
            OUTCOME_SOLUTIONS if outcomes == {OUTCOME_SOLUTIONS} else OUTCOME_PARTIAL_SOLUTIONS
        )
        return SymbolicOutcome(
            outcome=outcome,
            text=format_symbolic_text(list(items)),
            note=note,
            items=items,
            item_precision=(
                tuple(combined_point_precision(parts, item) for item in items)
                if any(part.item_precision for part in parts.values())
                else ()
            ),
            item_restrictions=tuple(
                tuple(kept for _item, restrictions in combination for kept in restrictions)
                for combination in combinations
            ),
            approximate_numbers=tuple(approximate_numbers),
        )
    texts = [f"{symbol}: {every_part[symbol].text}" for symbol in unknowns]
    if free:
        unrestricted = ", ".join(
            format_symbolic_text(symbol)
            for symbol, part in free.items()
            if part.outcome == OUTCOME_ALL_VALUES
        )
        restricted = "; ".join(
            f"{symbol}: {part.note}"
            for symbol, part in free.items()
            if part.outcome != OUTCOME_ALL_VALUES
        )
        note = "; ".join(
            item
            for item in (
                note,
                f"{unrestricted} can take any value" if unrestricted else "",
                restricted,
            )
            if item
        )
    if OUTCOME_UNDETERMINED in outcomes:
        outcome = OUTCOME_UNDETERMINED
    elif OUTCOME_PARTIAL_SOLUTIONS in outcomes:
        outcome = OUTCOME_PARTIAL_SOLUTIONS
    elif free or outcomes != {OUTCOME_SOLUTIONS}:
        outcome = OUTCOME_INFINITELY_MANY
    else:
        outcome = OUTCOME_SOLUTIONS
    approximate_numbers.update(
        number for part in every_part.values() for number in solution_numbers(part)
    )
    return SymbolicOutcome(
        outcome=outcome,
        text="; ".join(texts),
        note=note,
        approximate_numbers=tuple(approximate_numbers),
    )
