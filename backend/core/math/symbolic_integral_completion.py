"""SoAI - Complete deferred integrals along scoped real coordinates [backend/core/math/symbolic_integral_completion.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    Dummy,
    Expr,
    Integer,
    Integral,
    Piecewise,
    Symbol,
)

from core.math.symbolic_bindings import substitute_symbols
from core.math.symbolic_integral_checks import (
    has_unresolved_branch_parameters,
    has_unresolved_integral_coefficients,
    integral_branches,
)
from core.math.symbolic_integral_nonfinite import integral_region_sign
from core.math.symbolic_piecewise_forms import is_analytic, real_piecewise
from core.math.symbolic_spans import integral_path
from core.math.symbolic_values import (
    require_expression,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    type IntegralEvaluator = Callable[[Expr, Symbol, Expr | None, Expr | None], Expr]

__all__ = (
    "complete_integral",
    "integral_weight_sign",
    "nonfinite_integral_needs_deferral",
    "integral_needs_completion",
)


def integral_needs_completion(integral: Integral, parameter: Symbol, point: Expr) -> bool:
    coordinates = {boundary[0] for boundary in integral.limits}
    if point.free_symbols <= integral.free_symbols - {parameter} and (
        parameter in integral.function.free_symbols - coordinates
        or any(
            parameter in endpoint.free_symbols
            for boundary in integral.limits
            for endpoint in boundary[1:]
        )
    ):
        return True
    return integral.function.has(Integral) or not all(
        is_analytic(integral.function, boundary[0])
        and not integral_branches(integral.function, boundary[0])
        and not has_unresolved_integral_coefficients(
            integral.function, boundary[0], parameters={parameter}
        )
        for boundary in integral.limits
    )


def _can_complete(integral: Integral, context: frozenset[Symbol]) -> bool:
    coordinates = {boundary[0] for boundary in integral.limits}
    parameters = integral.function.free_symbols - coordinates - context
    return not any(
        has_unresolved_branch_parameters(integral.function, coordinate, parameters=parameters)
        for coordinate in coordinates
    ) and not any(
        endpoint.free_symbols - {outer[0] for outer in integral.limits[index + 1 :]} - context
        for index, boundary in enumerate(integral.limits)
        if len(boundary) == 3
        for endpoint in boundary[1:]
    )


def integral_weight_sign(
    value: Expr, symbol: Symbol, low: Expr, high: Expr, *, require_nonzero: bool = False
) -> int | None:
    prepared = _real_coordinates(Integral(value, (symbol, low, high)))
    if isinstance(prepared, Integral) and len(boundary := prepared.limits[0]) == 3:
        return integral_region_sign(prepared.function, *boundary, require_nonzero=require_nonzero)
    return None


def nonfinite_integral_needs_deferral(integral: Integral) -> bool:
    for boundary in integral.limits:
        if len(boundary) != 3:
            continue
        symbol, low, high = boundary
        constant, varying = integral.function.as_independent(symbol, as_Add=False)
        if (
            constant.is_finite is False
            and symbol in varying.free_symbols
            and integral_weight_sign(varying, symbol, low, high) is None
        ):
            return True
    return False


def complete_integral(
    integral: Integral,
    evaluate_integral: IntegralEvaluator,
    *,
    context: frozenset[Symbol] = frozenset(),
) -> Expr:
    if not _can_complete(integral, context):
        return integral
    prepared = _real_coordinates(integral)
    if not isinstance(prepared, Integral):
        return prepared
    result = prepared.function
    context = context | frozenset(
        boundary[0] for boundary in prepared.limits if boundary[0].is_real is True
    )
    for nested in sorted(
        result.atoms(Integral), key=lambda value: len(value.atoms(Integral)), reverse=True
    ):
        result = require_expression(
            result.xreplace(
                {nested: complete_integral(nested, evaluate_integral, context=context)}
            ),
            position=1,
        )
    if result.has(Integral):
        return integral
    for boundary in prepared.limits:
        result = real_piecewise(result, boundary[0])
    for boundary in prepared.limits:
        coordinate = boundary[0]
        if len(boundary) == 3:
            result = evaluate_integral(result, coordinate, boundary[1], boundary[2])
        else:
            result = evaluate_integral(result, coordinate, None, None)
            if len(boundary) == 2 and not result.has(Integral):
                result = require_expression(
                    substitute_symbols(result, {coordinate: boundary[1]}), position=1
                )
        if result.has(Integral) and not (
            len(prepared.limits) == 1 and len(boundary) == 3 and isinstance(result, Piecewise)
        ):
            return integral
    return result


def _real_coordinates(integral: Integral) -> Expr:
    prepared = integral
    for index in reversed(range(len(prepared.limits))):
        boundary = prepared.limits[index]
        coordinate = boundary[0]
        offset: Expr = Integer(0)
        scale: Expr = Integer(1)
        parameter_assumptions: dict[str, bool] = {"real": True}
        replacement: tuple[Symbol, Expr] | tuple[Symbol, Expr, Expr]
        if len(boundary) == 3:
            low, high = boundary[1:]
            if low == high:
                return Integer(0)
            path = integral_path(low, high)
            if path is None:
                if not all(endpoint.is_extended_real is True for endpoint in (low, high)):
                    return integral
                path = (Integer(0), Integer(1), low, high)
            offset, scale, first, last = path
            if all(endpoint.is_nonnegative is True for endpoint in (first, last)):
                parameter_assumptions["nonnegative"] = True
            elif all((-endpoint).is_nonnegative is True for endpoint in (first, last)):
                parameter_assumptions["nonpositive"] = True
            parameter = Dummy(coordinate.name, **parameter_assumptions)
            replacement = (parameter, first, last)
        else:
            parameter = Dummy(coordinate.name, **parameter_assumptions)
            replacement = (parameter, boundary[1] if len(boundary) == 2 else coordinate)
        point = {coordinate: offset + scale * parameter}
        preceding = prepared.limits[:index]
        function = prepared.function
        if preceding:
            nested = substitute_symbols(Integral(function, *preceding), point)
            if not isinstance(nested, Integral):
                return require_expression(nested, position=1)
            function, preceding = nested.function, nested.limits
        else:
            function = require_expression(substitute_symbols(function, point), position=1)
        prepared = Integral(
            scale * function,
            *preceding,
            replacement,
            *prepared.limits[index + 1 :],
        )
    return prepared
