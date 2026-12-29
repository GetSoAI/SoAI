"""SoAI - Retain operation semantics under parameter specialization [backend/core/math/symbolic_parameter_specialization.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    Basic,
    Dummy,
    Eq,
    Expr,
    Integer,
    Integral,
    Piecewise,
    Pow,
    Product,
    Sum,
    Symbol,
    arg,
    factor,
    false,
    log,
    simplify,
    true,
)
from sympy.logic.boolalg import And, Boolean, Not, Or, simplify_logic

from core.math.errors import MathExpressionError
from core.math.expression_limits import MAX_PROGRAM_NODES
from core.math.symbolic_bindings import compose_symbol_substitutions, substitute_operation_operands
from core.math.symbolic_factors import certified_nonvanishing, zero_factors
from core.math.symbolic_integer_budget import prepare_symbolic_transformation
from core.math.symbolic_polynomial_coefficients import sparse_polynomial_coefficients
from core.math.symbolic_undefined import has_nonfinite_value, term_reachability, undefined_branches
from core.math.symbolic_values import (
    SYMBOLIC_FAILURES,
    UNEVALUATED_SYMBOLIC_TYPES,
    require_expression,
    scoped_arguments,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from core.math.symbolic_values import SymbolicValue

    type IntegralPoleProjector = Callable[[Integral, frozenset[Symbol]], Boolean]

__all__ = (
    "introduced_parameter_poles",
    "parameter_pole_difference",
    "parameter_poles",
    "preserve_parameter_denominators",
    "retained_operation_at",
)


def introduced_parameter_poles(
    result: Expr,
    original: Basic,
    parameters: set[Symbol],
    *,
    integral_poles: IntegralPoleProjector | None = None,
) -> Boolean:
    introduced = parameter_pole_difference(
        result, original, parameters, integral_poles=integral_poles
    )
    if introduced == false:
        return false
    prepared = _prepare_parameter_rewrite(introduced)
    if prepared is None:
        return introduced
    try:
        settled = simplify(prepared)
    except SYMBOLIC_FAILURES:
        return introduced
    if not isinstance(settled, Boolean):
        raise ValueError("the exceptional parameter conditions could not be determined")
    return settled


def parameter_pole_difference(
    result: Basic,
    original: Basic,
    parameters: set[Symbol],
    *,
    integral_poles: IntegralPoleProjector | None = None,
) -> Boolean:
    if not parameters or result == original:
        return false
    return simplify_logic(
        And(
            parameter_poles(result, parameters, integral_poles=integral_poles),
            Not(parameter_poles(original, parameters, integral_poles=integral_poles)),
        ),
        deep=False,
    )


def preserve_parameter_denominators(
    result: Expr,
    original: Expr,
    parameters: set[Symbol],
    *,
    integral_poles: IntegralPoleProjector | None = None,
) -> Expr:
    exceptional = introduced_parameter_poles(
        result, original, parameters, integral_poles=integral_poles
    )
    return Piecewise((original, exceptional), (result, true))


def parameter_poles(
    value: Basic,
    parameters: set[Symbol],
    *,
    integral_poles: IntegralPoleProjector | None = None,
) -> Boolean:
    conditions: list[Boolean] = []
    pending: list[tuple[Basic, Boolean, frozenset[Symbol]]] = [(value, true, frozenset(parameters))]
    visited: set[tuple[Basic, Boolean, frozenset[Symbol]]] = set()
    while pending:
        current, reached, visible = pending.pop()
        if reached == false or (current, reached, visible) in visited:
            continue
        visited.add((current, reached, visible))
        if (
            isinstance(current, Integral)
            and integral_poles is not None
            and all(len(boundary) == 3 for boundary in current.limits)
        ):
            conditions.append(And(reached, integral_poles(current, visible)))
            continue
        if isinstance(current, Piecewise):
            for branch in current.args:
                pending.append((branch.cond, reached, visible))
                pending.append((branch.expr, And(reached, branch.cond), visible))
                reached = And(reached, Not(branch.cond))
            continue
        singular: Expr | None = None
        if isinstance(current, Pow) and current.exp.is_negative is True:
            singular = current.base
        elif isinstance(current, log | arg):
            argument = require_expression(current.args[0], position=1)
            if not certified_nonvanishing(argument, visible):
                singular = argument
        if singular is not None:
            factored = (
                singular
                if isinstance(current, log | arg)
                else _factor_parameter_singularity(singular)
            )
            conditions.extend(
                And(reached, Eq(denominator, Integer(0)))
                for denominator in zero_factors(factored)
                if denominator.free_symbols
                and denominator.free_symbols <= visible
                and denominator.is_zero is not False
            )
        pending.extend(
            (argument, reached, scope) for argument, scope in scoped_arguments(current, visible)
        )
    return Or(*conditions)


def retained_operation_at(
    term: Expr,
    bindings: tuple[tuple[Symbol, Expr], ...],
    point: Mapping[Symbol, Expr],
    substitute_binding: Callable[[Expr], SymbolicValue] | None,
    preserved_value: Basic | None = None,
) -> Expr:
    composed = compose_symbol_substitutions(term.free_symbols, bindings, point)
    preserved = substitute_operation_operands(term, dict(composed))
    retained_operations: set[Sum | Product] = preserved.atoms(Sum, Product)
    if substitute_binding is None or not any(
        has_nonfinite_value(operation.function, *UNEVALUATED_SYMBOLIC_TYPES)
        or any(has_nonfinite_value(bound) for limits in operation.limits for bound in limits[1:])
        for operation in retained_operations
    ):
        return preserved
    completed = substitute_binding(substitute_operation_operands(term, dict(bindings)))
    preserved = completed if isinstance(completed, Expr) else preserved
    undefined = undefined_branches(preserved)
    operations: set[Sum | Product] = preserved.atoms(Sum, Product)
    for pending in operations:
        if not has_nonfinite_value(pending.function, *UNEVALUATED_SYMBOLIC_TYPES):
            continue
        reached = term_reachability(preserved, pending, include_conditions=False)
        retained = (
            term_reachability(preserved_value, pending, include_conditions=False)
            if preserved_value is not None
            else false
        )
        if reached != retained and And(reached, Not(undefined), Not(retained)) != false:
            raise ValueError(
                "The nonfinite substitution could not be certified for the retained indexed operation; simplify its terms or bind remaining parameters first"
            )
    return preserved


def _factor_parameter_singularity(value: Expr) -> Expr:
    prepared = _prepare_parameter_rewrite(value)
    if prepared is None:
        return value
    try:
        return factor(require_expression(prepared, position=1))
    except SYMBOLIC_FAILURES:
        return value


def _prepare_parameter_rewrite(value: Basic) -> Basic | None:
    try:
        prepared = prepare_symbolic_transformation(value)
        remaining = MAX_PROGRAM_NODES
        for power in prepared.atoms(Pow):
            if isinstance(power.exp, Integer):
                extent = abs(int(power.exp)) + 1
                if extent > remaining:
                    return None
                remaining //= extent
        pending = [prepared]
        coordinate = Dummy("parameter_rewrite")
        while pending:
            current = pending.pop()
            if isinstance(current, Expr):
                sparse_polynomial_coefficients(current, coordinate)
            else:
                pending.extend(current.args)
        return prepared
    except (MathExpressionError, *SYMBOLIC_FAILURES):
        return None
