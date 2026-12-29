"""SoAI - Per-component precision dependencies of symbolic arithmetic [backend/core/math/symbolic_arithmetic_precision.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sympy import ImmutableMatrix, Integer

from core.math.symbolic_complex_admission import numeric_components_for_precision
from core.math.symbolic_complex_expansion import complex_power_expansion_is_bounded
from core.math.symbolic_numeric_axes import numeric_complex_axis
from core.math.symbolic_precision_evidence import (
    carry_symbolic_conditions,
    carry_symbolic_precision,
    combine_symbolic_precision,
    independent_symbolic_precision,
    infer_symbolic_precision,
    symbolic_component_precision,
    symbolic_entry_value,
)
from core.math.symbolic_values import (
    UNEVALUATED_SYMBOLIC_TYPES,
    SymbolicConvertedValue,
    SymbolicPrecisionEvidence,
    is_evaluated_symbolic_number,
    require_expression,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from core.math.symbolic_values import SymbolicValue

__all__ = ("binary_symbolic_precision", "is_exact_symbolic_zero", "product_symbolic_precision")


@dataclass(frozen=True, slots=True)
class _Part:
    precision: SymbolicPrecisionEvidence
    zero: bool


@dataclass(frozen=True, slots=True)
class _Number:
    real: _Part
    imaginary: _Part
    conditions: SymbolicPrecisionEvidence


def is_exact_symbolic_zero(value: SymbolicConvertedValue) -> bool:
    return value.value == 0 and not value.precision.precisions()


def binary_symbolic_precision(
    operator: ast.operator,
    left: SymbolicConvertedValue,
    right: SymbolicConvertedValue,
    result: SymbolicValue,
) -> SymbolicPrecisionEvidence:
    if isinstance(operator, ast.Pow) and is_exact_symbolic_zero(right):
        return independent_symbolic_precision(result, [left.precision, right.precision])
    if isinstance(operator, ast.Mult):
        return product_symbolic_precision(result, [left, right])
    if isinstance(result, ImmutableMatrix):
        if isinstance(operator, ast.Pow):
            return carry_symbolic_precision(result, [left.precision, right.precision])
        return carry_symbolic_conditions(
            SymbolicPrecisionEvidence(
                parts=tuple(
                    binary_symbolic_precision(
                        operator,
                        symbolic_entry_value(left, index),
                        symbolic_entry_value(right, index),
                        entry,
                    )
                    for index, entry in enumerate(result)
                )
            ),
            [left.precision, right.precision],
        )
    if isinstance(operator, ast.Add | ast.Sub) and is_evaluated_symbolic_number(result):
        if infer_symbolic_precision(result).parts or left.precision.parts or right.precision.parts:
            components = numeric_components_for_precision(result)
            return carry_symbolic_conditions(
                SymbolicPrecisionEvidence(
                    parts=(
                        tuple(
                            carry_symbolic_precision(
                                component,
                                [
                                    symbolic_component_precision(left, index),
                                    symbolic_component_precision(right, index),
                                ],
                            )
                            for index, component in enumerate(components)
                        )
                        if components is not None
                        else tuple(
                            _combined(
                                [
                                    _Part(symbolic_component_precision(left, index), False),
                                    _Part(symbolic_component_precision(right, index), False),
                                ]
                            ).precision
                            for index in (0, 1)
                        )
                    )
                ),
                [left.precision, right.precision],
            )
    return carry_symbolic_precision(result, [left.precision, right.precision])


def _number(value: SymbolicConvertedValue) -> _Number:
    expression = require_expression(value.value, position=1)
    conditions = carry_symbolic_conditions(SymbolicPrecisionEvidence(), [value.precision])
    if expression.has(*UNEVALUATED_SYMBOLIC_TYPES):
        return _Number(_Part(value.precision, False), _Part(value.precision, False), conditions)
    if (
        complex_power_expansion_is_bounded(expression)
        and expression.is_real is True
        and not value.precision.parts
    ):
        return _Number(
            _Part(value.precision, is_exact_symbolic_zero(value)),
            _Part(SymbolicPrecisionEvidence(), True),
            conditions,
        )
    components = numeric_components_for_precision(expression)
    if components is None:
        axis = numeric_complex_axis(expression)
        real_precision = symbolic_component_precision(value, 0)
        imaginary_precision = symbolic_component_precision(value, 1)
        return _Number(
            _Part(real_precision, axis == 1 and not real_precision.precisions()),
            _Part(imaginary_precision, axis == 0 and not imaginary_precision.precisions()),
            conditions,
        )
    real, imaginary = components
    parts = [
        SymbolicConvertedValue(part, symbolic_component_precision(value, index))
        for index, part in enumerate((real, imaginary))
    ]
    real_part, imaginary_part = (
        _Part(part.precision, is_exact_symbolic_zero(part)) for part in parts
    )
    return _Number(real_part, imaginary_part, conditions)


def _combined(parts: Sequence[_Part]) -> _Part:
    sources = [part.precision for part in parts if not part.zero]
    return _Part(
        SymbolicPrecisionEvidence(
            bits=combine_symbolic_precision(sources),
            inherited_bits=max(
                (bits for source in sources for bits in source.inherited_precisions()), default=None
            ),
            condition_bits=min(
                (bits for source in sources for bits in source.condition_precisions()), default=None
            ),
        ),
        all(part.zero for part in parts),
    )


def _multiply_part(left: _Part, right: _Part) -> _Part:
    return (
        _Part(SymbolicPrecisionEvidence(), True)
        if left.zero or right.zero
        else _combined([left, right])
    )


def _multiply(left: _Number, right: _Number) -> _Number:
    return _Number(
        _combined(
            [_multiply_part(left.real, right.real), _multiply_part(left.imaginary, right.imaginary)]
        ),
        _combined(
            [_multiply_part(left.real, right.imaginary), _multiply_part(left.imaginary, right.real)]
        ),
        carry_symbolic_conditions(SymbolicPrecisionEvidence(), [left.conditions, right.conditions]),
    )


def _project_number(result: SymbolicValue, number: _Number) -> SymbolicPrecisionEvidence:
    components = numeric_components_for_precision(result)
    if components is not None and (
        result not in components or number.imaginary.precision.precisions()
    ):
        real, imaginary = components
        evidence = SymbolicPrecisionEvidence(
            parts=(
                carry_symbolic_precision(real, [number.real.precision]),
                carry_symbolic_precision(imaginary, [number.imaginary.precision]),
            )
        )
    elif components is None and is_evaluated_symbolic_number(result):
        evidence = SymbolicPrecisionEvidence(
            parts=(number.real.precision, number.imaginary.precision)
        )
    else:
        evidence = carry_symbolic_precision(
            result, [number.real.precision, number.imaginary.precision]
        )
    return carry_symbolic_conditions(evidence, [number.conditions])


def _matrix(value: SymbolicConvertedValue, matrix: ImmutableMatrix) -> list[list[_Number]]:
    return [
        [
            _number(symbolic_entry_value(value, row * matrix.cols + column))
            for column in range(matrix.cols)
        ]
        for row in range(matrix.rows)
    ]


def _matrix_product(
    left: list[list[_Number]], right: list[list[_Number]], *, columns: int
) -> list[list[_Number]]:
    result: list[list[_Number]] = []
    for row in left:
        output: list[_Number] = []
        for column in range(columns):
            products = [
                _multiply(first, second[column]) for first, second in zip(row, right, strict=True)
            ]
            output.append(
                _Number(
                    _combined([part.real for part in products]),
                    _combined([part.imaginary for part in products]),
                    carry_symbolic_conditions(
                        SymbolicPrecisionEvidence(), [part.conditions for part in products]
                    ),
                )
            )
        result.append(output)
    return result


def product_symbolic_precision(
    result: SymbolicValue, arguments: Sequence[SymbolicConvertedValue]
) -> SymbolicPrecisionEvidence:
    if not isinstance(result, ImmutableMatrix) and any(
        is_exact_symbolic_zero(argument) for argument in arguments
    ):
        return independent_symbolic_precision(
            result, [argument.precision for argument in arguments]
        )
    matrices = [
        (argument.value.cols, _matrix(argument, argument.value))
        for argument in arguments
        if isinstance(argument.value, ImmutableMatrix)
    ]
    if matrices and not isinstance(result, ImmutableMatrix):
        return carry_symbolic_precision(result, [argument.precision for argument in arguments])
    factor = _number(SymbolicConvertedValue(Integer(1), SymbolicPrecisionEvidence()))
    for argument in arguments:
        if not isinstance(argument.value, ImmutableMatrix):
            factor = _multiply(factor, _number(argument))
    if not matrices or not isinstance(result, ImmutableMatrix):
        return _project_number(result, factor)
    product = matrices[0][1]
    for columns, matrix in matrices[1:]:
        product = _matrix_product(product, matrix, columns=columns)
    return carry_symbolic_conditions(
        SymbolicPrecisionEvidence(
            parts=tuple(
                _project_number(result[row, column], _multiply(entry, factor))
                for row, entries in enumerate(product)
                for column, entry in enumerate(entries)
            )
        ),
        [argument.precision for argument in arguments],
    )
