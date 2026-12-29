"""SoAI - Preserve nonvalues and approximate factors in symbolic products [backend/core/math/symbolic_products.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import AccumBounds, Add, Float, Mul, Rational, gamma, nan, oo, pi, sin, zoo

from core.math.symbolic_values import UNEVALUATED_SYMBOLIC_TYPES, require_expressions

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sympy import Expr

__all__ = ("retained_symbolic_product",)


def retained_symbolic_product(values: Sequence[Expr]) -> Expr:
    factors: list[Expr] = []
    pending = list(reversed(values))
    while pending:
        factor = pending.pop()
        if isinstance(factor, Mul):
            pending.extend(reversed(require_expressions(factor.args)))
        else:
            factors.append(factor)
    if any(value.has(nan, oo, -oo, zoo) for value in values):
        if any(
            isinstance(factor, AccumBounds) and (factor.min == -oo or factor.max == oo)
            for factor in factors
        ) and any(
            not factor.has(*UNEVALUATED_SYMBOLIC_TYPES) and factor.is_zero is True
            for factor in factors
        ):
            return nan
        return Mul(*values)
    if not any(
        isinstance(value, Add) and value.is_number and value.has(Float) for value in factors
    ):
        pair = [factor for factor in factors if isinstance(factor, gamma)]
        if len(pair) == 2:
            first, second = (factor.args[0] for factor in pair)
            if (
                isinstance(first, Rational)
                and isinstance(second, Rational)
                and 0 < first < 1
                and first.q <= 12
                and first + second == 1
            ):
                return Mul(
                    pi / sin(pi * first), *(factor for factor in factors if factor not in pair)
                )
        return Mul(*values)
    symbolic_product = Mul(*(value for value in factors if not value.is_number))
    factors = [value for value in factors if value.is_number]
    factors.extend(
        require_expressions(symbolic_product.args)
        if isinstance(symbolic_product, Mul)
        else (symbolic_product,)
    )
    coefficient = Mul(*(value for value in factors if isinstance(value, Rational | Float)))
    remaining = [value for value in factors if not isinstance(value, Rational | Float)]
    if coefficient.is_zero is True or not remaining:
        return Mul(coefficient, *remaining)
    if len(remaining) == 1 and coefficient in (1, -1):
        return coefficient * remaining[0]
    return Mul(*(remaining if coefficient == 1 else [coefficient, *remaining]), evaluate=False)
