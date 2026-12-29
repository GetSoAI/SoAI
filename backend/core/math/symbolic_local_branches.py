"""SoAI - Principal complex branches in an approached local region [backend/core/math/symbolic_local_branches.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from sympy import (
    Basic,
    Ei,
    Eq,
    Expr,
    Gt,
    I,
    Integer,
    Lt,
    Piecewise,
    Pow,
    Symbol,
    acos,
    acosh,
    arg,
    asin,
    asinh,
    atan,
    atan2,
    atanh,
    ceiling,
    default_sort_key,
    exp,
    expint,
    false,
    floor,
    log,
    pi,
    true,
)
from sympy.logic.boolalg import And, Boolean

from core.math.symbolic_bindings import substitute_symbols, transform_deferred
from core.math.symbolic_complex_admission import admitted_complex_components
from core.math.symbolic_exponential_integrals import normalize_exponential_integral
from core.math.symbolic_function_endpoints import has_unresolved_infinite_axis
from core.math.symbolic_integer_budget import replace_symbolic_nodes
from core.math.symbolic_regions import near_condition
from core.math.symbolic_rounding import local_approach, settle_jumps
from core.math.symbolic_undefined import term_reachability
from core.math.symbolic_values import require_expression

__all__ = ("normalize_local_branches", "prepare_infinite_axis_limit")

_BRANCH_FUNCTIONS = (
    log,
    asin,
    acos,
    atan,
    atan2,
    asinh,
    acosh,
    atanh,
    Pow,
    floor,
    ceiling,
    Ei,
    expint,
)
_MAX_LOCAL_CASES = 16


@dataclass(slots=True)
class _LocalRegion:
    symbol: Symbol
    coordinate: Symbol
    replacement: Expr
    inverse: Expr
    cases: int = 1

    def local(self, argument: Expr) -> Expr:
        return require_expression(
            substitute_symbols(argument, {self.symbol: self.replacement}), position=1
        )

    def components(self, argument: Expr) -> tuple[Expr, Expr] | None:
        if self.symbol not in argument.free_symbols:
            return None
        orientation = (
            self.replacement
            if self.symbol.is_extended_positive is True
            else -self.replacement if self.symbol.is_extended_negative is True else None
        )
        if (
            argument.is_extended_real is True
            and self.symbol.is_integer is not True
            and orientation is not None
            and orientation.is_extended_real is True
            and self.reached(Gt(orientation, Integer(0))) == true
        ):
            return None
        real, imaginary = admitted_complex_components(self.local(argument))
        constants: dict[Basic, Basic] = {}
        for phase in imaginary.atoms(arg, atan2):
            if (
                isinstance(phase, atan2)
                and require_expression(phase.args[0], position=1).is_zero is not True
            ):
                continue
            value = require_expression(phase.args[1 if isinstance(phase, atan2) else 0], position=1)
            if value.is_extended_real is not True or self.coordinate not in value.free_symbols:
                continue
            try:
                if self.reached(Gt(value, Integer(0))) == true:
                    constants[phase] = Integer(0)
                elif self.reached(Lt(value, Integer(0))) == true:
                    constants[phase] = pi
            except ValueError:
                continue
        imaginary = require_expression(replace_symbolic_nodes(imaginary, constants), position=1)
        return (real, imaginary) if self.coordinate in imaginary.free_symbols else None

    def reached(self, condition: Boolean) -> Boolean:
        return near_condition(condition, self.coordinate, Integer(0), "+")

    def branches(self, *cases: tuple[Expr, Boolean]) -> Expr:
        result = Piecewise(*cases)
        if isinstance(result, Piecewise):
            self.cases *= len(result.args)
            if self.cases > _MAX_LOCAL_CASES:
                raise ValueError(
                    "the local complex branches split into too many parameter cases; substitute parameter values first"
                )
        return result


def normalize_local_branches(expression: Expr, symbol: Symbol, point: Expr, side: str) -> Expr:
    coordinate, replacement, inverse = local_approach(symbol, point, side)
    region = _LocalRegion(symbol, coordinate, replacement, inverse)
    return require_expression(
        transform_deferred(expression, lambda value: _normalize(value, region)), position=1
    )


def prepare_infinite_axis_limit(
    expression: Expr, symbol: Symbol, target: Expr, side: str
) -> Expr | None:
    if not expression.has(atan2):
        return expression
    normalized = normalize_local_branches(expression, symbol, target, side)
    if has_unresolved_infinite_axis(
        normalized,
        symbol,
        reached=lambda angle: near_condition(
            term_reachability(normalized, angle), symbol, target, side
        ),
    ):
        return None
    return normalized


def _normalize(expression: Basic, region: _LocalRegion) -> Expr:
    replacements: dict[Basic, Basic] = {}
    conditional = expression.has(Piecewise)
    for original in sorted(
        expression.atoms(*_BRANCH_FUNCTIONS),
        key=lambda value: (len(value.atoms(*_BRANCH_FUNCTIONS)), default_sort_key(value)),
    ):
        if conditional and _unreached(expression, original, region):
            continue
        current = require_expression(
            replace_symbolic_nodes(original, dict(replacements)), position=1
        )
        if isinstance(original, floor | ceiling) or isinstance(current, floor | ceiling):
            replacements[original] = _rounding(current, region)
        elif isinstance(current, Pow):
            if current.exp.is_integer is True and current.base.is_zero is not True:
                continue
            replacements[original] = _power(current, region)
        elif isinstance(current, log):
            replacements[original] = _logarithm(
                require_expression(current.args[0], position=1), region
            )
        elif isinstance(current, atan2):
            if region.symbol in current.free_symbols:
                local = region.local(current)
                if region.coordinate not in local.free_symbols:
                    replacements[original] = local
        elif isinstance(current, Ei | expint):
            if region.symbol in current.free_symbols:
                replacements[original] = normalize_exponential_integral(
                    current, local=region.local, reached=region.reached
                )
        elif isinstance(current, asin | acos):
            argument = require_expression(current.args[0], position=1)
            inverse = _arcsine(argument, region)
            replacements[original] = (
                current
                if inverse == asin(argument)
                else pi / 2 - inverse if isinstance(current, acos) else inverse
            )
        elif isinstance(current, acosh):
            replacements[original] = _hyperbolic_cosine(
                require_expression(current.args[0], position=1), region
            )
        elif isinstance(current, asinh):
            argument = require_expression(current.args[0], position=1)
            inverse = _arcsine(I * argument, region)
            replacements[original] = current if inverse == asin(I * argument) else -I * inverse
        elif isinstance(current, atan | atanh):
            argument = require_expression(current.args[0], position=1)
            if isinstance(current, atan):
                inverse = _hyperbolic_tangent(I * argument, region)
                replacements[original] = current if inverse == atanh(I * argument) else -I * inverse
            else:
                replacements[original] = _hyperbolic_tangent(argument, region)
    return require_expression(replace_symbolic_nodes(expression, replacements), position=1)


def _unreached(expression: Basic, term: Basic, region: _LocalRegion) -> bool:
    condition = substitute_symbols(
        term_reachability(expression, term), {region.symbol: region.replacement}
    )
    if not isinstance(condition, Boolean):
        return False
    try:
        return region.reached(condition) == false
    except ValueError:
        return False


def _rounding(value: Expr, region: _LocalRegion) -> Expr:
    if region.symbol not in value.free_symbols:
        return value
    found = settle_jumps(
        region.local(value),
        region.coordinate,
        Integer(0),
        "+",
        near=near_condition,
        parameter_cases=True,
    )
    if isinstance(found, Piecewise):
        found = region.branches(*((pair.expr, pair.cond) for pair in found.args))
    return require_expression(
        substitute_symbols(found, {region.coordinate: region.inverse}),
        position=1,
    )


def _logarithm(argument: Expr, region: _LocalRegion) -> Expr:
    components = region.components(argument)
    if components is None:
        return log(argument)
    real, imaginary = components
    left = region.reached(Lt(real, Integer(0)))
    if left == false:
        return log(argument)
    below = region.reached(Lt(imaginary, Integer(0)))
    return region.branches(
        (log(-argument) - I * pi, And(left, below)),
        (log(-argument) + I * pi, left),
        (log(argument), true),
    )


def _power(value: Pow, region: _LocalRegion) -> Expr:
    if value.base.is_zero is True:
        return _zero_power(value, region)
    components = region.components(value.base)
    if components is None:
        return value
    real, imaginary = components
    left = region.reached(Lt(real, Integer(0)))
    if left == false:
        return value
    below = region.reached(Lt(imaginary, Integer(0)))
    return region.branches(
        (exp(-I * pi * value.exp) * (-value.base) ** value.exp, And(left, below)),
        (exp(I * pi * value.exp) * (-value.base) ** value.exp, left),
        (value, true),
    )


def _zero_power(value: Pow, region: _LocalRegion) -> Expr:
    if region.symbol not in value.exp.free_symbols:
        return value
    real, imaginary = admitted_complex_components(region.local(value.exp))
    real_exponent = region.reached(Eq(imaginary, Integer(0)))
    if real_exponent == false:
        return value
    positive = And(real_exponent, region.reached(Gt(real, Integer(0))))
    zero = And(real_exponent, region.reached(Eq(real, Integer(0))))
    return region.branches((Integer(0), positive), (Integer(1), zero), (value, true))


def _arcsine(argument: Expr, region: _LocalRegion) -> Expr:
    components = region.components(argument)
    if components is None:
        return asin(argument)
    real, imaginary = components
    right = region.reached(Gt(real, Integer(1)))
    left = region.reached(Lt(real, Integer(-1)))
    above = region.reached(Gt(imaginary, Integer(0)))
    below = region.reached(Lt(imaginary, Integer(0)))
    return region.branches(
        (pi / 2 + I * acosh(argument), And(right, above)),
        (pi / 2 - I * acosh(argument), right),
        (-pi / 2 - I * acosh(-argument), And(left, below)),
        (-pi / 2 + I * acosh(-argument), left),
        (asin(argument), true),
    )


def _hyperbolic_cosine(argument: Expr, region: _LocalRegion) -> Expr:
    components = region.components(argument)
    if components is None:
        return acosh(argument)
    real, imaginary = components
    left = region.reached(Lt(real, Integer(-1)))
    middle = region.reached(Lt(real, Integer(1)))
    below = region.reached(Lt(imaginary, Integer(0)))
    return region.branches(
        (acosh(-argument) - I * pi, And(left, below)),
        (acosh(-argument) + I * pi, left),
        (-I * acos(argument), And(middle, below)),
        (I * acos(argument), middle),
        (acosh(argument), true),
    )


def _hyperbolic_tangent(argument: Expr, region: _LocalRegion) -> Expr:
    components = region.components(argument)
    if components is None:
        return atanh(argument)
    real, imaginary = components
    right = region.reached(Gt(real, Integer(1)))
    left = region.reached(Lt(real, Integer(-1)))
    if right == false and left == false:
        return atanh(argument)
    above = region.reached(Gt(imaginary, Integer(0)))
    below = region.reached(Lt(imaginary, Integer(0)))
    positive = (log(argument + 1) - log(argument - 1)) / 2
    negative = (log(-argument - 1) - log(1 - argument)) / 2
    return region.branches(
        (positive + I * pi / 2, And(right, above)),
        (positive - I * pi / 2, right),
        (negative - I * pi / 2, And(left, below)),
        (negative + I * pi / 2, left),
        (atanh(argument), true),
    )
