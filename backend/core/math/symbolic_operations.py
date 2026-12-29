"""SoAI - Symbolic algebra, calculus and matrix operations [backend/core/math/symbolic_operations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING

from sympy import (
    Abs,
    Add,
    Basic,
    Dummy,
    Expr,
    Integer,
    Mul,
    Not,
    Order,
    Piecewise,
    Pow,
    Product,
    Sum,
    Symbol,
    apart,
    cancel,
    expand,
    factor,
    false,
    oo,
    product,
    simplify,
    summation,
    together,
    trigsimp,
    true,
)
from sympy.logic.boolalg import And, Or

from core.math.symbolic_bindings import substitute_symbols, transform_deferred
from core.math.symbolic_complex_admission import complex_numeric_constants
from core.math.symbolic_derivatives import differentiate
from core.math.symbolic_expansion_admission import admit_partial_fraction, admit_symbolic_expansion
from core.math.symbolic_function_endpoints import (
    retained_function_compositions,
    retained_signs_after_transform,
)
from core.math.symbolic_indexed import evaluate_indexed_expression
from core.math.symbolic_indexed_bounds import indexed_identity_condition, nonfinite_indexed_value
from core.math.symbolic_indexed_nonfinite import indexed_nonfinite_condition
from core.math.symbolic_integer_budget import prepare_symbolic_transformation
from core.math.symbolic_integral_operations import integrate_symbolic
from core.math.symbolic_limits import evaluate_limit
from core.math.symbolic_matrices import build_symbolic_matrix_operations
from core.math.symbolic_numeric_evaluation import numeric_symbolic_value
from core.math.symbolic_operation_domains import bound_body_reachability
from core.math.symbolic_parameter_specialization import preserve_parameter_denominators
from core.math.symbolic_products import retained_symbolic_product
from core.math.symbolic_series import expand_series
from core.math.symbolic_solving import solve_equations
from core.math.symbolic_substitution import substitute_value
from core.math.symbolic_undefined import (
    finite_complex_condition,
    has_nonfinite_value,
    reports_undefined,
    undefined_when,
)
from core.math.symbolic_values import (
    require_expression,
    require_single_value,
    require_symbol,
)

if TYPE_CHECKING:
    from core.math.symbolic_values import SymbolicValue

__all__ = ("build_symbolic_operations",)

_MAX_LISTED_TERMS = 64


def build_symbolic_operations() -> dict[str, Callable[..., SymbolicValue]]:
    return {
        "simplify": _simplify,
        "expand": partial(_transform, function=expand),
        "factor": partial(_transform, function=factor),
        "cancel": partial(_transform, function=cancel),
        "together": partial(_transform, function=together),
        "trigsimp": partial(_transform, function=trigsimp),
        "apart": _partial_fractions,
        "solve": solve_equations,
        "subs": partial(
            substitute_value,
            evaluate_integral=integrate_symbolic,
            evaluate_indexed=_complete_indexed,
        ),
        "N": numeric_symbolic_value,
        "diff": differentiate,
        "integrate": integrate_symbolic,
        "limit": evaluate_limit,
        "series": expand_series,
        "summation": partial(_indexed_operation, function=summation),
        "product": partial(_indexed_operation, function=product),
        **build_symbolic_matrix_operations(),
    }


def _simplify(value: SymbolicValue) -> Basic:
    def transform(masked: Basic) -> Basic:
        admitted = prepare_symbolic_transformation(masked, collect_exponent_factors=True)
        admit_symbolic_expansion(admitted)
        return simplify(admitted)

    return _algebra_transform(require_single_value(value, position=1), transform)


def _algebra_transform(value: Basic, function: Callable[[Basic], Basic]) -> Basic:
    opaque = (*complex_numeric_constants(value), *retained_function_compositions(value))
    result = transform_deferred(
        value,
        function,
        preserve_pending=True,
        opaque_values=opaque,
    )
    retained = retained_signs_after_transform(value, result, substitute=substitute_symbols)
    if not retained:
        return result
    return transform_deferred(
        value,
        function,
        preserve_pending=True,
        opaque_values=(*opaque, *retained),
    )


def _transform(value: SymbolicValue, *, function: Callable[[Expr], Expr]) -> Expr:
    def transform(masked: Basic) -> Expr:
        admitted = (
            prepare_symbolic_transformation(masked)
            if function in (expand, factor, cancel)
            else masked
        )
        if function in (expand, factor, cancel):
            admit_symbolic_expansion(admitted, factoring=function is factor)
        return function(require_expression(admitted, position=1))

    return require_expression(
        _algebra_transform(require_expression(value, position=1), transform),
        position=1,
    )


def _partial_fractions(value: SymbolicValue, variable: SymbolicValue | None = None) -> Expr:
    expression = require_expression(value, position=1)
    symbol = require_symbol(variable, position=2) if variable is not None else None
    if symbol is None and len(expression.free_symbols) == 1:
        symbol = next(iter(expression.free_symbols))

    def transform(masked: Basic) -> Expr:
        admitted = require_expression(prepare_symbolic_transformation(masked), position=1)
        admit_symbolic_expansion(admitted)
        if admit_partial_fraction(admitted, symbol):
            return admitted
        return apart(admitted) if symbol is None else apart(admitted, symbol)

    result = require_expression(_algebra_transform(expression, transform), position=1)
    parameters = expression.free_symbols - ({symbol} if symbol is not None else set())
    return preserve_parameter_denominators(result, expression, parameters)


def _indexed_operation(
    value: SymbolicValue,
    index: SymbolicValue,
    low: SymbolicValue,
    high: SymbolicValue,
    *,
    function: Callable[[Expr, tuple[Symbol, Expr, Expr]], Expr],
) -> Expr:
    symbol = require_symbol(index, position=2)
    first = require_expression(low, position=3)
    last = require_expression(high, position=4)
    term = require_expression(value, position=1)
    if (
        function is product
        and not term.has(Order)
        and symbol not in term.free_symbols
        and last - first == oo
    ):
        magnitude = Abs(term)
        if (magnitude - 1).is_negative is True:
            return Integer(0)
        if (
            term.is_finite is True
            and (magnitude - 1).is_nonnegative is True
            and term.is_extended_positive is not True
        ):
            return Product(term, (symbol, first, last))
    if (
        isinstance(first, Integer)
        and isinstance(last, Integer)
        and abs(int(last) - int(first) + 1) <= _MAX_LISTED_TERMS
    ):
        start, stop = int(first), int(last)
        forward = stop >= start - 1
        if not forward:
            start, stop = stop + 1, start - 1
        terms = [
            require_expression(substitute_symbols(term, {symbol: Integer(item)}), position=1)
            for item in range(start, stop + 1)
        ]
        result = Add(*terms) if function is summation else retained_symbolic_product(terms)
        return result if forward else -result if function is summation else 1 / result
    result = evaluate_indexed_expression(term, symbol, first, last, function=function)
    if (
        function is product
        and (first.is_infinite or last.is_infinite)
        and any(power.exp.has(oo, -oo) for power in result.atoms(Pow))
    ):
        return Product(term, (symbol, first, last))
    pending = (
        Sum(term, (symbol, first, last))
        if function is summation
        else Product(term, (symbol, first, last))
    )
    parameters = term.free_symbols - {symbol}
    if parameters:
        result = _preserve_indexed_parameters(result, pending, parameters)
    bound_parameters = first.free_symbols | last.free_symbols
    if (
        bound_parameters
        and result != pending
        and first.is_finite is not True
        and last.is_finite is not True
        and indexed_identity_condition(pending) is None
    ):
        regular_bounds = Or(finite_complex_condition(first), finite_complex_condition(last))
        result = Piecewise((result, regular_bounds), (pending, true))
        parameters.update(bound_parameters)
    if parameters:
        result = preserve_parameter_denominators(result, pending, parameters)
    if reports_undefined(term):
        name, identity = (
            ("summation", Integer(0)) if function is summation else ("product", Integer(1))
        )
        reached = bound_body_reachability(name, (term, symbol, first, last))
        return Piecewise((identity, Not(reached)), (result, true))
    return result


def _preserve_indexed_parameters(
    result: Expr, pending: Sum | Product, parameters: set[Symbol]
) -> Expr:
    if isinstance(result, Piecewise):
        return Piecewise(
            *(
                (_preserve_indexed_parameters(branch.expr, pending, parameters), branch.cond)
                for branch in result.args
            )
        )
    completed = result.xreplace(
        {binding: Dummy("indexed_result") for binding in result.atoms(Sum, Product)}
    )
    if any(
        part.free_symbols & parameters and has_nonfinite_value(part, Sum, Product)
        for part in completed.atoms(Mul, Pow)
    ):
        return pending
    if any(bound.free_symbols for boundary in pending.limits for bound in boundary[1:]):
        regular = And(*(finite_complex_condition(parameter) for parameter in parameters))
        return Piecewise((result, regular), (pending, true))
    return result


def _complete_indexed(pending: Sum | Product) -> Expr:
    if (nonfinite := nonfinite_indexed_value(pending)) is not None:
        return nonfinite
    if pending.free_symbols:
        if len(pending.limits) != 1:
            _symbol, first, last = pending.limits[0]
            if last - first == -1:
                constructor = Sum if isinstance(pending, Sum) else Product
                identity = Integer(0) if isinstance(pending, Sum) else Integer(1)
                return _complete_indexed(constructor(identity, *pending.limits[1:]))
            return pending
        _symbol, first, last = pending.limits[0]
        if last - first != -1 and not (
            isinstance(first, Integer)
            and isinstance(last, Integer)
            and abs(int(last) - int(first) + 1) <= _MAX_LISTED_TERMS
        ):
            condition = indexed_nonfinite_condition(pending)
            return pending if condition == false else undefined_when(pending, condition)
    result = pending.function
    function = summation if isinstance(pending, Sum) else product
    for symbol, first, last in pending.limits:
        result = _indexed_operation(result, symbol, first, last, function=function)
    return result
