"""SoAI - Capture-free symbolic substitution and deferred binder completion [backend/core/math/symbolic_substitution.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    Basic,
    Derivative,
    Expr,
    Integer,
    Integral,
    Limit,
    Order,
    Product,
    Subs,
    Sum,
    Symbol,
    true,
)

from core.math.symbolic_bindings import complete_deferred, prepare_substitution, substitute_symbols
from core.math.symbolic_derivatives import differentiate
from core.math.symbolic_integer_budget import substitute_with_integer_budget
from core.math.symbolic_integral_completion import complete_integral, integral_needs_completion
from core.math.symbolic_limits import evaluate_limit
from core.math.symbolic_undefined import has_nonfinite_value, term_reachability
from core.math.symbolic_values import (
    UNEVALUATED_SYMBOLIC_TYPES,
    SymbolicOutcome,
    require_expression,
    require_single_value,
    require_symbol,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from core.math.symbolic_integral_completion import IntegralEvaluator
    from core.math.symbolic_values import SymbolicValue

    type IndexedEvaluator = Callable[[Sum | Product], Expr]

__all__ = ("substitute_value",)


def substitute_value(
    value: SymbolicValue,
    variable: SymbolicValue,
    replacement: SymbolicValue,
    *,
    evaluate_integral: IntegralEvaluator,
    evaluate_indexed: IndexedEvaluator,
) -> Basic | SymbolicOutcome:
    def complete(binding: Integral | Sum | Product) -> Expr:
        if isinstance(binding, Integral):
            return complete_integral(binding, evaluate_integral)
        return evaluate_indexed(binding)

    target = require_single_value(value, position=1)
    symbol = require_symbol(variable, position=2)
    point = require_expression(replacement, position=3)
    target = prepare_substitution(target, symbol, point)
    result = substitute_symbols(target, {symbol: point})
    result = result.xreplace(
        {remainder: Integer(0) for remainder in result.atoms(Order) if remainder.expr == 0}
    )
    completed: dict[Basic, Basic] = {}
    for pending in _ordered_bindings(target):
        if symbol not in pending.free_symbols and not (
            isinstance(pending, Sum | Product)
            and not pending.free_symbols
            and has_nonfinite_value(pending.function)
        ):
            continue
        if isinstance(pending, Integral) and not integral_needs_completion(pending, symbol, point):
            continue
        bound = substitute_symbols(pending, {symbol: point})
        concrete = complete_deferred(bound, completed)
        if not isinstance(concrete, Integral | Sum | Product) or not result.has(concrete):
            continue
        if (
            isinstance(concrete, Integral)
            and concrete.free_symbols
            and term_reachability(result, concrete) != true
        ):
            continue
        value = complete(concrete)
        result = complete_deferred(result, {concrete: value})
        completed[bound] = value
    differentiated = _complete_derivatives(result)
    if differentiated == result:
        return _complete_limits(result)
    existing = result.atoms(Integral, Sum, Product)
    completed = {}
    for pending in _ordered_bindings(differentiated):
        if pending in existing or pending.free_symbols:
            continue
        concrete = complete_deferred(pending, completed)
        if not isinstance(concrete, Integral | Sum | Product):
            continue
        completed[pending] = complete(concrete)
    return _complete_limits(complete_deferred(differentiated, completed))


def _ordered_bindings(value: Basic) -> list[Integral | Sum | Product]:
    return sorted(
        value.atoms(Integral, Sum, Product),
        key=lambda binding: len(binding.atoms(Integral, Sum, Product)),
    )


def _complete_limits(value: Basic) -> Basic | SymbolicOutcome:
    completed: dict[Basic, Basic] = {}
    for original in sorted(value.atoms(Limit), key=lambda item: len(item.atoms(Limit))):
        pending = complete_deferred(original, completed)
        if not isinstance(pending, Limit) or pending.free_symbols:
            continue
        if term_reachability(value, pending) != true:
            continue
        expression, coordinate, endpoint, direction = pending.args
        result = evaluate_limit(
            require_expression(expression, position=1),
            require_symbol(coordinate, position=2),
            require_expression(endpoint, position=3),
            None if str(direction) == "+-" else Integer(1 if str(direction) == "+" else -1),
        )
        if isinstance(result, SymbolicOutcome) and value == pending:
            return result
        replacement = require_single_value(result, position=1)
        value = complete_deferred(value, {pending: replacement})
        completed[original] = replacement
    return value


def _complete_derivatives(value: Basic) -> Basic:
    for bound in sorted(value.atoms(Subs), key=lambda item: len(item.atoms(Subs))):
        derivative = bound.expr
        if not isinstance(derivative, Derivative) or len(derivative.variable_count) != 1:
            continue
        coordinate, count = derivative.variable_count[0]
        if not isinstance(coordinate, Symbol):
            continue
        bindings = {
            require_symbol(variable, position=2): require_expression(endpoint, position=3)
            for variable, endpoint in zip(bound.variables, bound.point, strict=True)
        }
        parameters = {
            variable: point for variable, point in bindings.items() if variable != coordinate
        }
        if any(coordinate in point.free_symbols for point in parameters.values()):
            continue
        expression = require_expression(
            substitute_symbols(derivative.expr, parameters, simultaneous=True), position=1
        )
        if expression.free_symbols - {coordinate}:
            continue
        result = differentiate(expression, coordinate, count, at=bindings.get(coordinate))
        replacement: dict[Basic, Basic] = {bound: result}
        value = substitute_with_integer_budget(value, replacement, simultaneous=True)
    completed: dict[Basic, Basic] = {}
    for original in sorted(value.atoms(Derivative), key=lambda item: len(item.atoms(Derivative))):
        pending = complete_deferred(original, completed)
        if not isinstance(pending, Derivative):
            continue
        coordinates = {coordinate for coordinate, _count in pending.variable_count}
        if pending.expr.free_symbols - coordinates or not all(
            isinstance(coordinate, Symbol) for coordinate in coordinates
        ):
            continue
        result = require_expression(pending.expr, position=1)
        for coordinate, count in pending.variable_count:
            result = differentiate(result, require_symbol(coordinate, position=2), count)
        if pending not in result.atoms(Derivative):
            value = complete_deferred(value, {pending: result})
            completed[original] = result
    for bound in sorted(value.atoms(Subs), key=lambda item: len(item.atoms(Subs))):
        if bound.expr.has(*UNEVALUATED_SYMBOLIC_TYPES) or not all(
            isinstance(coordinate, Symbol) for coordinate in bound.variables
        ):
            continue
        point = {
            require_symbol(coordinate, position=2): require_expression(endpoint, position=3)
            for coordinate, endpoint in zip(bound.variables, bound.point, strict=True)
        }
        substituted = substitute_symbols(bound.expr, point, simultaneous=True)
        replacement = {bound: substituted}
        value = substitute_with_integer_budget(value, replacement, simultaneous=True)
    return value
