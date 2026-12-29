"""SoAI - Exact antiderivative checks across singularities [backend/core/math/symbolic_integral_checks.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import partial
from operator import sub
from typing import TYPE_CHECKING

from sympy import (
    Abs,
    AccumBounds,
    Add,
    And,
    Dummy,
    Ei,
    Expr,
    Float,
    I,
    Integer,
    Integral,
    Interval,
    Limit,
    Max,
    Min,
    Mul,
    Piecewise,
    Pow,
    Product,
    Sum,
    acos,
    acosh,
    asin,
    asinh,
    atan,
    atan2,
    atanh,
    cancel,
    ceiling,
    default_sort_key,
    expint,
    floor,
    log,
    nan,
    oo,
    sign,
    true,
    zoo,
)

from core.math.symbolic_bindings import substitute_symbols
from core.math.symbolic_branch_cuts import branch_cut_points
from core.math.symbolic_complex_admission import admitted_complex_components
from core.math.symbolic_complex_expansion import ComplexDecompositionLimit
from core.math.symbolic_expansion_admission import admit_dense_polynomial, admit_symbolic_expansion
from core.math.symbolic_exponential_integrals import (
    exponential_component_difference,
    exponential_integral_components,
    exponential_integral_rotation,
    resolve_exponential_integral_constants,
)
from core.math.symbolic_integer_budget import prepare_symbolic_transformation
from core.math.symbolic_integral_singularities import (
    UNCHECKED_INTEGRAL_MESSAGE,
    integral_singular_points,
)
from core.math.symbolic_integration import integrate_expression
from core.math.symbolic_limit_parameters import arithmetic_parameters
from core.math.symbolic_limits import limit_of
from core.math.symbolic_piecewise_forms import is_real_valued, real_piecewise
from core.math.symbolic_spans import span_contains
from core.math.symbolic_undefined import finite_complex_condition
from core.math.symbolic_values import (
    SYMBOLIC_FAILURES,
    UNEVALUATED_SYMBOLIC_TYPES,
    require_expression,
)

if TYPE_CHECKING:
    from sympy import Symbol

__all__ = (
    "checked_integral",
    "has_unresolved_branch_parameters",
    "has_unresolved_integral_coefficients",
    "integral_branches",
)


def has_unresolved_branch_parameters(
    integrand: Expr, symbol: Symbol, *, parameters: set[Symbol] | None = None
) -> bool:
    if parameters is None:
        parameters = integrand.free_symbols - {symbol}
    if not parameters or symbol not in integrand.free_symbols:
        return False
    coordinate = Dummy(symbol.name)
    integrand = require_expression(substitute_symbols(integrand, {symbol: coordinate}), position=1)
    return any(
        argument.free_symbols & parameters and not is_real_valued(argument, coordinate)
        for branch in integral_branches(integrand, coordinate)
        for argument in branch.args
        if isinstance(argument, Expr)
    )


def integral_branches(integrand: Expr, symbol: Symbol) -> list[Expr]:
    branches: list[Expr] = [
        *integrand.atoms(
            Abs, sign, Min, Max, floor, ceiling, log, asin, acos, atan, atan2, asinh, acosh, atanh
        ),
        *(
            power
            for power in integrand.atoms(Pow)
            if power.exp.is_number and power.exp.is_integer is False
        ),
    ]
    return [branch for branch in branches if symbol in branch.free_symbols]


def has_unresolved_integral_coefficients(
    integrand: Expr, symbol: Symbol, *, parameters: set[Symbol] | None = None
) -> bool:
    if parameters is None:
        parameters = integrand.free_symbols - {symbol}
    if not parameters:
        return False
    pending = [integrand]
    visited: set[Expr] = set()
    while pending:
        term = pending.pop()
        if term in visited:
            continue
        visited.add(term)
        coefficient, _varying = term.as_independent(symbol, as_Add=False)
        if coefficient.free_symbols & parameters:
            return True
        if isinstance(term, Add | Mul):
            pending.extend(argument for argument in term.args if isinstance(argument, Expr))
        elif isinstance(term, Pow) and term.exp.is_integer is True and term.exp.is_positive is True:
            pending.append(term.base)
    return False


def checked_integral(
    result: Expr,
    integrand: Expr,
    symbol: Symbol,
    low: Expr,
    high: Expr,
    *,
    branch_points: tuple[Expr, ...] = (),
    original: Integral | None = None,
) -> Expr:
    original = original if original is not None else Integral(integrand, (symbol, low, high))
    if (
        not result.has(Integral, Sum, Product, Piecewise)
        and result.has(oo, -oo, zoo, nan)
        and has_unresolved_integral_coefficients(integrand, symbol)
    ):
        return original
    unresolved = result.has(Integral)
    if unresolved and not branch_points and not integrand.is_rational_function(symbol):
        return _real_divergence(result, integrand, symbol, low, high)
    try:
        points = sorted(
            set(integral_singular_points(integrand, symbol, low, high)) | set(branch_points),
            key=default_sort_key,
        )
        parameters = (integrand.free_symbols | low.free_symbols | high.free_symbols) - {symbol}
        real_path = low.is_extended_real is True and high.is_extended_real is True
        if not points and (integrand.is_polynomial(symbol) or not real_path):
            return _real_divergence(result, integrand, symbol, low, high)
        primitive = integrate_expression(real_piecewise(integrand, symbol), symbol)
        if primitive.has(Integral):
            if not points:
                return _real_divergence(result, integrand, symbol, low, high)
            raise ValueError(UNCHECKED_INTEGRAL_MESSAGE)
        if not real_path:
            return (
                _parameter_integral(
                    result, primitive, integrand, symbol, low, high, points, original
                )
                if parameters and points
                else result
            )
        points = sorted(
            set(points)
            | set(
                branch_cut_points(
                    primitive, symbol, domain=Interval(Min(low, high), Max(low, high))
                )
            ),
            key=default_sort_key,
        )
        if not points and not primitive.has(Ei, expint):
            return _real_divergence(result, integrand, symbol, low, high)
        if parameters:
            return _parameter_integral(
                result, primitive, integrand, symbol, low, high, points, original
            )
        ascending = (high - low).is_extended_positive
        if ascending is None:
            raise ValueError(UNCHECKED_INTEGRAL_MESSAGE)
        start, end = (low, high) if ascending else (high, low)
        inside = [
            point
            for point in points
            if (point - start).is_extended_positive and (end - point).is_extended_positive
        ]
        inside.sort()
        bounds = [start, *inside, end]
        pieces: list[Expr] = []
        for first, last in zip(bounds, bounds[1:], strict=False):
            pieces.append(_primitive_difference(primitive, symbol, first, last))
        corrected = Add(*pieces)
        return _real_divergence(
            corrected if ascending else -corrected, integrand, symbol, low, high
        )
    except SYMBOLIC_FAILURES:
        if not unresolved:
            raise
        return result


def _parameter_integral(
    result: Expr,
    primitive: Expr,
    integrand: Expr,
    symbol: Symbol,
    low: Expr,
    high: Expr,
    points: list[Expr],
    original: Integral,
) -> Expr:
    parameters = arithmetic_parameters(integrand, symbol, low, high)
    approached = partial(limit_of, finite_parameters=parameters)
    jumps: list[tuple[Expr, Expr]] = []
    for point in points:
        below = require_expression(approached(primitive, symbol, point, "-"), position=1)
        above = require_expression(approached(primitive, symbol, point, "+"), position=1)
        if symbol in below.free_symbols | above.free_symbols or any(
            side.has(Limit, AccumBounds) for side in (below, above)
        ):
            raise ValueError(UNCHECKED_INTEGRAL_MESSAGE)
        if below != above and not any(side.has(oo, -oo, zoo, nan) for side in (below, above)):
            jumps.append((point, below - above))
    if not jumps and not result.has(Integral):
        corrected = _real_divergence(result, integrand, symbol, low, high)
    else:
        ascending = (high - low).is_extended_positive
        if ascending is None:
            raise ValueError(UNCHECKED_INTEGRAL_MESSAGE)
        start, end = (low, high) if ascending else (high, low)
        corrections = [
            Piecewise((jump, span_contains(point, start, end, strict=True)), (Integer(0), true))
            for point, jump in jumps
        ]
        corrected = _primitive_difference(primitive, symbol, start, end, parameters) + Add(
            *corrections
        )
        corrected = corrected if ascending else -corrected
    regular = And(*(finite_complex_condition(parameter) for parameter in parameters))
    return Piecewise((corrected, regular), (original, true))


def _primitive_difference(
    primitive: Expr,
    symbol: Symbol,
    start: Expr,
    end: Expr,
    finite_parameters: frozenset[Symbol] = frozenset(),
) -> Expr:
    exponential_primitive = primitive.has(Ei, expint)
    if exponential_primitive and isinstance(primitive, Mul):
        rotated = exponential_integral_rotation(
            primitive,
            symbol,
            lambda varying: _primitive_difference(varying, symbol, start, end, finite_parameters),
        )
        if rotated is not None:
            return rotated
    above, below = _primitive_limits(primitive, symbol, start, end, finite_parameters)
    if not (
        start.is_extended_real
        and end.is_extended_real
        and any(value.is_infinite is True for value in (above, below))
    ):
        difference = below - above
        if exponential_primitive and not difference.has(
            Float, oo, -oo, zoo, nan, *UNEVALUATED_SYMBOLIC_TYPES
        ):
            admitted = require_expression(prepare_symbolic_transformation(difference), position=1)
            admit_symbolic_expansion(admitted)
            admit_dense_polynomial(admitted)
            return cancel(admitted)
        return difference
    if start.is_extended_nonnegative and end.is_extended_positive:
        coordinate = Dummy(symbol.name, positive=True)
    elif (-end).is_extended_nonnegative and start.is_extended_negative:
        coordinate = Dummy(symbol.name, negative=True)
    else:
        coordinate = Dummy(symbol.name, real=True)
    try:
        prepared = require_expression(primitive.subs(symbol, coordinate), position=1)
        if exponential_primitive:
            real, imaginary = exponential_integral_components(prepared)
        else:
            real, imaginary = admitted_complex_components(prepared)
    except ComplexDecompositionLimit as exception:
        raise ValueError(UNCHECKED_INTEGRAL_MESSAGE) from exception
    differences: list[Expr] = []
    difference_of = exponential_component_difference if exponential_primitive else sub
    for component in (real, imaginary):
        above, below = _primitive_limits(
            real_piecewise(component, coordinate), coordinate, start, end, finite_parameters
        )
        differences.append(difference_of(below, above))
    return differences[0] + I * differences[1]


def _primitive_limits(
    primitive: Expr,
    symbol: Symbol,
    start: Expr,
    end: Expr,
    finite_parameters: frozenset[Symbol] = frozenset(),
) -> tuple[Expr, Expr]:
    approached = partial(limit_of, finite_parameters=finite_parameters)
    above = resolve_exponential_integral_constants(
        require_expression(approached(primitive, symbol, start, "+"), position=1)
    )
    below = resolve_exponential_integral_constants(
        require_expression(approached(primitive, symbol, end, "-"), position=1)
    )
    if above.has(zoo, nan) or below.has(zoo, nan):
        raise ValueError(UNCHECKED_INTEGRAL_MESSAGE)
    return above, below


def _real_divergence(result: Expr, integrand: Expr, symbol: Symbol, low: Expr, high: Expr) -> Expr:
    if result.has(*UNEVALUATED_SYMBOLIC_TYPES) or not all(
        is_real_valued(value, symbol) for value in (integrand, low, high)
    ):
        return result
    try:
        real, imaginary = admitted_complex_components(result)
    except ComplexDecompositionLimit:
        return result
    return real if real in (oo, -oo) and imaginary.is_finite is True else result
