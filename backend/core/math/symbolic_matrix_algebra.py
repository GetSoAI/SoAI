"""SoAI - Numeric constants and exact certificates for matrix algebra [backend/core/math/symbolic_matrix_algebra.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from sympy import (
    Basic,
    Dummy,
    Expr,
    Float,
    I,
    ImmutableMatrix,
    Integer,
    Pow,
    Rational,
    Tuple,
    factor_terms,
)
from sympy.matrices.exceptions import NonInvertibleMatrixError

from core.math.errors import MathDomainError, MathExpressionError
from core.math.expression_limits import MAX_INTEGER_BITS
from core.math.symbolic_bindings import transform_deferred
from core.math.symbolic_complex_admission import complex_numeric_constants, exact_numeric_components
from core.math.symbolic_complex_expansion import (
    ComplexDecompositionLimit,
    complex_power_expansion_is_bounded,
    preserved_complex_components,
)
from core.math.symbolic_integer_budget import (
    prepare_symbolic_transformation,
    rebuild_symbolic_operation,
    replace_symbolic_nodes,
)
from core.math.symbolic_matrix_intervals import certified_interval_zero, compact_float_constants
from core.math.symbolic_precision import bounded_float_replacements, evaluate_symbolic_float
from core.math.symbolic_values import (
    float_precision_bits,
    is_evaluated_symbolic_number,
    require_expression,
    require_matrix,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    type MatrixZero = Callable[[Expr], bool | None]

__all__ = (
    "certified_matrix_value",
    "has_certified_triangular_pivots",
    "is_triangular_matrix",
    "matrix_determinant",
    "matrix_inverse",
    "transform_compact_matrix",
)

_COMPACT_RESULT_MESSAGE = "The compact matrix result could not be verified as finite; use exact entries or rescale the matrix"


def matrix_determinant(matrix: ImmutableMatrix, *, certify_floats: bool = False) -> Expr:
    if matrix.has(Float):
        if compact_float_constants(matrix):
            return require_expression(
                transform_compact_matrix(
                    matrix, lambda prepared, _zero: matrix_determinant(prepared)
                ),
                position=1,
            )
        if certify_floats:
            matrix = certified_matrix_value(matrix, exact_floats=True)
    if matrix.rows == matrix.cols == 1:
        return matrix[0, 0]
    return require_expression(
        transform_deferred(
            matrix,
            lambda masked: require_matrix(
                prepare_symbolic_transformation(masked), position=1, square=True
            ).det(),
            opaque_values=complex_numeric_constants(matrix),
        ),
        position=1,
    )


def matrix_inverse(matrix: ImmutableMatrix) -> ImmutableMatrix:
    require_matrix(matrix, position=1, square=True)
    try:
        constants = complex_numeric_constants(matrix)
        exact_floats = bool(constants or matrix.has(Float)) and not has_certified_triangular_pivots(
            matrix
        )
        if exact_floats:
            if compact_float_constants(matrix):
                inverse = require_matrix(
                    transform_compact_matrix(matrix, _compact_inverse), position=1
                )
                return _rounded_inverse(inverse, matrix)
            certificate = certified_matrix_value(matrix, exact_floats=True)
            if not constants:
                return _rounded_inverse(certificate.inv(), matrix)
            determinant = certificate.det()
            if determinant.is_zero is True:
                raise NonInvertibleMatrixError("The matrix determinant is zero")
            if not certificate.free_symbols and determinant.is_zero is not False:
                raise ValueError("the matrix inverse could not be proved defined")
        if constants:
            return require_matrix(
                transform_deferred(
                    matrix,
                    lambda masked: certified_matrix_value(
                        require_matrix(masked, position=1), exact_floats=exact_floats
                    ).inv(method="ADJ"),
                    opaque_values=constants,
                ),
                position=1,
            )
        return matrix.inv()
    except NonInvertibleMatrixError as exception:
        raise MathDomainError("The matrix is singular and cannot be inverted") from exception


def _rounded_inverse(inverse: ImmutableMatrix, original: ImmutableMatrix) -> ImmutableMatrix:
    precision = max(map(float_precision_bits, original.atoms(Float)))
    return ImmutableMatrix(
        inverse.rows,
        inverse.cols,
        [
            (
                evaluate_symbolic_float(entry, precision)
                if is_evaluated_symbolic_number(entry)
                else entry
            )
            for entry in inverse
        ],
    )


def _compact_inverse(matrix: ImmutableMatrix, zero: MatrixZero) -> ImmutableMatrix:
    determinant = matrix_determinant(matrix)
    if zero(determinant) is True:
        raise NonInvertibleMatrixError("The matrix determinant is zero")
    return matrix.adjugate() / determinant


def transform_compact_matrix(
    matrix: ImmutableMatrix, operation: Callable[[ImmutableMatrix, MatrixZero], Basic]
) -> Basic:
    constants = compact_float_constants(matrix)
    precision = max(map(float_precision_bits, matrix.atoms(Float)), default=0)

    def apply(packed: Basic) -> Basic:
        markers = {
            marker: (
                Dummy("compact_real", positive=True)
                if number.is_positive
                else Dummy("compact_real", negative=True)
            )
            for marker, number in zip(packed.args[1:], constants, strict=True)
        }
        prepared = certified_matrix_value(
            require_matrix(packed.args[0].xreplace(markers), position=1), exact_floats=True
        )
        bindings: dict[Basic, Float] = dict(zip(markers.values(), constants, strict=True))
        value = operation(prepared, partial(certified_interval_zero, constants=bindings))
        return _evaluate_compact_result(value, bindings, precision)

    return transform_deferred(Tuple(matrix, *constants), apply, opaque_values=constants)


def _evaluate_compact_result(
    value: Basic, bindings: Mapping[Basic, Float], precision: int
) -> Basic:
    if not value.free_symbols & bindings.keys():
        return value
    if isinstance(value, Expr) and not isinstance(value, ImmutableMatrix):
        if value.free_symbols - bindings.keys():
            return _restore_compact_parameters(value, bindings, precision)
        real, imaginary = preserved_complex_components(value)
        return _round_compact_component(real, bindings, precision) + I * _round_compact_component(
            imaginary, bindings, precision
        )
    return rebuild_symbolic_operation(
        value, tuple(_evaluate_compact_result(part, bindings, precision) for part in value.args)
    )


def _restore_compact_parameters(
    value: Expr, bindings: Mapping[Basic, Float], precision: int
) -> Expr:
    base = Dummy("binary_base", positive=True)
    used = value.free_symbols & bindings.keys()
    powers = {
        power: Dummy("compact_power")
        for power in value.atoms(Pow)
        if not isinstance(power.exp, Integer) and power.free_symbols & used
    }
    coefficients: dict[Basic, Basic] = dict(powers.items())
    for marker in used:
        arguments, _options = bindings[marker].__getnewargs_ex__()
        negative, mantissa, exponent, _bits = arguments[0]
        coefficients[marker] = Integer((1 - 2 * negative) * int(mantissa, 16)) * base**exponent
    factored = factor_terms(
        require_expression(replace_symbolic_nodes(value, coefficients), position=1)
    )
    scales: dict[Basic, Basic] = {base: Integer(2)}
    scales.update(
        (marker, _restore_compact_arithmetic(power, bindings))
        for power, marker in powers.items()
        if marker in factored.free_symbols
    )
    for power in factored.atoms(Pow):
        if power.base == base and isinstance(power.exp, Integer):
            exponent = int(power.exp)
            scales[power] = (
                Integer(2) ** exponent
                if abs(exponent) < MAX_INTEGER_BITS - 1
                else Float((0, 1, exponent), precision=precision)
            )
    return _restore_compact_arithmetic(factored, scales)


def _restore_compact_arithmetic(value: Expr, bindings: Mapping[Basic, Basic]) -> Expr:
    return require_expression(
        replace_symbolic_nodes(value, dict[Basic, Basic](bindings), numerical_evaluation=True),
        position=1,
    )


def _round_compact_component(value: Expr, bindings: Mapping[Basic, Float], precision: int) -> Expr:
    if value == 0:
        return value
    restored = _restore_compact_arithmetic(value, bindings)
    try:
        evaluated = evaluate_symbolic_float(restored, precision)
    except MathExpressionError:
        if certified_interval_zero(value, bindings) is True:
            return Integer(0)
        raise
    if evaluated.is_finite is not True:
        raise MathExpressionError(_COMPACT_RESULT_MESSAGE)
    return evaluated


def certified_matrix_value(
    matrix: ImmutableMatrix, *, exact_floats: bool = False
) -> ImmutableMatrix:
    constants = complex_numeric_constants(matrix)
    if not constants and not exact_floats:
        return matrix
    replacements: dict[Basic, Basic] = {}
    for constant in constants:
        parts = exact_numeric_components(constant)
        if parts is not None:
            replacements[constant] = parts[0] + I * parts[1]
    replacements.update(bounded_float_replacements(matrix))
    certificate = require_matrix(replace_symbolic_nodes(matrix, replacements), position=1)
    if not complex_power_expansion_is_bounded(certificate):
        raise ComplexDecompositionLimit()
    return certificate


def is_triangular_matrix(matrix: ImmutableMatrix) -> bool:
    size = min(matrix.rows, matrix.cols)
    return any(
        all(
            matrix[row, column] == 0
            for row in range(size)
            for column in range(size)
            if (row > column if upper else row < column)
        )
        for upper in (True, False)
    )


def has_certified_triangular_pivots(matrix: ImmutableMatrix) -> bool:
    return is_triangular_matrix(matrix) and all(
        _certified_nonzero(matrix[index, index]) for index in range(min(matrix.rows, matrix.cols))
    )


def _certified_nonzero(value: Expr) -> bool:
    if isinstance(value, Rational | Float):
        return value.is_finite is True and value.is_zero is False
    if isinstance(value, Pow) and isinstance(value.exp, Rational | Float):
        parts = exact_numeric_components(value.base)
        return (
            value.exp.is_finite is True and parts is not None and (parts[0] != 0 or parts[1] != 0)
        )
    return False
