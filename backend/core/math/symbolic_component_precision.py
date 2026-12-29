"""SoAI - Bounded evaluation of separately scaled complex components [backend/core/math/symbolic_component_precision.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
from fractions import Fraction
from typing import overload

from sympy import (
    Add,
    Basic,
    Dummy,
    Expr,
    Float,
    I,
    ImmutableMatrix,
    Integer,
    Mul,
    N,
    Pow,
    Rational,
    atan,
    atan2,
    bottom_up,
    cos,
    factor_terms,
    log,
    nan,
    oo,
    preorder_traversal,
    sin,
    zoo,
)
from sympy.core.evalf import PrecisionExhausted

from core.math.errors import MathDomainError, MathExpressionError
from core.math.exact_integers import exact_least_common_multiple
from core.math.expression_limits import MAX_INTEGER_BITS, MAX_PROGRAM_NODES
from core.math.symbolic_complex_expansion import (
    complex_power_expansion_is_bounded,
    preserved_complex_components,
    reduce_trigonometric_square_pairs,
)
from core.math.symbolic_values import (
    UNEVALUATED_SYMBOLIC_TYPES,
    float_precision_bits,
    require_expression,
    require_expressions,
)

__all__ = ("evaluate_component_precision", "reduce_exact_sum")


@overload
def evaluate_component_precision(
    value: Expr, digits: int, *, maxn: int, chop: bool | float
) -> Expr: ...


@overload
def evaluate_component_precision(
    value: ImmutableMatrix, digits: int, *, maxn: int, chop: bool | float
) -> ImmutableMatrix: ...


def evaluate_component_precision(
    value: Expr | ImmutableMatrix, digits: int, *, maxn: int, chop: bool | float
) -> Expr | ImmutableMatrix:
    if isinstance(value, ImmutableMatrix):
        return ImmutableMatrix(
            value.rows,
            value.cols,
            [evaluate_component_precision(entry, digits, maxn=maxn, chop=chop) for entry in value],
        )
    reciprocal = _complex_reciprocal_factor(value)
    if _component_split_is_bounded(value, reciprocal=reciprocal):
        masks: dict[Basic, Basic] = {
            number: Dummy("stored_component", real=True, finite=True)
            for number in value.atoms(Float)
        }
        if reciprocal is None:
            masked = require_expression(value.xreplace(masks), position=1)
            parts = preserved_complex_components(masked)
            components = parts if all(part.is_extended_real is True for part in parts) else None
        else:
            components = _quotient_components(value, reciprocal, masks)
        if components is not None:
            bindings = {marker: number for number, marker in masks.items()}
            real, imaginary = (
                _evaluate_native(component, digits, maxn=maxn, chop=chop, subs=bindings)
                for component in components
            )
            return real + I * imaginary
    return _evaluate_native(value, digits, maxn=maxn, chop=chop)


def _complex_reciprocal_factor(value: Expr) -> Pow | None:
    if not isinstance(value, Mul):
        return None
    inverses = [
        factor
        for factor in value.args
        if isinstance(factor, Pow) and factor.exp == -1 and factor.base.is_extended_real is not True
    ]
    return inverses[0] if len(inverses) == 1 else None


def _quotient_components(
    value: Expr, reciprocal: Pow, masks: dict[Basic, Basic]
) -> tuple[Expr, Expr] | None:
    factors = [
        require_expression(factor.xreplace(masks), position=1)
        for factor in value.args
        if factor != reciprocal
    ]
    numerator = preserved_complex_components(Mul(*factors))
    denominator = require_expression(reciprocal.base.xreplace(masks), position=1)
    divisor = preserved_complex_components(denominator)
    if not all(part.is_extended_real is True for part in (*numerator, *divisor)):
        return None
    numerator_real, numerator_imaginary = map(_reduce_component_identities, numerator)
    denominator_real, denominator_imaginary = map(_reduce_component_identities, divisor)
    norm = denominator_real**2 + denominator_imaginary**2
    if norm == 0:
        raise MathDomainError("Division by zero")
    real = numerator_real * denominator_real + numerator_imaginary * denominator_imaginary
    imaginary = numerator_imaginary * denominator_real - numerator_real * denominator_imaginary
    return (
        _reduce_component_identities(factor_terms(real)) / norm,
        _reduce_component_identities(factor_terms(imaginary)) / norm,
    )


def _reduce_component_identities(value: Expr) -> Expr:
    if value.has(sin, cos, log):
        return require_expression(bottom_up(value, _reduce_exact_addition), position=1)
    return value


def _reduce_exact_addition(value: Basic) -> Basic:
    return _reduce_addition(value) if isinstance(value, Add) else value


def reduce_exact_sum(value: Expr) -> Expr:
    if (
        not isinstance(value, Add)
        or not value.is_number
        or not value.has(sin, cos, log, atan)
        or value.has(Float, nan, oo, -oo, zoo, *UNEVALUATED_SYMBOLIC_TYPES)
    ):
        return value
    return _reduce_addition(value)


def _reduce_addition(value: Add) -> Expr:
    reduced = reduce_trigonometric_square_pairs(value)
    if isinstance(reduced, Add) and reduced.has(atan):
        angles: list[Expr] = []
        others: list[Expr] = []
        for term in require_expressions(reduced.args):
            coefficient, factor = term.as_coeff_Mul()
            if (
                isinstance(factor, atan)
                and isinstance(factor.args[0], Rational)
                and coefficient in (1, -1)
            ):
                angles.append(coefficient * factor.args[0])
            else:
                others.append(term)
        if len(angles) == 2:
            first, second = angles[0], angles[1]
            ordinate = first + second
            abscissa = 1 - first * second
            if abscissa == 0 or abs(ordinate) == abs(abscissa):
                reduced = Add(*others, atan2(ordinate, abscissa))
    if not isinstance(reduced, Add) or not reduced.has(log):
        return reduced
    factors: list[tuple[Fraction, Rational]] = []
    remaining: list[Expr] = []
    budget = MAX_INTEGER_BITS
    for term in require_expressions(reduced.args):
        coefficient, factor = term.as_coeff_Mul()
        argument = factor.args[0] if isinstance(factor, log) and len(factor.args) == 1 else None
        if (
            not isinstance(coefficient, Rational)
            or not isinstance(argument, Rational)
            or argument <= 0
        ):
            remaining.append(term)
            continue
        factors.append((Fraction(int(argument.p), int(argument.q)), coefficient))
    if len(factors) < 2:
        return reduced
    try:
        scale = exact_least_common_multiple(int(weight.q) for _, weight in factors)
    except MathExpressionError:
        return reduced
    product = Fraction(1)
    for base, weight in factors:
        exponent = int(weight.p) * (scale // int(weight.q))
        budget -= abs(exponent) * max(base.numerator.bit_length(), base.denominator.bit_length())
        if budget < 0:
            return reduced
        product *= base**exponent
    if product == 1:
        return Add(*remaining)
    return reduced


def _evaluate_native(
    value: Expr,
    digits: int,
    *,
    maxn: int,
    chop: bool | float,
    subs: dict[Basic, Basic] | None = None,
) -> Expr:
    evaluated = N(value, digits, maxn=maxn, strict=True, chop=chop, subs=subs)
    if (
        not evaluated.free_symbols
        and not evaluated.has(*UNEVALUATED_SYMBOLIC_TYPES)
        and any(
            float_precision_bits(number) < math.ceil(digits * math.log2(10))
            for number in evaluated.atoms(Float)
        )
    ):
        raise PrecisionExhausted()
    return evaluated


def _component_split_is_bounded(value: Expr, *, reciprocal: Pow | None) -> bool:
    if (
        value.free_symbols
        or value.has(*UNEVALUATED_SYMBOLIC_TYPES, nan, oo, -oo, zoo)
        or value.is_number is not True
        or value.is_extended_real is True
        or not complex_power_expansion_is_bounded(value)
    ):
        return False
    for node in preorder_traversal(value):
        if (
            isinstance(node, Mul)
            and sum(
                require_expression(argument, position=1).is_extended_real is not True
                for argument in node.args
                if node != value or argument != reciprocal
            )
            > 1
        ):
            return False
        if (
            isinstance(node, Pow)
            and isinstance(node.exp, Integer)
            and abs(int(node.exp)) > 1
            and (node.base.is_extended_real is not True or abs(int(node.exp)) > MAX_PROGRAM_NODES)
        ):
            return False
    return True
