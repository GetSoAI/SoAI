"""SoAI - Whether conditions hold on the side of a point that a limit approaches [backend/core/math/symbolic_regions.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    Basic,
    Contains,
    Dummy,
    Eq,
    Expr,
    Integer,
    Piecewise,
    Rational,
    Rel,
    S,
    Symbol,
    cos,
    exp,
    false,
    fraction,
    limit,
    piecewise_fold,
    sign,
    sin,
    tan,
    together,
    true,
)
from sympy.logic.boolalg import And, Boolean, Not, Or, simplify_logic

from core.math.symbolic_bindings import substitute_symbols
from core.math.symbolic_factors import zero_factors
from core.math.symbolic_guard_logic import settle_connective
from core.math.symbolic_integer_budget import prepare_symbolic_transformation
from core.math.symbolic_integer_lattice import integer_lattice_interior, integer_lattice_operand
from core.math.symbolic_piecewise_forms import (
    is_analytic,
    real_piecewise,
)
from core.math.symbolic_polynomial_coefficients import sparse_polynomial_coefficients
from core.math.symbolic_rounding import settle_jumps
from core.math.symbolic_values import SYMBOLIC_FAILURES, require_boolean_condition
from core.math.symbolic_vanishing import (
    UNDECIDED_CONDITION_MESSAGE,
    exponential_coefficients,
    expression_of,
    identically_zero,
    leading_signs,
    vanishing_cases,
    vanishing_coefficients,
)

if TYPE_CHECKING:
    type Signs = tuple[Boolean, Boolean, Boolean]

__all__ = (
    "near_condition",
    "simplest_condition",
)

_MAX_DEGREE = 8
_NEAR_DENOMINATORS = (1000, 7)
_FAR_POINTS = (1000, 1_000_000)
_MAX_SIMPLIFIED_RELATIONS = 6


def near_condition(condition: Boolean, symbol: Symbol, target: Expr, side: str) -> Boolean:
    if symbol not in condition.free_symbols:
        return condition
    if isinstance(condition, And | Or | Not):
        return settle_connective(
            condition,
            lambda argument: near_condition(argument, symbol, target, side),
        )
    if isinstance(condition, Contains) and condition.args[1] == S.Complexes:
        element = condition.args[0]
        if isinstance(element, Expr) and _finite_rational(
            element.exp if isinstance(element, exp) else element, symbol
        ):
            return true
    if not isinstance(condition, Rel):
        raise ValueError(UNDECIDED_CONDITION_MESSAGE)
    operand = integer_lattice_operand(condition)
    if operand is not None and (target.is_extended_real is True or target.is_finite is True):
        coordinate = Dummy(symbol.name, real=True)
        replacement = coordinate if target.is_extended_real is True else target + coordinate
        approached = expression_of(substitute_symbols(operand, {symbol: replacement}))
        interior = integer_lattice_interior(approached, coordinate)
        if interior is not None:
            if (target.is_finite is True and approached.is_polynomial(coordinate)) or (
                _approached(operand, symbol, target, side).is_finite is True
            ):
                return interior
            raise ValueError(UNDECIDED_CONDITION_MESSAGE)
    difference = condition.lhs - condition.rhs
    if condition.rel_op in ("==", "!="):
        vanishes = _near_zero(difference, symbol, target, side)
        return vanishes if condition.rel_op == "==" else Not(vanishes)
    positive, negative, zero = _near_signs(difference, symbol, target, side)
    ordering = {
        ">": positive,
        ">=": Or(positive, zero),
        "<": negative,
        "<=": Or(negative, zero),
    }
    return ordering[condition.rel_op]


def simplest_condition(condition: Boolean) -> Boolean:
    if len(condition.atoms(Rel)) > _MAX_SIMPLIFIED_RELATIONS:
        return condition
    condition = require_boolean_condition(prepare_symbolic_transformation(condition))
    try:
        simplified = simplify_logic(condition)
    except SYMBOLIC_FAILURES:
        return condition
    return simplified if isinstance(simplified, Boolean) else condition


def _near_signs(difference: Expr, symbol: Symbol, target: Expr, side: str) -> Signs:
    shaped = piecewise_fold(
        settle_jumps(
            piecewise_fold(real_piecewise(difference, symbol)),
            symbol,
            target,
            side,
            near=near_condition,
            parameter_cases=True,
        )
    )
    if isinstance(shaped, Piecewise):
        signs: Signs = (false, false, false)
        for branch_value, chosen in _reached_branches(shaped, symbol, target, side):
            branch = _near_signs(branch_value, symbol, target, side)
            signs = (
                Or(signs[0], And(chosen, branch[0])),
                Or(signs[1], And(chosen, branch[1])),
                Or(signs[2], And(chosen, branch[2])),
            )
        return signs
    shaped = expression_of(
        shaped.xreplace(
            {
                item: sin(expression_of(item.args[0])) / cos(expression_of(item.args[0]))
                for item in shaped.atoms(tan)
            }
        )
    )
    numerator, denominator = fraction(together(shaped))
    if numerator.is_polynomial(symbol) and denominator.is_polynomial(symbol):
        top = _polynomial_signs(numerator, symbol, target, side)
        bottom = _polynomial_signs(denominator, symbol, target, side)
    elif (shaped.free_symbols | target.free_symbols) - {symbol} and not target.is_infinite:
        top = _analytic_signs(numerator, symbol, target, side)
        bottom = _analytic_signs(denominator, symbol, target, side)
    else:
        value = _sign_limit(shaped, symbol, target, side)
        return (_truth(value == 1), _truth(value == -1), _truth(value == 0))
    return (
        Or(And(top[0], bottom[0]), And(top[1], bottom[1])),
        Or(And(top[0], bottom[1]), And(top[1], bottom[0])),
        top[2],
    )


def _polynomial_signs(polynomial: Expr, symbol: Symbol, target: Expr, side: str) -> Signs:
    try:
        sparse = sparse_polynomial_coefficients(polynomial, symbol)
        if max(sparse, default=0) > _MAX_DEGREE:
            constant = sparse.get(0)
            if (
                target.is_zero is True
                and constant is not None
                and (constant.is_positive is True or constant.is_negative is True)
                and all(coefficient.is_real is True for coefficient in sparse.values())
            ):
                return (
                    _truth(constant.is_positive is True),
                    _truth(constant.is_negative is True),
                    false,
                )
            raise ValueError(UNDECIDED_CONDITION_MESSAGE)
        if target.is_infinite:
            coefficients = [
                -sparse[degree] if target.is_extended_negative and degree % 2 else sparse[degree]
                for degree in sorted(sparse, reverse=True)
            ]
        else:
            step = Dummy("step")
            admitted = sum(
                (coefficient * symbol**degree for degree, coefficient in sparse.items()), Integer(0)
            )
            shifted = substitute_symbols(
                admitted, {symbol: target + (step if side == "+" else -step)}
            )
            translated = sparse_polynomial_coefficients(expression_of(shifted), step)
            coefficients = [translated[degree] for degree in sorted(translated)]
    except SYMBOLIC_FAILURES as exception:
        raise ValueError(UNDECIDED_CONDITION_MESSAGE) from exception
    return leading_signs(coefficients)


def _analytic_signs(value: Expr, symbol: Symbol, target: Expr, side: str) -> Signs:
    coefficients = exponential_coefficients(value, symbol, target, _MAX_DEGREE + 1)
    if coefficients is None:
        raise ValueError(UNDECIDED_CONDITION_MESSAGE)
    return leading_signs(
        [
            -coefficient if side == "-" and index % 2 else coefficient
            for index, coefficient in enumerate(coefficients)
        ]
    )


def _near_zero(difference: Expr, symbol: Symbol, target: Expr, side: str) -> Boolean:
    shaped = settle_jumps(
        difference, symbol, target, side, near=near_condition, parameter_cases=True
    )
    if isinstance(shaped, Piecewise):
        return Or(
            *(
                And(reached, _near_zero(value, symbol, target, side))
                for value, reached in _reached_branches(shaped, symbol, target, side)
            )
        )
    difference = shaped
    numerator, _denominator = fraction(together(difference))
    factors = zero_factors(numerator)
    if factors != [numerator]:
        return Or(*(_near_zero(factor, symbol, target, side) for factor in factors))
    if symbol not in numerator.free_symbols:
        return Eq(numerator, Integer(0))
    if numerator.is_polynomial(symbol):
        return vanishing_coefficients(numerator, symbol)
    if isinstance(numerator, exp):
        if _finite_rational(numerator.exp, symbol):
            return false
    if (
        target.is_finite is True
        and is_analytic(numerator, symbol)
        and all(
            expression_of(substitute_symbols(term, {symbol: target})).is_finite is True
            for term in numerator.atoms(Expr)
            if symbol in term.free_symbols
        )
    ):
        samples = _near_samples(target, side)
        if (numerator.free_symbols | target.free_symbols) - {symbol}:
            coefficients = exponential_coefficients(numerator, symbol, target, _MAX_DEGREE + 1)
            if coefficients is not None:
                return And(*(Eq(coefficient, Integer(0)) for coefficient in coefficients))
            return vanishing_cases(
                numerator,
                samples,
                symbol,
                lambda values: _near_zero(
                    expression_of(substitute_symbols(numerator, values)),
                    symbol,
                    expression_of(substitute_symbols(target, values)),
                    side,
                )
                == true,
            )
        return _truth(identically_zero(numerator, symbol, samples))
    return _near_signs(numerator, symbol, target, side)[2]


def _reached_branches(
    expression: Piecewise, symbol: Symbol, target: Expr, side: str
) -> list[tuple[Expr, Boolean]]:
    remaining: Boolean = true
    reached: list[tuple[Expr, Boolean]] = []
    for branch in expression.args:
        if remaining == false:
            break
        local = near_condition(branch.cond, symbol, target, side)
        chosen = And(remaining, local)
        remaining = And(remaining, Not(local))
        if chosen != false:
            reached.append((branch.expr, chosen))
    return reached


def _near_samples(target: Expr, side: str) -> list[Expr]:
    if target.is_infinite:
        return [Integer(point if target.is_extended_positive else -point) for point in _FAR_POINTS]
    return [
        target + Rational(1 if side == "+" else -1, denominator)
        for denominator in _NEAR_DENOMINATORS
    ]


def _sign_limit(difference: Expr, symbol: Symbol, target: Expr, side: str) -> int:
    try:
        if any(
            not _approached(periodic.args[0], symbol, target, side).is_finite
            for periodic in difference.atoms(sin, cos, tan)
            if symbol in periodic.free_symbols
        ):
            raise ValueError(UNDECIDED_CONDITION_MESSAGE)
        value = _approached(sign(difference), symbol, target, side)
    except SYMBOLIC_FAILURES as exception:
        raise ValueError(UNDECIDED_CONDITION_MESSAGE) from exception
    if value not in (Integer(-1), Integer(0), Integer(1)):
        raise ValueError(UNDECIDED_CONDITION_MESSAGE)
    if value == 0 and not identically_zero(difference, symbol, _near_samples(target, side)):
        raise ValueError(UNDECIDED_CONDITION_MESSAGE)
    return 1 if value == Integer(1) else -1 if value == Integer(-1) else 0


def _approached(value: Basic, symbol: Symbol, target: Expr, side: str) -> Expr:
    if not isinstance(value, Expr):
        raise ValueError(UNDECIDED_CONDITION_MESSAGE)
    return (
        limit(value, symbol, target) if target.is_infinite else limit(value, symbol, target, side)
    )


def _truth(value: bool) -> Boolean:
    return true if value else false


def _finite_rational(expression: Expr, symbol: Symbol) -> bool:
    return (
        expression.free_symbols <= {symbol}
        and expression.is_rational_function(symbol) is True
        and all(
            coefficient.is_finite is True
            for polynomial in fraction(together(expression))
            for coefficient in sparse_polynomial_coefficients(polynomial, symbol).values()
        )
    )
