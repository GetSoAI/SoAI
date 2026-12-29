"""SoAI - Numeric evaluation retaining deferred operations [backend/core/math/symbolic_numeric_evaluation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import Dummy, Expr, ImmutableMatrix, Integral, Product, Sum

from core.math.expression_limits import DISPLAY_SIGNIFICANT_DIGITS, MAX_RESULT_DIGITS
from core.math.symbolic_complex_admission import prepare_numeric_expression
from core.math.symbolic_indexed import indexed_operation_needs_deferral
from core.math.symbolic_integral_completion import nonfinite_integral_needs_deferral
from core.math.symbolic_precision import evaluate_symbolic_precision
from core.math.symbolic_values import require_bounded_integer

if TYPE_CHECKING:
    from sympy import Basic

    from core.math.symbolic_values import SymbolicValue

__all__ = ("numeric_symbolic_value",)


def numeric_symbolic_value(
    value: SymbolicValue, digits: SymbolicValue | None = None
) -> Expr | ImmutableMatrix:
    precision = (
        DISPLAY_SIGNIFICANT_DIGITS
        if digits is None
        else require_bounded_integer(digits, position=2, maximum=MAX_RESULT_DIGITS)
    )
    original = _require_numeric_value(value)
    masks: dict[Basic, Basic] = {
        pending: Dummy("pending_operation")
        for pending in original.atoms(Integral, Sum, Product)
        if (
            nonfinite_integral_needs_deferral(pending)
            if isinstance(pending, Integral)
            else isinstance(pending, Sum | Product) and indexed_operation_needs_deferral(pending)
        )
    }
    prepared = _require_numeric_value(prepare_numeric_expression(original.xreplace(masks)))
    evaluated = evaluate_symbolic_precision(prepared, precision)
    return _require_numeric_value(
        evaluated.xreplace({marker: pending for pending, marker in masks.items()})
    )


def _require_numeric_value(value: SymbolicValue | Basic) -> Expr | ImmutableMatrix:
    if isinstance(value, Expr | ImmutableMatrix):
        return value
    raise ValueError("argument 1 must be a number, an expression or a matrix")
