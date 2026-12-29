"""SoAI - Descriptions of points excluded from symbolic results [backend/core/math/symbolic_exclusions.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sympy import (
    Complement,
    ConditionSet,
    FiniteSet,
    Float,
    ImageSet,
    Lambda,
    S,
    Symbol,
    Union,
)
from sympy.logic.boolalg import And, Boolean

from core.math.symbolic_domain import (
    region_condition,
    required_condition,
    restriction_points,
)
from core.math.symbolic_text import describe_condition, format_symbolic_text
from core.math.symbolic_undefined import condition_at

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sympy import Basic, Set

    from core.math.symbolic_values import DomainRestriction

__all__ = (
    "describe_constraints",
    "describe_exclusions",
    "describe_set",
    "excluded_points",
)

_INDEX_NAMES = ("n", "k", "m", "j")


@dataclass(frozen=True, slots=True)
class _Exclusion:
    subject: str
    value: str
    condition: Boolean
    located: bool
    joiner: str = ", "
    set_value: bool = False


def describe_exclusions(
    unknowns: Sequence[Symbol],
    restrictions: Sequence[DomainRestriction],
    *,
    approximate_numbers: set[Float] | None = None,
) -> str:
    if len(unknowns) == 1:
        return excluded_points(restrictions, unknowns[0], approximate_numbers=approximate_numbers)
    return " or ".join(
        _restriction_text(item, approximate_numbers=approximate_numbers)
        for item in restrictions
        if item.zero.free_symbols & set(unknowns)
    )


def describe_constraints(
    restrictions: Sequence[DomainRestriction], *, approximate_numbers: set[Float] | None = None
) -> tuple[str, ...]:
    texts: list[str] = []
    for restriction in restrictions:
        region = region_condition(restriction.zero)
        symbols = restriction.zero.free_symbols
        symbol = next(iter(symbols)) if len(symbols) == 1 else None
        if region is not None:
            required = required_condition(restriction)
            _record_approximate_numbers(approximate_numbers, required, restriction.condition)
            candidates = [
                f"{describe_condition(required)}{_condition_suffix(restriction.condition, ' when ')}"
            ]
        else:
            candidates = [
                f"{exclusion.subject} {'not in' if exclusion.set_value else '!='} {exclusion.value}{_condition_suffix(exclusion.condition, ' when ')}"
                for exclusion in _exclusions(
                    restriction, symbol, approximate_numbers=approximate_numbers
                )
            ]
        texts.extend(text for text in candidates if text not in texts)
    return tuple(texts)


def excluded_points(
    restrictions: Sequence[DomainRestriction],
    symbol: Symbol,
    *,
    approximate_numbers: set[Float] | None = None,
) -> str:
    descriptions: list[str] = []
    seen: set[_Exclusion] = set()
    for restriction in restrictions:
        if symbol not in restriction.zero.free_symbols:
            continue
        if region_condition(restriction.zero) is not None:
            descriptions.append(
                _restriction_text(restriction, approximate_numbers=approximate_numbers)
            )
            continue
        exclusions = _exclusions(restriction, symbol, approximate_numbers=approximate_numbers)
        located = [
            exclusion for exclusion in exclusions if exclusion.located and exclusion not in seen
        ]
        seen.update(located)
        if located:
            for membership in (False, True):
                values = [item.value for item in located if item.set_value == membership]
                if values:
                    joiner = located[0].joiner
                    descriptions.append(
                        f"{format_symbolic_text(symbol)} {'in' if membership else '='} {joiner.join(values)}"
                    )
        descriptions.extend(
            f"where {exclusion.subject} {'in' if exclusion.set_value else '=='} {exclusion.value}{_condition_suffix(exclusion.condition, ' and ')}"
            for exclusion in exclusions
            if not exclusion.located
        )
    return ", and ".join(descriptions)


def _exclusions(
    restriction: DomainRestriction,
    symbol: Symbol | None,
    *,
    approximate_numbers: set[Float] | None,
) -> list[_Exclusion]:
    points = None if symbol is None else restriction_points(restriction, symbol)
    if symbol is not None and isinstance(points, FiniteSet):
        located: list[_Exclusion] = []
        for point in points.args:
            condition = condition_at(restriction.condition, {symbol: point})
            if condition != S.false:
                _record_approximate_numbers(approximate_numbers, point, condition)
                located.append(
                    _Exclusion(
                        format_symbolic_text(symbol),
                        format_symbolic_text(point),
                        condition,
                        located=condition == S.true,
                    )
                )
        return located
    if points == S.EmptySet:
        return []
    if symbol is None or points is None or isinstance(points, ConditionSet):
        _record_approximate_numbers(approximate_numbers, restriction.zero, restriction.condition)
        return [
            _Exclusion(
                format_symbolic_text(restriction.zero), "0", restriction.condition, located=False
            )
        ]
    parts = points.args if isinstance(points, Union) else (points,)
    _record_approximate_numbers(approximate_numbers, *parts, restriction.condition)
    return [
        _Exclusion(
            format_symbolic_text(symbol),
            describe_set(part, symbol),
            restriction.condition,
            located=restriction.condition == S.true,
            joiner=" or ",
            set_value=not isinstance(part, ImageSet | FiniteSet),
        )
        for part in parts
    ]


def _condition_suffix(condition: Boolean, joiner: str) -> str:
    return "" if condition == S.true else f"{joiner}{describe_condition(condition)}"


def _restriction_text(
    restriction: DomainRestriction, *, approximate_numbers: set[Float] | None
) -> str:
    region = region_condition(restriction.zero)
    _record_approximate_numbers(
        approximate_numbers, restriction.zero if region is None else region, restriction.condition
    )
    excluded = (
        f"{format_symbolic_text(restriction.zero)} == 0"
        if region is None
        else f"where {describe_condition(region)}"
    )
    return f"{excluded}{_condition_suffix(restriction.condition, ' and ')}"


def _record_approximate_numbers(numbers: set[Float] | None, *parts: Basic) -> None:
    if numbers is not None:
        numbers.update(number for part in parts for number in part.atoms(Float))


def describe_set(solution_set: Set, unknown: Symbol | None = None) -> str:
    if isinstance(solution_set, Union):
        return " or ".join(describe_set(part, unknown) for part in solution_set.args)
    if isinstance(solution_set, FiniteSet):
        return ", ".join(format_symbolic_text(value) for value in solution_set.args)
    if isinstance(solution_set, Complement):
        base, removed = solution_set.args
        return f"{describe_set(base, unknown)}, except {describe_set(removed, unknown)}"
    if isinstance(solution_set, ImageSet):
        function, *bases = solution_set.args
        condition: Boolean = S.true
        if isinstance(function, Lambda) and len(function.variables) == len(bases) == 1:
            (variable,) = function.variables
            while isinstance(bases[0], ConditionSet):
                domain = bases[0]
                condition = And(condition, condition_at(domain.condition, {domain.sym: variable}))
                bases = [domain.base_set]
        if isinstance(function, Lambda) and bases in ([S.Integers], [S.Naturals0]):
            (variable,) = function.variables
            taken = {
                symbol.name
                for symbol in (function.expr.free_symbols | condition.free_symbols) - {variable}
            }
            if unknown is not None:
                taken.add(unknown.name)
            index = next((Symbol(name) for name in _INDEX_NAMES if name not in taken), None)
            if index is not None:
                bound = "" if bases == [S.Integers] else " >= 0"
                needed = _condition_suffix(condition_at(condition, {variable: index}), " when ")
                return f"{format_symbolic_text(function.expr.subs(variable, index))} for any integer {index}{bound}{needed}"
    return format_symbolic_text(solution_set)
