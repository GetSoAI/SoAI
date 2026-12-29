"""SoAI - Preserve native function compositions at signed infinity [backend/core/math/symbolic_function_endpoints.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    Basic,
    Dummy,
    Expr,
    Function,
    Integer,
    Mul,
    atan2,
    default_sort_key,
    false,
    oo,
    pi,
    sign,
    zoo,
)

from core.math.errors import MathExpressionError
from core.math.symbolic_values import SYMBOLIC_FAILURES, require_expression

if TYPE_CHECKING:
    from collections.abc import Callable

    from sympy import Symbol
    from sympy.logic.boolalg import Boolean

    from core.math.symbolic_values import Substitution

__all__ = (
    "has_unresolved_infinite_axis",
    "infinite_ordinate_angles",
    "preserve_function_endpoints",
    "retained_function_compositions",
    "retained_signs_after_transform",
)


def has_unresolved_infinite_axis(
    value: Expr, symbol: Symbol, *, reached: Callable[[Basic], Boolean]
) -> bool:
    if symbol not in value.free_symbols:
        return False
    for angle in infinite_ordinate_angles(value):
        if not (symbol in angle.args[1].free_symbols and angle.args[1].free_symbols - {symbol}):
            continue
        try:
            if reached(angle) != false:
                return True
        except ValueError:
            return True
    return False


def preserve_function_endpoints(original: Expr, result: Expr) -> Expr:
    if isinstance(original, atan2):
        ordinate, abscissa = original.args
        if (
            ordinate in (oo, -oo)
            and isinstance(abscissa, Expr)
            and abscissa.is_real is True
            and abscissa.is_finite is True
        ):
            return pi / 2 if ordinate == oo else -pi / 2
    return original if original != result and _loses_endpoint(original) else result


def retained_function_compositions(
    value: Basic, *, independent_of: Symbol | None = None
) -> set[Basic]:
    return {
        function
        for function in value.atoms(Function)
        if (independent_of is None or independent_of not in function.free_symbols)
        and (_has_scaled_composition(function) or _loses_endpoint(function))
    }


def infinite_ordinate_angles(value: Basic) -> set[Basic]:
    return {angle for angle in value.atoms(atan2) if angle.args[0] in (oo, -oo)}


def retained_signs_after_transform(
    original: Basic,
    result: Basic,
    *,
    substitute: Callable[[Basic, Substitution], Basic],
) -> set[Basic]:
    if original == result:
        return set()
    signs = {function for function in original.atoms(sign) if function.free_symbols}
    arguments = {function.args[0] for function in signs}
    for argument in sorted(arguments, key=default_sort_key):
        for endpoint in (oo, -oo):
            point = {argument: endpoint}
            try:
                before = substitute(original, point)
                after = substitute(result, point)
            except (MathExpressionError, *SYMBOLIC_FAILURES):
                return set(signs)
            if before != after:
                return set(signs)
    return set()


def _has_scaled_composition(value: Basic) -> bool:
    return (
        len(value.args) == 1
        and isinstance(value.args[0], Mul)
        and any(
            isinstance(factor, Function) and bool(factor.free_symbols)
            for factor in value.args[0].args
        )
    )


def _loses_endpoint(original: Expr) -> bool:
    if isinstance(original, atan2):
        ordinate, abscissa = original.args
        return abscissa == -oo and bool(ordinate.free_symbols)
    if not isinstance(original, Function) or len(original.args) != 1 or not original.free_symbols:
        return False
    argument = original.args[0]
    factor = 1
    if isinstance(argument, Mul) and len(argument.args) == 2 and argument.args[0] == -1:
        factor = -1
        argument = argument.args[1]
    if not isinstance(argument, Function) or len(argument.args) not in (1, 2):
        return False
    coordinate = Dummy("function_argument")
    for index in range(len(argument.args)):
        arguments = [
            coordinate if position == index else Integer(1)
            for position in range(len(argument.args))
        ]
        try:
            nested = factor * require_expression(
                argument.func(*arguments, evaluate=False), position=1
            )
            template = require_expression(original.func(nested, evaluate=False), position=1)
            rewritten = require_expression(original.func(nested), position=1)
            if rewritten == template:
                continue
            for endpoint in (oo, -oo):
                expected = require_expression(template.subs(coordinate, endpoint), position=1)
                if (expected.is_finite is True or expected == zoo) and expected != rewritten.subs(
                    coordinate, endpoint
                ):
                    return True
        except SYMBOLIC_FAILURES:
            continue
    return False
