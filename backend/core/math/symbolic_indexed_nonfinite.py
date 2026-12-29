"""SoAI - Bounded reached-term certificates for nonfinite indexed operations [backend/core/math/symbolic_indexed_nonfinite.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import Add, Integer, Mul, Ne, Product, Sum, false, nan, oo, true, zoo
from sympy.logic.boolalg import And, Or

from core.math.expression_limits import MAX_PROGRAM_NODES
from core.math.symbolic_binding_domains import indexed_restriction_indices
from core.math.symbolic_bindings import substitute_operation_operands
from core.math.symbolic_domain import region_restriction
from core.math.symbolic_products import retained_symbolic_product
from core.math.symbolic_undefined import (
    expression_value_nodes,
    has_nonfinite_value,
    term_reachability,
    undefined_branches,
)
from core.math.symbolic_values import UNEVALUATED_SYMBOLIC_TYPES, DomainRestriction

if TYPE_CHECKING:
    from sympy import Expr, Symbol
    from sympy.logic.boolalg import Boolean

__all__ = ("indexed_nonfinite_condition",)


def indexed_nonfinite_condition(value: Sum | Product) -> Boolean:
    if len(value.limits) != 1 or not has_nonfinite_value(
        value.function, *UNEVALUATED_SYMBOLIC_TYPES
    ):
        return false
    variable, low, high = value.limits[0]
    conditions: list[Boolean] = []
    count = high - low + 1
    endpoints: list[tuple[Expr, Boolean]] = []
    if isinstance(count, Integer) and abs(count) > 1:
        first, last = (low, high) if count > 0 else (high + 1, low - 1)
        endpoints = [(first, true), (last, true)]
        selected = (
            substitute_operation_operands(value.function, {variable: first}),
            substitute_operation_operands(value.function, {variable: last}),
        )
        if (condition := _undefined_combination(value, selected)) == true:
            return true
        conditions.append(condition)
    for operand in expression_value_nodes(value.function, *UNEVALUATED_SYMBOLIC_TYPES):
        if not isinstance(operand, Mul):
            continue
        coefficient, factor = operand.as_coeff_Mul()
        if coefficient not in (oo, -oo, zoo):
            continue
        restriction = DomainRestriction(term=operand, zero=factor)
        for index, reached in indexed_restriction_indices(restriction, variable, low, high):
            selected_value = substitute_operation_operands(value.function, {variable: index})
            condition = And(reached, undefined_branches(selected_value))
            if condition == true:
                return true
            conditions.append(condition)
    candidates = endpoints
    if isinstance(value, Product):
        zero_region = term_reachability(
            value.function, Integer(0), include_conditions=False, opaque_deferred=True
        )
        candidates = _reached_indices(zero_region, variable, low, high, endpoints)
        condition = _paired_condition(value, variable, candidates, endpoints)
        if condition == true:
            return true
        conditions.append(condition)
    nonfinite_region = Or(
        *(
            term_reachability(
                value.function, constant, include_conditions=False, opaque_deferred=True
            )
            for constant in (oo, -oo, zoo)
        )
    )
    nonfinite = _reached_indices(nonfinite_region, variable, low, high, endpoints)
    conditions.append(
        _paired_condition(
            value, variable, nonfinite if isinstance(value, Sum) else candidates, nonfinite
        )
    )
    return Or(*conditions)


def _paired_condition(
    value: Sum | Product,
    variable: Symbol,
    first: list[tuple[Expr, Boolean]],
    second: list[tuple[Expr, Boolean]],
) -> Boolean:
    conditions: list[Boolean] = []
    selected: dict[Expr, Expr] = {}
    attempts = 0
    for index, index_guard in first:
        for other, other_guard in second:
            if attempts >= MAX_PROGRAM_NODES:
                return Or(*conditions)
            attempts += 1
            reached = And(index_guard, other_guard, Ne(index, other))
            if reached == false:
                continue
            for location in (index, other):
                if location not in selected:
                    selected[location] = substitute_operation_operands(
                        value.function, {variable: location}
                    )
            condition = And(
                reached, _undefined_combination(value, (selected[index], selected[other]))
            )
            if condition == true:
                return true
            conditions.append(condition)
    return Or(*conditions)


def _undefined_combination(value: Sum | Product, terms: tuple[Expr, Expr]) -> Boolean:
    if isinstance(value, Sum):
        return undefined_branches(Add(*terms))
    return term_reachability(
        retained_symbolic_product(terms), nan, include_conditions=False, opaque_deferred=True
    )


def _reached_indices(
    condition: Boolean,
    variable: Symbol,
    low: Expr,
    high: Expr,
    endpoints: list[tuple[Expr, Boolean]],
) -> list[tuple[Expr, Boolean]]:
    if condition == false:
        return []
    if variable not in condition.free_symbols:
        return [(index, And(reached, condition)) for index, reached in endpoints]
    return indexed_restriction_indices(region_restriction(condition), variable, low, high)
