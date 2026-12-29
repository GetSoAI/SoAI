"""SoAI - Stable symbolic reductions with opaque guarded operands [backend/core/math/symbolic_reductions.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import Add, Expr, Float, I, ImmutableMatrix, Pow, Tuple, nan, oo, zoo

from core.math.symbolic_bindings import transform_deferred
from core.math.symbolic_complex_admission import admitted_complex_components
from core.math.symbolic_complex_expansion import complex_power_expansion_is_bounded
from core.math.symbolic_component_precision import reduce_exact_sum
from core.math.symbolic_values import (
    UNEVALUATED_SYMBOLIC_TYPES,
    require_expression,
    require_expressions,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ("stable_symbolic_sum",)


def stable_symbolic_sum(values: Sequence[Expr]) -> Expr:
    if len(values) == 1:
        return values[0]
    if not any(value.has(Float) for value in values) or any(
        value.has(ImmutableMatrix) for value in values
    ):
        return reduce_exact_sum(Add(*values))
    numbers: list[Expr] = []
    remaining: list[Expr] = []
    for value in values:
        for term in value.args if isinstance(value, Add) else (value,):
            if not isinstance(term, Expr):
                return Add(*values)
            if (
                term.free_symbols
                or term.has(nan, oo, -oo, zoo, *UNEVALUATED_SYMBOLIC_TYPES)
                or not complex_power_expansion_is_bounded(term)
            ):
                remaining.append(term)
            else:
                numbers.append(term)
    numeric: Expr = Add(*numbers, evaluate=False)
    numeric_powers = {power for power in numeric.atoms(Pow) if power.has(Float)}
    if numeric_powers:
        cancelled = transform_deferred(
            Tuple(*numbers),
            lambda masked: Tuple(*Add.make_args(Add(*require_expressions(masked.args)))),
            opaque_values=(*numeric_powers, *numeric.atoms(Float)),
        )
        numeric = Add(*require_expressions(cancelled.args), evaluate=False)
    retain_numeric_powers = any(power.has(Float) for power in numeric.atoms(Pow))
    if not retain_numeric_powers:
        real, imaginary = admitted_complex_components(numeric)
        numeric = real + I * imaginary
    powers = {
        power
        for term in remaining
        for power in term.atoms(Pow)
        if not complex_power_expansion_is_bounded(power)
    }
    symbolic = require_expression(
        transform_deferred(
            Add(*remaining, evaluate=False),
            lambda masked: Add(
                *require_expressions(masked.args if isinstance(masked, Add) else (masked,)),
            ),
            opaque_values=powers,
        ),
        position=1,
    )
    if not retain_numeric_powers or symbolic.has(nan, oo, -oo, zoo):
        return Add(symbolic, numeric)
    return numeric if symbolic == 0 else Add(symbolic, numeric, evaluate=False)
