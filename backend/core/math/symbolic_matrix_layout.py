"""SoAI - Shared scalar layout for matrix values and precision [backend/core/math/symbolic_matrix_layout.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sympy import ImmutableMatrix

from core.math.errors import MathExpressionError
from core.math.expression_limits import SYMBOLIC_MEMORY_LIMIT_BYTES
from core.math.symbolic_precision_evidence import carry_symbolic_conditions
from core.math.symbolic_values import SymbolicPrecisionEvidence, require_expression

if TYPE_CHECKING:
    from core.math.symbolic_values import SymbolicConvertedValue, SymbolicValue

__all__ = (
    "construct_symbolic_matrix",
    "ensure_matrix_shape_fits_worker",
    "matrix_symbolic_precision",
)


@dataclass(frozen=True, slots=True)
class _MatrixLayout:
    rows: int
    columns: int
    positions: tuple[tuple[int, ...], ...]


def ensure_matrix_shape_fits_worker(rows: int, columns: int) -> None:
    storage = rows * columns * sys.getsizeof(SymbolicPrecisionEvidence())
    if max(rows * sys.getsizeof([]), storage) > SYMBOLIC_MEMORY_LIMIT_BYTES:
        raise MathExpressionError("matrix dimensions exceed the symbolic worker memory limit")


def construct_symbolic_matrix(values: SymbolicValue) -> ImmutableMatrix:
    layout = _matrix_layout(values)
    return ImmutableMatrix(
        layout.rows,
        layout.columns,
        [
            require_expression(_value_at(values, position), position=1)
            for position in layout.positions
        ],
    )


def matrix_symbolic_precision(source: SymbolicConvertedValue) -> SymbolicPrecisionEvidence:
    layout = _matrix_layout(source.value)
    return carry_symbolic_conditions(
        SymbolicPrecisionEvidence(
            parts=tuple(_precision_at(source.precision, position) for position in layout.positions)
        ),
        [source.precision],
    )


def _matrix_layout(values: SymbolicValue) -> _MatrixLayout:
    if not isinstance(values, list) or not values:
        raise ValueError("argument 1 must be a non-empty list of rows such as [[1, 2], [3, 4]]")
    explicit_rows = isinstance(values[0], list)
    width: int | None = None
    height = 0
    ordered: list[tuple[int, ...]] = []
    for index, value in enumerate(values):
        if isinstance(value, list) != explicit_rows:
            raise ValueError("argument 1 must contain only rows or only values")
        row: list[tuple[SymbolicValue, tuple[int, ...]]]
        if isinstance(value, list):
            row = [(entry, (index, column)) for column, entry in enumerate(value)]
        else:
            row = [(value, (index,))]
        layout = _row_layout(row)
        if not explicit_rows and layout.rows == layout.columns == 0:
            continue
        if width is not None and layout.columns != width:
            raise ValueError("mismatched matrix row widths")
        width = layout.columns
        height += layout.rows
        ensure_matrix_shape_fits_worker(height, width)
        ordered.extend(layout.positions)
    return _MatrixLayout(height, width or 0, tuple(ordered))


def _row_layout(entries: list[tuple[SymbolicValue, tuple[int, ...]]]) -> _MatrixLayout:
    blocks = [
        (value, position) for value, position in entries if isinstance(value, ImmutableMatrix)
    ]
    if not blocks:
        for value, _position in entries:
            require_expression(value, position=1)
        return _MatrixLayout(1, len(entries), tuple(position for _value, position in entries))
    if len(blocks) != len(entries):
        raise ValueError("matrix block rows must contain only matrices")
    blocks = [(block, position) for block, position in blocks if block.rows or block.cols]
    if not blocks:
        return _MatrixLayout(0, 0, ())
    height = blocks[0][0].rows
    if any(block.rows != height for block, _position in blocks):
        raise ValueError("mismatched matrix block heights")
    width = sum(block.cols for block, _position in blocks)
    ensure_matrix_shape_fits_worker(height, width)
    positions = tuple(
        (*position, row * block.cols + column)
        for row in range(height if width else 0)
        for block, position in blocks
        for column in range(block.cols)
    )
    return _MatrixLayout(height, width, positions)


def _value_at(value: SymbolicValue, position: tuple[int, ...]) -> SymbolicValue:
    for index in position:
        if not isinstance(value, list | ImmutableMatrix):
            raise ValueError("the matrix scalar layout is inconsistent")
        value = value[index]
    return value


def _precision_at(
    evidence: SymbolicPrecisionEvidence, position: tuple[int, ...]
) -> SymbolicPrecisionEvidence:
    sources = [evidence]
    for index in position:
        evidence = evidence.parts[index]
        sources.append(evidence)
    return carry_symbolic_conditions(evidence, sources)
