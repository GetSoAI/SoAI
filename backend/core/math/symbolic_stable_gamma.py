"""SoAI - Bounded exact forms for gamma-family pole neighborhoods [backend/core/math/symbolic_stable_gamma.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math

from sympy import (
    Add,
    Expr,
    FallingFactorial,
    Float,
    I,
    Integer,
    Mul,
    Pow,
    Rational,
    binomial,
    gamma,
    pi,
    polygamma,
    preorder_traversal,
    sin,
)

from core.math.errors import MathExpressionError
from core.math.exact_integers import ensure_factorial_within_budget, ensure_integer_within_budget
from core.math.expression_limits import MAX_PROGRAM_NODES
from core.math.symbolic_complex_expansion import complex_power_expansion_is_bounded
from core.math.symbolic_gamma_precision import gamma_function_arguments, gamma_pole_distance
from core.math.symbolic_native_admission import (
    ensure_symbolic_function_within_budget,
    ensure_symbolic_value_within_budget,
    evaluate_symbolic_combinatorial,
)
from core.math.symbolic_numeric_neighborhoods import small_numeric_offset
from core.math.symbolic_power_admission import ensure_symbolic_power_within_budget
from core.math.symbolic_precision import bounded_float_rational, evaluate_symbolic_precision
from core.math.symbolic_values import (
    UNEVALUATED_SYMBOLIC_TYPES,
    require_expressions,
)

__all__ = ("evaluate_stable_combinatorial", "stable_gamma_function")


def evaluate_stable_combinatorial(name: str, total: Expr, chosen: Expr) -> Expr:
    return evaluate_symbolic_combinatorial(name, total, chosen, prepare=_prepare_combinatorial)


def _prepare_combinatorial(name: str, total: Expr, chosen: Expr) -> Expr | None:
    original = (
        binomial(total, chosen, evaluate=False)
        if name == "binomial"
        else FallingFactorial(total, chosen, evaluate=False)
    )
    return stable_gamma_function(original)


def stable_gamma_function(value: Expr) -> Expr | None:
    arguments = gamma_function_arguments(value)
    if not arguments or any(
        argument.free_symbols
        or argument.has(*UNEVALUATED_SYMBOLIC_TYPES)
        or argument.is_finite is not True
        for argument in arguments
    ):
        return None
    if isinstance(value, polygamma):
        order = value.args[0]
        if not isinstance(order, Integer) or order < 0:
            return None
        result = _stable_pole_function(arguments[0], int(order))
    else:
        parts = tuple(_stable_pole_function(argument, None) for argument in arguments)
        if all(part is None for part in parts):
            return None
        factors: list[Expr] = []
        for argument, part in zip(arguments, parts, strict=True):
            ensure_symbolic_function_within_budget("gamma", (argument,))
            factors.append(gamma(argument, evaluate=False) if part is None else part)
        result = (
            factors[0]
            if len(factors) == 1
            else Mul(
                factors[0],
                *(Pow(factor, Integer(-1), evaluate=False) for factor in factors[1:]),
                evaluate=False,
            )
        )
    if result is not None:
        ensure_symbolic_value_within_budget(result)
    return result


def _stable_pole_function(argument: Expr, order: int | None) -> Expr | None:
    if not complex_power_expansion_is_bounded(argument):
        return None
    nearby = gamma_pole_distance(argument, evaluate=evaluate_symbolic_precision)
    if nearby is None or not small_numeric_offset(nearby[1] / abs(nearby[0])):
        return None
    pole, offset = nearby
    recurrence = _shifted_pole_function(offset, -pole, order)
    if recurrence is not None or order is not None or not _noninteger_argument(argument):
        return recurrence
    reflected = 1 - argument
    ensure_symbolic_function_within_budget("gamma", (reflected,))
    sign = Integer(-1 if pole % 2 else 1)
    return sign * pi / (sin(pi * offset, evaluate=False) * gamma(reflected, evaluate=False))


def _shifted_pole_function(offset: Expr, count: int, order: int | None) -> Expr | None:
    if count >= MAX_PROGRAM_NODES:
        return None
    size = 0
    for _node in preorder_traversal(offset):
        size += 1
        if (count + 4) * (size + 8) + 16 > MAX_PROGRAM_NODES:
            return None
    power = 1 if order is None else order + 1
    try:
        if order is not None:
            ensure_factorial_within_budget(order)
        ensure_symbolic_power_within_budget(offset, Integer((count + 1) * power))
    except MathExpressionError:
        return None
    shifted = 1 + offset
    factors = [Add(offset, Integer(-index), evaluate=False) for index in range(count + 1)]
    if order is None:
        ensure_symbolic_function_within_budget("gamma", (shifted,))
        denominator = Mul(*factors, evaluate=False)
        return Mul(
            gamma(shifted, evaluate=False),
            Pow(denominator, Integer(-1), evaluate=False),
            evaluate=False,
        )
    coefficient = Integer(
        (-1 if order % 2 == 0 else 1) * ensure_integer_within_budget(math.factorial(order))
    )
    terms = Add(
        *(Pow(factor, Integer(-power), evaluate=False) for factor in factors[1:]), evaluate=False
    )
    regular = Add(
        polygamma(Integer(order), shifted, evaluate=False),
        Mul(coefficient, terms, evaluate=False),
        evaluate=False,
    )
    numerator = Add(
        coefficient,
        Mul(Pow(offset, Integer(power)), regular, evaluate=False),
        evaluate=False,
    )
    return Mul(Pow(offset, Integer(-power)), numerator)


def _noninteger_argument(value: Expr) -> bool:
    if isinstance(value, Float):
        rational = bounded_float_rational(value)
        return rational is not None and rational.q != 1
    if isinstance(value, Rational):
        return value.q != 1
    imaginary = False
    for term in require_expressions(value.args) if isinstance(value, Add) else (value,):
        if term.is_real is True:
            continue
        coefficient, factor = term.as_coeff_Mul()
        if (
            imaginary
            or factor != I
            or not isinstance(coefficient, Rational | Float)
            or coefficient.is_zero is not False
        ):
            return False
        imaginary = True
    return imaginary
