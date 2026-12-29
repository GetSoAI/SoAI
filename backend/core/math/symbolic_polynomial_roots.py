"""SoAI - Complete polynomial roots for symbolic domain boundaries [backend/core/math/symbolic_polynomial_roots.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    FiniteSet,
    Float,
    I,
    Integer,
    Pow,
    S,
    default_sort_key,
    false,
    roots,
    solveset,
)

from core.math.symbolic_complex_admission import complex_numeric_constants, exact_numeric_components
from core.math.symbolic_complex_expansion import (
    ComplexDecompositionLimit,
    complex_power_expansion_is_bounded,
)
from core.math.symbolic_expansion_admission import admit_dense_polynomial, admitted_polynomial
from core.math.symbolic_integer_budget import (
    prepare_symbolic_transformation,
    replace_symbolic_nodes,
)
from core.math.symbolic_parameter_specialization import introduced_parameter_poles
from core.math.symbolic_values import SYMBOLIC_FAILURES, require_expression

if TYPE_CHECKING:
    from sympy import Basic, Expr, Set, Symbol

__all__ = ("polynomial_roots", "translated_power_roots")


def polynomial_roots(
    polynomial: Expr, symbol: Symbol, *, real_only: bool = True
) -> list[Expr] | None:
    try:
        prepared = require_expression(
            prepare_symbolic_transformation(_admitted_constants(polynomial)), position=1
        )
        source = admitted_polynomial(prepared, symbol)
        if source.is_zero or source.LC().free_symbols:
            return None
        try:
            counted = roots(source, strict=True)
        except SYMBOLIC_FAILURES:
            complete = source.all_roots()
            if len(complete) != source.degree():
                return None
        else:
            if sum(counted.values()) != source.degree():
                return None
            complete = list(counted)
        parameters = polynomial.free_symbols - {symbol}
        if any(
            introduced_parameter_poles(root, polynomial, parameters) != false for root in complete
        ):
            return None
    except SYMBOLIC_FAILURES:
        return None
    return [
        root
        for root in sorted(set(complete), key=default_sort_key)
        if not real_only or root.is_real is not False
    ]


def translated_power_roots(value: Expr, symbol: Symbol, domain: Set) -> Set | None:
    if domain not in (S.Complexes, S.Reals) or value.free_symbols != {symbol} or value.has(Float):
        return None
    constant, varying = value.as_independent(symbol, as_Add=True)
    coefficient, power = varying.as_independent(symbol, as_Add=False)
    if not (
        isinstance(power, Pow)
        and isinstance(power.exp, Integer)
        and power.exp > 4
        and constant.is_finite is True
        and constant.is_zero is False
        and coefficient.is_finite is True
        and coefficient.is_zero is False
    ):
        return None
    offset, coordinate = power.base.as_independent(symbol, as_Add=True)
    if (
        coordinate != symbol
        or offset.is_finite is not True
        or offset.is_zero is not False
        or (domain == S.Reals and offset.is_real is not True)
    ):
        return None
    centered = constant + coefficient * symbol**power.exp
    admit_dense_polynomial(centered, symbol)
    found = solveset(centered, symbol, domain=domain)
    if found == S.EmptySet:
        return found
    if isinstance(found, FiniteSet):
        return FiniteSet(*(point - offset for point in found.args))
    return None


def _admitted_constants(polynomial: Expr) -> Expr:
    replacements: dict[Basic, Basic] = {}
    for constant in complex_numeric_constants(polynomial):
        parts = exact_numeric_components(constant)
        if parts is not None:
            real, imaginary = parts
            replacements[constant] = real + I * imaginary
        elif not complex_power_expansion_is_bounded(constant):
            raise ComplexDecompositionLimit()
    return (
        require_expression(replace_symbolic_nodes(polynomial, replacements), position=1)
        if replacements
        else polynomial
    )
