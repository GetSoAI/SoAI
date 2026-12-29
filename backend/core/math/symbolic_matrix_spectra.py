"""SoAI - Bounded precision and diagonal provenance for matrix spectra [backend/core/math/symbolic_matrix_spectra.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from math import ceil, log2
from typing import TYPE_CHECKING

from mpmath.ctx_mp import MPContext
from sympy import Expr, Float, I, ImmutableMatrix, Rational, conjugate, default_sort_key

from core.math.errors import MathExpressionError
from core.math.expression_limits import MAX_INTEGER_BITS, MAX_PROGRAM_NODES, MAX_RESULT_DIGITS
from core.math.symbolic_complex_expansion import (
    ComplexDecompositionLimit,
    rectangular_numeric_components,
)
from core.math.symbolic_matrix_algebra import certified_matrix_value, is_triangular_matrix
from core.math.symbolic_precision import bounded_float_rational, evaluate_symbolic_float
from core.math.symbolic_precision_evidence import symbolic_entry_value
from core.math.symbolic_values import SymbolicPrecisionEvidence, float_precision_bits

if TYPE_CHECKING:
    from core.math.symbolic_values import SymbolicConvertedValue

__all__ = (
    "numerical_matrix_spectrum",
    "triangular_spectrum_positions",
    "triangular_spectrum_precision",
)

_EXACT_SPECTRUM_DIMENSION = 4
_CHARACTERISTIC_DIMENSION = 16
_SPECTRUM_GUARD_BITS = 64
_SPECTRUM_REFINEMENTS = 4
_SPECTRUM_ACCURACY_MESSAGE = "Matrix eigenvalues could not reach the required working precision; simplify the matrix or use exact entries"


def triangular_spectrum_positions(matrix: ImmutableMatrix) -> tuple[int, ...] | None:
    if not is_triangular_matrix(matrix):
        return None
    return tuple(
        index * matrix.cols + index
        for index in sorted(
            range(matrix.rows), key=lambda position: default_sort_key(matrix[position, position])
        )
    )


def triangular_spectrum_precision(
    original: SymbolicConvertedValue,
) -> SymbolicPrecisionEvidence | None:
    matrix = original.value
    if not isinstance(matrix, ImmutableMatrix) or not matrix.is_square:
        return None
    positions = triangular_spectrum_positions(matrix)
    if positions is None:
        return None
    return SymbolicPrecisionEvidence(
        parts=tuple(symbolic_entry_value(original, position).precision for position in positions),
        condition_bits=min(original.precision.condition_precisions(), default=None),
    )


def numerical_matrix_spectrum(matrix: ImmutableMatrix, precision: int) -> list[Expr]:
    components = matrix.strongly_connected_components()
    if len(components) > 1:
        return sorted(
            (
                root
                for component in components
                for root in numerical_matrix_spectrum(
                    matrix.extract(component, component), precision
                )
            ),
            key=default_sort_key,
        )
    try:
        certificate = certified_matrix_value(matrix, exact_floats=True)
    except ComplexDecompositionLimit:
        certificate = None
    width = max(
        (
            abs(int(number.p)).bit_length() + int(number.q).bit_length()
            for number in (certificate if certificate is not None else matrix).atoms(Rational)
        ),
        default=0,
    )
    polynomial = (
        certificate.charpoly()
        if certificate is not None
        and matrix.rows <= _CHARACTERISTIC_DIMENSION
        and width * matrix.rows <= MAX_INTEGER_BITS
        and all(rectangular_numeric_components(entry) is not None for entry in certificate)
        else None
    )
    if (
        polynomial is not None
        and certificate is not None
        and matrix.rows <= _EXACT_SPECTRUM_DIMENSION
        and width * matrix.rows <= MAX_PROGRAM_NODES
    ):
        eigenvalues = certificate.eigenvals() if matrix.rows <= 2 else polynomial.ground_roots()
    else:
        eigenvalues = {}
    if sum(int(multiplicity) for multiplicity in eigenvalues.values()) == matrix.rows:
        values = [
            _rounded_root(evaluate_symbolic_float(root, precision), precision)
            for root, multiplicity in eigenvalues.items()
            for _repetition in range(int(multiplicity))
        ]
        return sorted(values, key=default_sort_key)
    coefficients = polynomial.all_coeffs() if polynomial is not None else []
    zero_count = _certified_zero_multiplicity(coefficients)
    if zero_count == matrix.rows:
        return [Float(0, precision=precision)] * zero_count
    maximum = MAX_INTEGER_BITS + ceil(MAX_RESULT_DIGITS * log2(10)) + _SPECTRUM_GUARD_BITS
    hermitian = certificate is not None and _certified_hermitian(certificate)
    real_coefficients = (
        tuple(coefficient for coefficient in coefficients if isinstance(coefficient, Rational))
        if all(isinstance(coefficient, Rational) for coefficient in coefficients)
        else ()
    )
    previous: tuple[tuple[Float, Float], ...] = ()
    working = max(precision + _SPECTRUM_GUARD_BITS, min(precision + width, maximum // 2))
    tolerance = Float((0, 1, -precision - 8), precision=precision)
    for _attempt in range(_SPECTRUM_REFINEMENTS):
        estimated = _spectrum_at_precision(matrix, working, hermitian=hermitian)
        roots = (
            _certified_zero_roots(estimated, zero_count, tolerance, working)
            if estimated is not None
            else None
        )
        if (
            roots is not None
            and previous
            and (settled := _settled_spectrum(previous, roots, tolerance, real_coefficients))
            is not None
        ):
            return sorted(
                (_rounded_components(real, imaginary, precision) for real, imaginary in settled),
                key=default_sort_key,
            )
        if working >= maximum:
            break
        previous = roots or ()
        working = min(2 * working, maximum)
    raise MathExpressionError(_SPECTRUM_ACCURACY_MESSAGE)


def _certified_zero_multiplicity(coefficients: list[Expr]) -> int:
    zeros = 0
    for coefficient in reversed(coefficients):
        if coefficient.is_zero is not True:
            break
        zeros += 1
    return zeros


def _certified_hermitian(certificate: ImmutableMatrix) -> bool:
    return not certificate.has(Float) and all(
        certificate[row, row].is_real is True
        and all(
            certificate[row, column] == conjugate(certificate[column, row]) for column in range(row)
        )
        for row in range(certificate.rows)
    )


def _certified_zero_roots(
    roots: tuple[tuple[Float, Float], ...], count: int, tolerance: Float, precision: int
) -> tuple[tuple[Float, Float], ...] | None:
    magnitudes = [abs(real) + abs(imaginary) for real, imaginary in roots]
    positions = sorted(range(len(roots)), key=magnitudes.__getitem__)
    smallest_nonzero = magnitudes[positions[count]]
    if smallest_nonzero.is_zero is True or (
        count and magnitudes[positions[count - 1]] > tolerance * smallest_nonzero
    ):
        return None
    selected = set(positions[:count])
    return tuple(
        (
            (Float(0, precision=precision), Float(0, precision=precision))
            if index in selected
            else root
        )
        for index, root in enumerate(roots)
    )


def _spectrum_at_precision(
    matrix: ImmutableMatrix, precision: int, *, hermitian: bool
) -> tuple[tuple[Float, Float], ...] | None:
    context = MPContext()
    context.prec = precision
    native = context.matrix(matrix.rows, matrix.cols)
    for position, entry in enumerate(matrix):
        real, imaginary = evaluate_symbolic_float(entry, precision).as_real_imag()
        if not isinstance(real, Float | Rational) or not isinstance(imaginary, Float | Rational):
            raise MathExpressionError(_SPECTRUM_ACCURACY_MESSAGE)
        native[position // matrix.cols, position % matrix.cols] = (
            context.mpf(Float(real, precision=precision))
            if imaginary.is_zero is True
            else context.mpc(
                Float(real, precision=precision), Float(imaginary, precision=precision)
            )
        )
    try:
        eigenvalues = (
            context.eigh(native, eigvals_only=True)
            if hermitian
            else context.eig(native, left=False, right=False)
        )
    except (ArithmeticError, RuntimeError, ValueError):
        return None
    roots = tuple(
        (
            Float(context.re(root), precision=precision),
            Float(context.im(root), precision=precision),
        )
        for root in eigenvalues
    )
    if len(roots) != matrix.rows or any(
        component.is_finite is not True for root in roots for component in root
    ):
        return None
    return roots


def _settled_spectrum(
    previous: tuple[tuple[Float, Float], ...],
    current: tuple[tuple[Float, Float], ...],
    tolerance: Float,
    coefficients: tuple[Rational, ...],
) -> tuple[tuple[Float, Float], ...] | None:
    remaining = list(current)
    settled: list[tuple[Float, Float]] = []
    for real, imaginary in previous:
        distances = [
            abs(real - following[0]) + abs(imaginary - following[1]) for following in remaining
        ]
        position = min(range(len(remaining)), key=distances.__getitem__)
        next_real, next_imaginary = remaining.pop(position)
        scale = max(abs(real), abs(imaginary), abs(next_real), abs(next_imaginary))
        if abs(real - next_real) + abs(imaginary - next_imaginary) > tolerance * scale:
            return None
        imaginary_scale = max(abs(imaginary), abs(next_imaginary))
        if (
            imaginary_scale.is_zero is not True
            and imaginary_scale <= tolerance * abs(next_real)
            and _certified_real_root(next_real, current, tolerance, coefficients)
        ):
            next_imaginary = Float(0, precision=float_precision_bits(tolerance))
        elif abs(imaginary - next_imaginary) > tolerance * imaginary_scale:
            return None
        settled.append((next_real, next_imaginary))
    return tuple(settled)


def _certified_real_root(
    real: Float,
    roots: tuple[tuple[Float, Float], ...],
    tolerance: Float,
    coefficients: tuple[Rational, ...],
) -> bool:
    if not coefficients:
        return False
    radius = 8 * tolerance * abs(real)
    if (
        sum(1 for other, imaginary in roots if abs(real - other) + abs(imaginary) <= 2 * radius)
        != 1
    ):
        return False
    bracket_precision = float_precision_bits(tolerance) + _SPECTRUM_GUARD_BITS
    lower_endpoint, upper_endpoint = real - radius, real + radius
    if not isinstance(lower_endpoint, Float) or not isinstance(upper_endpoint, Float):
        return False
    lower = bounded_float_rational(Float(lower_endpoint, precision=bracket_precision))
    upper = bounded_float_rational(Float(upper_endpoint, precision=bracket_precision))
    if lower is None or upper is None or lower == upper:
        return False
    return _polynomial_sign(coefficients, lower) * _polynomial_sign(coefficients, upper) <= 0


def _polynomial_sign(coefficients: tuple[Rational, ...], point: Rational) -> int:
    value: Expr = coefficients[0]
    for coefficient in coefficients[1:]:
        value = value * point + coefficient
    return int(value.is_positive is True) - int(value.is_negative is True)


def _rounded_root(value: Expr, precision: int) -> Expr:
    real, imaginary = value.as_real_imag()
    return _rounded_components(real, imaginary, precision)


def _rounded_components(real: Expr, imaginary: Expr, precision: int) -> Expr:
    if not isinstance(real, Float | Rational) or not isinstance(imaginary, Float | Rational):
        raise MathExpressionError(_SPECTRUM_ACCURACY_MESSAGE)
    if imaginary.is_zero is True:
        return Float(real, precision=precision)
    rounded_imaginary = I * Float(imaginary, precision=precision)
    return (
        rounded_imaginary
        if real.is_zero is True
        else Float(real, precision=precision) + rounded_imaginary
    )
