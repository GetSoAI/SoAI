"""SoAI - Bounded finite symbolic sums and products [backend/core/math/symbolic_indexed.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    Add,
    Dummy,
    Expr,
    I,
    Integer,
    Order,
    Piecewise,
    Pow,
    Product,
    Sum,
    exp,
    false,
    nan,
    oo,
    simplify,
    summation,
    zoo,
)

from core.math.expression_limits import MAX_PROGRAM_NODES, MAX_RESULT_TEXT_CHARS
from core.math.symbolic_binding_domains import indexed_restriction_indices
from core.math.symbolic_bindings import substitute_symbols, transform_deferred
from core.math.symbolic_complex_expansion import complex_power_expansion_is_bounded
from core.math.symbolic_domain import region_restriction
from core.math.symbolic_indexed_bounds import (
    indexed_reversed,
    nonfinite_indexed_value,
    polynomial_tail,
    rational_tail_sum,
)
from core.math.symbolic_indexed_nonfinite import indexed_nonfinite_condition
from core.math.symbolic_integer_budget import prepare_symbolic_transformation
from core.math.symbolic_polynomial_coefficients import real_exponential_coefficients
from core.math.symbolic_products import retained_symbolic_product
from core.math.symbolic_undefined import has_nonfinite_value, term_reachability, undefined_when
from core.math.symbolic_values import UNEVALUATED_SYMBOLIC_TYPES, require_expression

if TYPE_CHECKING:
    from collections.abc import Callable

    from sympy import Symbol

__all__ = ("evaluate_indexed_expression", "indexed_operation_needs_deferral")


def evaluate_indexed_expression(
    term: Expr,
    symbol: Symbol,
    first: Expr,
    last: Expr,
    *,
    function: Callable[[Expr, tuple[Symbol, Expr, Expr]], Expr],
) -> Expr:
    constructor = Sum if function is summation else Product
    pending = constructor(term, (symbol, first, last))
    if (nonfinite := nonfinite_indexed_value(pending)) is not None:
        return nonfinite
    count = last - first + 1
    infinite = first in (oo, -oo) or last in (oo, -oo)
    reversed_range = indexed_reversed(first, last)
    if infinite and (first.free_symbols or last.free_symbols or reversed_range is None):
        return pending
    if (infinite or isinstance(count, Integer) and count != 0) and reversed_range:
        result = evaluate_indexed_expression(term, symbol, last + 1, first - 1, function=function)
        if infinite and result.has(Sum, Product):
            return pending
        if infinite and function is not summation and result.is_zero is True:
            signed, _coordinate = _index_coordinate(term, symbol, last + 1, first - 1)
            return oo if signed.is_positive is True else pending
        return -result if function is summation else 1 / result
    if first == -oo:
        if last == oo:
            if term.free_symbols - {symbol}:
                return pending
            left = evaluate_indexed_expression(term, symbol, -oo, Integer(-1), function=function)
            right = evaluate_indexed_expression(term, symbol, Integer(0), oo, function=function)
            if left.has(Sum, Product) or right.has(Sum, Product):
                return pending
            return (
                require_expression(simplify(left + right), position=1)
                if function is summation
                else retained_symbolic_product([left, right])
            )
        reflected = require_expression(substitute_symbols(term, {symbol: -symbol}), position=1)
        result = evaluate_indexed_expression(reflected, symbol, -last, oo, function=function)
        return pending if result.has(Sum, Product) else result
    if first == 0 and last == oo and term.has(Piecewise) and not term.free_symbols - {symbol}:
        tail = evaluate_indexed_expression(term, symbol, Integer(1), oo, function=function)
        if tail.has(Sum, Product):
            return pending
        head = require_expression(substitute_symbols(term, {symbol: first}), position=1)
        return head + tail if function is summation else retained_symbolic_product([head, tail])
    if function is not summation and last == oo and first.is_positive is True:
        if (
            isinstance(term, Pow)
            and term.base == symbol
            and term.exp.is_negative is True
            and not term.exp.free_symbols
        ):
            return Integer(0)
    if function is summation and last == oo and first.is_real is True and first.is_finite is True:
        if (divergence := polynomial_tail(term, symbol)) is not None:
            return divergence
        if (coefficients := real_exponential_coefficients(term, symbol)) is not None:
            offset, slope = coefficients
            if slope.is_negative is True:
                return exp(offset + slope * first) / (1 - exp(slope))
            if slope.is_nonnegative is True:
                return oo
    if isinstance(count, Integer):
        if count == 0:
            return Integer(0) if function is summation else Integer(1)
        if (
            first.is_finite is True
            and last.is_finite is True
            and not term.free_symbols - {symbol}
            and has_nonfinite_value(term, *UNEVALUATED_SYMBOLIC_TYPES)
        ):
            if count <= MAX_PROGRAM_NODES:
                return _enumerated_result(term, symbol, first, int(count), function=function)
            signed, coordinate = _index_coordinate(term, symbol, first, last)
            if coordinate not in signed.free_symbols:
                if function is summation:
                    return count * signed
                if signed in (zoo, nan) or _nonfinite_components(signed) is not None:
                    return signed**count
            if function is summation:
                completed = _sum_nonfinite_components(signed, coordinate, first, last)
                if completed is not None:
                    return completed
            condition = indexed_nonfinite_condition(pending)
            return pending if condition == false else undefined_when(pending, condition)
        if last.is_negative is True:
            return evaluate_indexed_expression(
                require_expression(substitute_symbols(term, {symbol: -symbol}), position=1),
                symbol,
                -last,
                -first,
                function=function,
            )
    if term.has(Order):
        if (
            function is summation
            and isinstance(count, Integer)
            and not (first.free_symbols or last.free_symbols or symbol in term.free_symbols)
            and all(symbol not in remainder.variables for remainder in term.atoms(Order))
        ):
            return count * term
        if _remainder_needs_deferral(term, symbol, first, last):
            return pending
    prepared = require_expression(
        prepare_symbolic_transformation(term, collect_exponent_factors=True), position=1
    )
    if function is not summation and _uncertified_principal_powers(prepared, symbol):
        prepared, coordinate = _index_coordinate(prepared, symbol, first, last)
        if _uncertified_principal_powers(prepared, coordinate):
            if isinstance(count, Integer) and count <= MAX_RESULT_TEXT_CHARS:
                return _enumerated_result(term, symbol, first, int(count), function=function)
            return Product(term, (symbol, first, last))
        prepared = require_expression(
            substitute_symbols(prepared, {coordinate: symbol}), position=1
        )
    if not isinstance(count, Integer):
        result = function(prepared, (symbol, first, last))
        if result == nan and function is summation and last == oo and not has_nonfinite_value(term):
            certified = rational_tail_sum(prepared, symbol, first)
            return pending if certified is None else certified
        return result
    origin = Dummy(
        "indexed_origin",
        **{
            name: value
            for name, value in (
                ("integer", first.is_integer),
                ("real", first.is_real),
                ("positive", first.is_positive),
                ("negative", first.is_negative),
                ("zero", first.is_zero),
            )
            if value is not None
        },
    )
    length = Dummy("indexed_length", integer=True, positive=True)
    staged = function(
        prepared,
        (symbol, origin, origin + length - 1),
    )
    within_enumeration_budget = count <= MAX_RESULT_TEXT_CHARS
    concrete_enumeration = (
        within_enumeration_budget and not first.free_symbols and not last.free_symbols
    )
    try:
        result = require_expression(
            transform_deferred(
                staged,
                lambda masked: simplify(
                    prepare_symbolic_transformation(masked, collect_exponent_factors=True)
                ),
                preserve_pending=True,
            ),
            position=1,
        )
    except TypeError:
        if not concrete_enumeration:
            raise
    else:
        if not within_enumeration_budget or not result.has(Sum, Product):
            boundaries: dict[Symbol, Expr] = {origin: first, length: count}
            concrete = require_expression(
                substitute_symbols(result, boundaries, simultaneous=True), position=1
            )
            if not concrete_enumeration or complex_power_expansion_is_bounded(concrete):
                return concrete
    return _enumerated_result(term, symbol, first, int(count), function=function)


def _enumerated_result(
    term: Expr,
    symbol: Symbol,
    first: Expr,
    count: int,
    *,
    function: Callable[[Expr, tuple[Symbol, Expr, Expr]], Expr],
) -> Expr:
    terms = [
        require_expression(substitute_symbols(term, {symbol: first + offset}), position=1)
        for offset in range(count)
    ]
    return Add(*terms) if function is summation else retained_symbolic_product(terms)


def _sum_nonfinite_components(
    term: Expr, coordinate: Symbol, first: Expr, last: Expr
) -> Expr | None:
    parts = _nonfinite_components(term)
    if parts is None:
        return None
    totals: list[Expr] = []
    for component in parts:
        if component in (oo, -oo):
            totals.append(component)
            continue
        total = evaluate_indexed_expression(component, coordinate, first, last, function=summation)
        if total.has(*UNEVALUATED_SYMBOLIC_TYPES) or total.is_finite is not True:
            return None
        totals.append(total)
    return totals[0] + I * totals[1]


def _nonfinite_components(term: Expr) -> tuple[Expr, Expr] | None:
    if term.has(Piecewise, *UNEVALUATED_SYMBOLIC_TYPES) or not complex_power_expansion_is_bounded(
        term
    ):
        return None
    real, imaginary = term.as_real_imag()
    if not any(component in (oo, -oo) for component in (real, imaginary)) or not all(
        component in (oo, -oo) or component.is_finite is True for component in (real, imaginary)
    ):
        return None
    return real, imaginary


def indexed_operation_needs_deferral(value: Sum | Product) -> bool:
    return value.function.has(Order) or any(
        isinstance(count := last - first + 1, Integer)
        and abs(count) > MAX_RESULT_TEXT_CHARS
        or isinstance(value, Product)
        and _uncertified_principal_powers(value.function, symbol)
        for symbol, first, last in value.limits
    )


def _remainder_needs_deferral(term: Expr, symbol: Symbol, first: Expr, last: Expr) -> bool:
    for remainder in term.atoms(Order):
        reached = term_reachability(term, remainder, include_conditions=False, opaque_deferred=True)
        if reached == false:
            continue
        if symbol not in reached.free_symbols:
            return True
        try:
            indices = indexed_restriction_indices(region_restriction(reached), symbol, first, last)
        except ValueError:
            return True
        if any(condition != false for _index, condition in indices):
            return True
    return False


def _index_coordinate(term: Expr, symbol: Symbol, first: Expr, last: Expr) -> tuple[Expr, Symbol]:
    assumptions: dict[str, bool] = {}
    if first.is_integer is True:
        assumptions["integer"] = True
    elif first.is_real is True:
        assumptions["real"] = True
    if first.is_positive is True and (
        last.is_extended_positive is True or (last - first).is_nonnegative is True
    ):
        assumptions["positive"] = True
    elif first.is_nonnegative is True and (
        last.is_nonnegative is True or (last - first).is_nonnegative is True
    ):
        assumptions["nonnegative"] = True
    elif last.is_negative is True and (
        first.is_negative is True or (last - first).is_nonnegative is True
    ):
        assumptions["negative"] = True
    if not assumptions:
        return term, symbol
    coordinate = Dummy(symbol.name, **assumptions)
    return (
        require_expression(substitute_symbols(term, {symbol: coordinate}), position=1),
        coordinate,
    )


def _uncertified_principal_powers(term: Expr, symbol: Symbol) -> bool:
    if symbol not in term.free_symbols:
        return False
    return any(
        symbol in power.base.free_symbols
        and power.exp.is_integer is not True
        and power.base.is_positive is not True
        and not (power.base.is_nonnegative is True and power.exp.is_positive is True)
        for power in term.atoms(Pow)
    )
