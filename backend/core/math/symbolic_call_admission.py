"""SoAI - Exact intermediate admission at symbolic native call boundaries [backend/core/math/symbolic_call_admission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    Add,
    Basic,
    Expr,
    Integer,
    Piecewise,
    Pow,
    Rational,
    acos,
    asin,
    atan,
    cos,
    cosh,
    sin,
    sinh,
    tan,
    tanh,
    trigsimp,
)

from core.math.expression_limits import MAX_PROGRAM_NODES
from core.math.symbolic_bindings import transform_deferred
from core.math.symbolic_complex_expansion import rectangular_numeric_components
from core.math.symbolic_expansion_admission import admit_dense_polynomial
from core.math.symbolic_integer_budget import (
    prepare_symbolic_transformation,
    rebuild_symbolic_operation,
)
from core.math.symbolic_power_admission import ensure_symbolic_power_within_budget
from core.math.symbolic_values import (
    UNEVALUATED_SYMBOLIC_TYPES,
    SymbolicOutcome,
    require_expression,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sympy import Symbol

    from core.math.symbolic_values import SymbolicValue

__all__ = (
    "prepare_native_call_arguments",
    "prepare_trigonometric_transformation",
    "retained_expansion_coefficients",
)

_EXPANDING_CALLS = frozenset({"cbrt", "solve", "inv", "rank", "eigenvals"})
_FACTORING_TRIGONOMETRIC_FUNCTIONS = (sin, cos, tan, sinh, cosh, tanh)
_TRIGONOMETRIC_FUNCTIONS = (*_FACTORING_TRIGONOMETRIC_FUNCTIONS, asin, acos, atan)


def retained_expansion_coefficients(value: Basic, symbol: Symbol) -> set[Basic]:
    constants: set[Basic] = set()
    pending = [value]
    while pending:
        current = pending.pop()
        if isinstance(current, UNEVALUATED_SYMBOLIC_TYPES):
            continue
        if (
            isinstance(current, Pow)
            and isinstance(current.base, Add)
            and isinstance(current.exp, Integer)
            and abs(current.exp) >= MAX_PROGRAM_NODES
            and symbol not in current.free_symbols
        ):
            constants.add(current)
            continue
        pending.extend(current.args)
    return constants


def prepare_native_call_arguments(
    name: str, arguments: Sequence[SymbolicValue]
) -> Sequence[SymbolicValue]:
    if name == "abs":
        _admit_magnitude_powers(arguments[0])
        return arguments
    if name == "trigsimp" and isinstance(arguments[0], Basic):
        return (prepare_trigonometric_transformation(arguments[0]), *arguments[1:])
    if name not in _EXPANDING_CALLS:
        return arguments
    return (_prepare_value(arguments[0], preserve_cases=name == "solve"), *arguments[1:])


def _prepare_value(value: SymbolicValue, *, preserve_cases: bool) -> SymbolicValue:
    if isinstance(value, list):
        return [_prepare_value(item, preserve_cases=preserve_cases) for item in value]
    if isinstance(value, SymbolicOutcome):
        return value
    if preserve_cases:
        return transform_deferred(
            value,
            prepare_symbolic_transformation,
            opaque_values=tuple(value.atoms(Piecewise)),
        )
    return prepare_symbolic_transformation(value)


def _admit_magnitude_powers(value: SymbolicValue) -> None:
    if not isinstance(value, Expr):
        return
    pending: list[Basic] = [value]
    while pending:
        current = pending.pop()
        if isinstance(current, UNEVALUATED_SYMBOLIC_TYPES):
            continue
        if isinstance(current, Pow) and isinstance(current.exp, Rational):
            components = rectangular_numeric_components(current.base)
            if components is not None:
                real, imaginary = components
                if isinstance(real, Rational) and isinstance(imaginary, Rational):
                    ensure_symbolic_power_within_budget(real**2 + imaginary**2, current.exp / 2)
        pending.extend(current.args)


def prepare_trigonometric_transformation(value: Basic) -> Basic:
    if isinstance(value, UNEVALUATED_SYMBOLIC_TYPES) or not value.has(*_TRIGONOMETRIC_FUNCTIONS):
        return value
    arguments = tuple(prepare_trigonometric_transformation(argument) for argument in value.args)
    if isinstance(value, _TRIGONOMETRIC_FUNCTIONS):
        arguments = tuple(prepare_symbolic_transformation(argument) for argument in arguments)
    elif isinstance(value, Pow):
        arguments = tuple(
            (
                trigsimp(require_expression(argument, position=1))
                if argument.has(*_TRIGONOMETRIC_FUNCTIONS)
                else argument
            )
            for argument in arguments
        )
    prepared = value if arguments == value.args else rebuild_symbolic_operation(value, arguments)
    if isinstance(prepared, Add) and prepared.has(*_FACTORING_TRIGONOMETRIC_FUNCTIONS):
        admit_dense_polynomial(prepared)
    return prepared
