"""SoAI - Admitted points and cardinalities of constrained solution families [backend/core/math/symbolic_solution_domains.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import Float, S

from core.math.symbolic_domain import substitute_restrictions
from core.math.symbolic_identity_domains import identity_domain
from core.math.symbolic_values import require_expression

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sympy import Expr, Symbol

    from core.math.symbolic_values import DomainRestriction

    type CheckedSolution = tuple[dict[Symbol, Expr], tuple[DomainRestriction, ...]]

__all__ = ("resolve_solution_domains",)


def resolve_solution_domains(
    checked: Sequence[CheckedSolution],
    unknowns: Sequence[Symbol],
    restrictions: Sequence[DomainRestriction],
) -> tuple[list[CheckedSolution], bool, tuple[Float, ...]]:
    resolved: list[CheckedSolution] = []
    infinite = False
    numbers: set[Float] = set()
    for solution, validity in checked:
        referenced = {symbol for value in solution.values() for symbol in value.free_symbols}
        free = [symbol for symbol in unknowns if symbol not in solution or symbol in referenced]
        if not free or set(free) & set(solution):
            resolved.append((solution, validity))
            continue
        admitted = [*substitute_restrictions(restrictions, solution), *validity]
        domain = identity_domain(free, admitted)
        numbers.update(
            number
            for restriction in admitted
            if restriction.condition != S.false
            for part in (restriction.zero, restriction.condition)
            for number in part.atoms(Float)
        )
        if domain.points is None:
            infinite |= domain.infinite
            resolved.append((solution, validity))
            continue
        for point in domain.points:
            values = {
                symbol: require_expression(value.subs(point, simultaneous=True), position=1)
                for symbol, value in solution.items()
            }
            values.update(point)
            resolved.append((values, tuple(substitute_restrictions(validity, point))))
    return resolved, infinite, tuple(numbers)
