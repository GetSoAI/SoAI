"""SoAI - Lexical domains of symbolic bindings [backend/core/math/symbolic_binding_domains.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace
from itertools import islice
from typing import TYPE_CHECKING

from sympy import (
    And,
    Contains,
    Expr,
    FiniteSet,
    Integer,
    Le,
    Lt,
    Or,
    Pow,
    Range,
    Rel,
    S,
    Symbol,
    cos,
    false,
    floor,
    oo,
    sin,
    true,
)
from sympy.logic.boolalg import Boolean

from core.math.symbolic_derivatives import closed_restriction
from core.math.symbolic_domain import (
    extend_restrictions,
    keep_conditional_restrictions,
    region_condition,
    region_restriction,
    restriction_points,
    substitute_restrictions,
)
from core.math.symbolic_indexed_bounds import indexed_reversed
from core.math.symbolic_integer_budget import replace_symbolic_nodes
from core.math.symbolic_integer_lattice import (
    integer_lattice_operand,
    reduce_integer_lattice_region,
)
from core.math.symbolic_integral_singularities import has_unresolved_power_singularities
from core.math.symbolic_limits import approach_sides, limit_direction
from core.math.symbolic_operation_domains import BOUNDED_BODY_FUNCTIONS, bound_body_reachability
from core.math.symbolic_periodic import isolated_wave_zeros
from core.math.symbolic_piecewise_forms import has_continuous_branches, undefined_region
from core.math.symbolic_poles import crossed_poles
from core.math.symbolic_polynomial_ranges import rounded_coordinate
from core.math.symbolic_regions import near_condition
from core.math.symbolic_rounding import local_approach
from core.math.symbolic_spans import solved_condition, span_condition
from core.math.symbolic_undefined import condition_at
from core.math.symbolic_values import SYMBOLIC_FAILURES

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sympy import Set

    from core.math.symbolic_values import DomainRestriction, SymbolicValue

__all__ = (
    "bound_variable",
    "indexed_range_origin",
    "indexed_restriction_indices",
    "keep_call_restrictions",
    "prepare_rounded_limit",
)

_BINDING_FUNCTIONS = frozenset({"limit", "product", "summation"})
_RANGE_FUNCTIONS = frozenset({"product", "summation"})
_MAX_ENUMERATED_INDICES = 64
_UNCHECKED_RANGE_MESSAGE = "some terms of the range could not be checked for undefined values; split it into smaller ranges or simplify the term"


def indexed_range_origin(low: Expr, high: Expr) -> Expr:
    return low if low not in (oo, -oo) else high if high not in (oo, -oo) else Integer(0)


def bound_variable(name: str, arguments: Sequence[SymbolicValue]) -> Symbol | None:
    variable = arguments[1] if len(arguments) > 1 else None
    binds = name in _BINDING_FUNCTIONS or (name == "integrate" and len(arguments) == 4)
    return variable if binds and isinstance(variable, Symbol) else None


def prepare_rounded_limit(
    arguments: Sequence[SymbolicValue], restrictions: list[DomainRestriction]
) -> tuple[Sequence[SymbolicValue], list[DomainRestriction]]:
    body, variable, point = arguments[:3]
    if not isinstance(body, Expr) or not isinstance(variable, Symbol):
        return arguments, restrictions
    coordinate = rounded_coordinate(body, variable)
    if coordinate is None:
        return arguments, restrictions
    rounded, _level, _polynomial = coordinate
    if not (
        isinstance(wave := rounded.args[0], sin | cos)
        and wave.free_symbols == {variable}
        and isinstance(point, Expr)
        and point.is_extended_real is True
        and not point.free_symbols
        and isolated_wave_zeros(wave, variable)
    ):
        return arguments, restrictions
    extreme = Integer(1 if isinstance(rounded, floor) else -1)
    retained: list[DomainRestriction] = []
    excluded = False
    for restriction in restrictions:
        zeros = [item for item in restriction.zero.atoms(sin, cos) if variable in item.free_symbols]
        if (
            restriction.condition != true
            or restriction.nonfinite_bindings is not None
            or len(zeros) != 1
            or zeros[0].args != wave.args
            or not isolated_wave_zeros(restriction.zero, variable)
        ):
            retained.append(restriction)
            continue
        value = extreme if zeros[0].func == wave.func else Integer(0)
        at_extreme = replace_symbolic_nodes(restriction.zero, {zeros[0]: value})
        if not isinstance(at_extreme, Expr) or at_extreme.is_zero is None:
            retained.append(restriction)
        elif at_extreme.is_zero:
            excluded = True
    if excluded:
        reduced = replace_symbolic_nodes(body, {rounded: rounded.func(wave / 2)})
        arguments = (reduced, *arguments[1:])
    return arguments, retained


def keep_call_restrictions(
    name: str, arguments: Sequence[SymbolicValue], collected: Sequence[DomainRestriction]
) -> tuple[list[DomainRestriction], Boolean]:
    if name == "solve":
        return [], false
    if name == "diff" and isinstance(arguments[1], Symbol):
        derivative_domains = list(collected)
        extend_restrictions(
            derivative_domains,
            [
                closed_restriction(restriction, arguments[1])
                for restriction in collected
                if restriction.nonfinite_bindings is None
            ],
        )
        return derivative_domains, false
    variable = arguments[1] if name == "subs" else bound_variable(name, arguments)
    if not isinstance(variable, Symbol):
        return list(collected), false
    crossings: list[Boolean] = []
    kept: list[DomainRestriction] = []
    for restriction in collected:
        dependent_symbols = restriction.zero.free_symbols | restriction.condition.free_symbols
        if name == "subs" and restriction.nonfinite_bindings is not None:
            dependent_symbols |= restriction.substitution_symbols
        if variable not in dependent_symbols:
            reached: Boolean = true
            if name in BOUNDED_BODY_FUNCTIONS:
                reached = bound_body_reachability(name, arguments)
            retained = (
                replace(restriction, indexed_source=True)
                if name in _RANGE_FUNCTIONS
                and restriction.nonfinite_bindings is None
                and region_condition(restriction.zero) is None
                else restriction
            )
            if reached == true:
                kept.append(retained)
            else:
                extend_restrictions(kept, [retained], condition=reached)
            continue
        if name == "subs" and isinstance(replacement := arguments[2], Expr):
            kept.extend(substitute_restrictions([restriction], {variable: replacement}))
            continue
        if restriction.nonfinite_bindings is not None:
            continue
        if name in _RANGE_FUNCTIONS:
            for index, reached in indexed_restriction_indices(
                restriction, variable, arguments[2], arguments[3]
            ):
                kept.extend(
                    replace(indexed, condition=And(indexed.condition, reached), indexed_source=True)
                    for indexed in substitute_restrictions([restriction], {variable: index})
                )
        else:
            reached, crossing = _bound_region(name, restriction, variable, arguments)
            if reached != false:
                kept.append(region_restriction(solved_condition(reached)))
            if crossing != false:
                crossings.append(crossing)
    return keep_conditional_restrictions(kept), Or(*crossings)


def _bound_region(
    name: str, restriction: DomainRestriction, variable: Symbol, arguments: Sequence[SymbolicValue]
) -> tuple[Boolean, Boolean]:
    undefined = undefined_region(restriction)
    if name == "limit" and isinstance(target := arguments[2], Expr):
        if (
            target.is_extended_real is True
            and isinstance(body := arguments[0], Expr)
            and isolated_wave_zeros(restriction.zero, variable)
            and has_continuous_branches(body, variable)
        ):
            return false, false
        direction = limit_direction(arguments[3] if len(arguments) > 3 else None)
        return (
            Or(
                *(
                    _near_undefined_region(undefined, variable, target, side)
                    for side in approach_sides(target, direction)
                )
            ),
            false,
        )
    integrand, _variable, low, high = arguments
    if isinstance(integrand, Expr) and isinstance(low, Expr) and isinstance(high, Expr):
        across = span_condition(undefined, variable, low, high)
        term = restriction.term
        if (
            (low.free_symbols or high.free_symbols)
            and isinstance(term, Pow)
            and integrand.has(term)
            and has_unresolved_power_singularities(term, variable, low, high)
        ):
            return across, false
        return across, crossed_poles(restriction, variable, integrand, low, high)
    return false, false


def _near_undefined_region(
    condition: Boolean, variable: Symbol, target: Expr, side: str
) -> Boolean:
    if not any(integer_lattice_operand(relation) is not None for relation in condition.atoms(Rel)):
        return near_condition(condition, variable, target, side)
    coordinate, replacement, _inverse = local_approach(variable, target, side)
    local = condition_at(condition, {variable: replacement})
    reduced = reduce_integer_lattice_region(local, coordinate)
    return near_condition(reduced, coordinate, Integer(0), "+")


def indexed_restriction_indices(
    restriction: DomainRestriction, variable: Symbol, low: SymbolicValue, high: SymbolicValue
) -> list[tuple[Expr, Boolean]]:
    if not (isinstance(low, Expr) and isinstance(high, Expr)):
        return []
    distance = high - low
    reversed_range = indexed_reversed(low, high)
    first, last = (high + 1, low - 1) if reversed_range else (low, high)
    if (
        reversed_range is not None
        and first.is_extended_real is True
        and last.is_extended_real is True
    ):
        reached = And(restriction.condition, Le(first, variable), Le(variable, last))
        if (region := region_condition(restriction.zero)) is not None:
            reached = And(reached, region)
        if reached == false or _condition_points(reached, variable) == S.EmptySet:
            return []
    concrete = (
        (int(first), int(last))
        if isinstance(first, Integer) and isinstance(last, Integer)
        else None
    )
    if isinstance(distance, Integer):
        start, stop = (int(distance) + 1, 0) if reversed_range else (0, int(distance) + 1)
        if stop - start <= _MAX_ENUMERATED_INDICES:
            return [(low + Integer(index), true) for index in range(start, stop)]
    origin = indexed_range_origin(low, high)
    points = restriction_points(
        restriction,
        variable,
        domain=(
            S.Reals
            if origin.is_real is True and restriction.zero.free_symbols <= {variable}
            else S.Complexes
        ),
    )
    if points == S.EmptySet and restriction.zero.free_symbols <= {variable}:
        return []
    if not isinstance(points, FiniteSet):
        if concrete is not None:
            return _real_range_indices(restriction, variable, Range(concrete[0], concrete[1] + 1))
        raise ValueError(_UNCHECKED_RANGE_MESSAGE)
    first_offset = first if first in (oo, -oo) else first - origin
    last_offset = last if last in (oo, -oo) else last - origin
    indices: list[tuple[Expr, Boolean]] = []
    for point in points.args:
        offset = point - origin
        membership = Contains(offset, S.Integers)
        if membership == false:
            continue
        try:
            within = (
                Or(
                    And(Le(first_offset, offset), Le(offset, last_offset)),
                    And(Lt(last_offset, offset), Lt(offset, first_offset)),
                )
                if reversed_range is None
                else And(Le(first_offset, offset), Le(offset, last_offset))
            )
        except TypeError as exception:
            raise ValueError(_UNCHECKED_RANGE_MESSAGE) from exception
        indices.append((point, And(membership, within)))
    return indices


def _real_range_indices(
    restriction: DomainRestriction, variable: Symbol, indices: Range
) -> list[tuple[Expr, Boolean]]:
    reached_anywhere = variable not in restriction.zero.free_symbols
    points = (
        _condition_points(restriction.condition, variable)
        if reached_anywhere
        else restriction_points(restriction, variable, domain=S.Reals)
    )
    inside = points.intersect(indices) if points is not None else None
    found = inside.args if isinstance(inside, FiniteSet) else inside
    if inside == S.EmptySet:
        return []
    if isinstance(found, tuple | Range) and (
        reached_anywhere
        or (found.size if isinstance(found, Range) else len(found)) <= _MAX_ENUMERATED_INDICES
        or variable not in restriction.condition.free_symbols
    ):
        return [(index, true) for index in islice(found, _MAX_ENUMERATED_INDICES)]
    raise ValueError(_UNCHECKED_RANGE_MESSAGE)


def _condition_points(condition: Boolean, variable: Symbol) -> Set | None:
    if condition.free_symbols != {variable}:
        return None
    try:
        return condition.as_set()
    except SYMBOLIC_FAILURES:
        return None
