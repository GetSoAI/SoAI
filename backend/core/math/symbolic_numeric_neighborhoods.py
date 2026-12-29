"""SoAI - Bounded admission for exact numeric endpoint identities [backend/core/math/symbolic_numeric_neighborhoods.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from sympy import Expr, Float, Rational

from core.math.errors import MathExpressionError
from core.math.symbolic_precision import evaluate_symbolic_precision

__all__ = ("small_numeric_offset",)


def small_numeric_offset(value: Expr) -> bool:
    if value.is_zero is True:
        return False
    if isinstance(value, Rational):
        return abs(value) < Rational(1, 1 << 20)
    try:
        evaluated = evaluate_symbolic_precision(value, 30)
    except MathExpressionError:
        return False
    real, imaginary = evaluated.as_real_imag()
    return all(
        isinstance(component, Rational | Float) and abs(component) < Rational(1, 1 << 22)
        for component in (real, imaginary)
    ) and (real != 0 or imaginary != 0)
