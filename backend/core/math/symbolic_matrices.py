"""SoAI - Exact symbolic matrix operations and rank certificates [backend/core/math/symbolic_matrices.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable
from itertools import combinations, product
from math import comb
from typing import TYPE_CHECKING

from sympy import (
    Add,
    Expr,
    Float,
    ImmutableMatrix,
    Integer,
    Ne,
    Piecewise,
    default_sort_key,
    false,
    fraction,
    groebner,
    simplify,
    together,
    true,
)
from sympy.logic.boolalg import And, Boolean, Not

from core.math.symbolic_bindings import substitute_symbols, transform_deferred
from core.math.symbolic_complex_admission import complex_numeric_constants
from core.math.symbolic_matrix_algebra import (
    certified_matrix_value,
    has_certified_triangular_pivots,
    matrix_determinant,
    matrix_inverse,
    transform_compact_matrix,
)
from core.math.symbolic_matrix_intervals import compact_float_constants
from core.math.symbolic_matrix_layout import (
    construct_symbolic_matrix,
    ensure_matrix_shape_fits_worker,
)
from core.math.symbolic_matrix_spectra import (
    numerical_matrix_spectrum,
    triangular_spectrum_positions,
)
from core.math.symbolic_parameter_loci import critical_parameter_loci, parameter_pole_cover
from core.math.symbolic_parameter_specialization import introduced_parameter_poles
from core.math.symbolic_undefined import condition_at
from core.math.symbolic_values import (
    float_precision_bits,
    is_evaluated_symbolic_number,
    require_expression,
    require_matrix,
)

if TYPE_CHECKING:
    from sympy import Basic

    from core.math.symbolic_matrix_algebra import MatrixZero
    from core.math.symbolic_values import SymbolicValue

__all__ = ("build_symbolic_matrix_operations",)

_MAX_RANK_MINORS = 400
_MAX_SPECTRUM_CASES = 4
_MAX_SPECTRUM_SPECIALIZATIONS = 16
_SPECTRUM_CASE_MESSAGE = "the exceptional parameter cases of the eigenvalues could not be proved complete; substitute values for the symbols first"


def build_symbolic_matrix_operations() -> dict[str, Callable[..., SymbolicValue]]:
    return {
        "Matrix": construct_symbolic_matrix,
        "det": _determinant,
        "inv": _inverse,
        "transpose": _transpose,
        "rank": _rank,
        "eigenvals": _eigenvalues,
    }


def _determinant(value: SymbolicValue) -> Expr:
    return matrix_determinant(require_matrix(value, position=1, square=True))


def _inverse(value: SymbolicValue) -> ImmutableMatrix:
    return matrix_inverse(require_matrix(value, position=1))


def _transpose(value: SymbolicValue) -> ImmutableMatrix:
    matrix = require_matrix(value, position=1)
    ensure_matrix_shape_fits_worker(matrix.cols, matrix.rows)
    return matrix.T


def _rank(value: SymbolicValue) -> Integer:
    result = transform_deferred(require_matrix(value, position=1), _certified_rank)
    if not isinstance(result, Integer):
        raise ValueError("the matrix rank could not be proved constant")
    return result


def _certified_rank(value: Basic) -> Integer:
    matrix = require_matrix(value, position=1)
    if matrix.has(Float) or complex_numeric_constants(matrix):
        if has_certified_triangular_pivots(matrix):
            return Integer(min(matrix.rows, matrix.cols))
        if compact_float_constants(matrix):
            compact_rank = transform_compact_matrix(matrix, _compact_rank)
            if isinstance(compact_rank, Integer):
                return compact_rank
            raise ValueError("the matrix rank could not be proved constant")
        matrix = certified_matrix_value(matrix, exact_floats=True)
    rank = matrix.rank()
    if rank and matrix.free_symbols and not _has_nonzero_minor(matrix.tolist(), rank):
        raise ValueError(
            "the rank depends on the values of the symbols or could not be proved constant; substitute values for them first"
        )
    return Integer(rank)


def _compact_rank(matrix: ImmutableMatrix, zero: MatrixZero) -> Integer:
    conditional = False

    def decide(value: Expr) -> bool | None:
        nonlocal conditional
        found = zero(value)
        conditional |= found is None
        return found

    rank = matrix.rank(iszerofunc=decide)
    if rank and conditional and not _has_nonzero_minor(matrix.tolist(), rank, zero=zero):
        raise ValueError(
            "the rank depends on the values of the symbols or could not be proved constant; substitute values for them first"
        )
    return Integer(rank)


def _has_nonzero_minor(
    rows: list[list[Expr]], size: int, *, zero: MatrixZero | None = None
) -> bool:
    if comb(len(rows), size) * comb(len(rows[0]), size) > _MAX_RANK_MINORS:
        return False
    minors = [
        ImmutableMatrix([[rows[row][column] for column in columns] for row in chosen]).det()
        for chosen in combinations(range(len(rows)), size)
        for columns in combinations(range(len(rows[0])), size)
    ]
    if any((zero(minor) if zero is not None else minor.is_zero) is False for minor in minors):
        return True
    certificate = simplify(Add(*(minor**2 for minor in minors)))
    if isinstance(certificate, Expr) and certificate.is_zero is False:
        return True
    numerators = [fraction(together(minor))[0] for minor in minors]
    if any(numerator.is_zero is False for numerator in numerators):
        return True
    symbols = sorted(
        {symbol for numerator in numerators for symbol in numerator.free_symbols},
        key=default_sort_key,
    )
    return (
        bool(symbols)
        and all(numerator.is_polynomial(*symbols) for numerator in numerators)
        and (groebner(numerators, *symbols).contains(Integer(1)))
    )


def _eigenvalues(value: SymbolicValue) -> list[SymbolicValue]:
    matrix = require_matrix(value, position=1, square=True)
    positions = triangular_spectrum_positions(matrix)
    if positions is not None:
        return [matrix[position] for position in positions]
    precision = max(map(float_precision_bits, matrix.atoms(Float)), default=None)
    if precision is not None and all(is_evaluated_symbolic_number(entry) for entry in matrix):
        return list(numerical_matrix_spectrum(matrix, precision))
    if complex_numeric_constants(matrix):
        matrix = certified_matrix_value(matrix)
    return list(_eigenvalue_cases(matrix, {}))


def _eigenvalue_cases(
    matrix: ImmutableMatrix, states: dict[ImmutableMatrix, tuple[Expr, ...] | None]
) -> tuple[Expr, ...]:
    if matrix in states:
        spectrum = states[matrix]
        if spectrum is None:
            raise ValueError(_SPECTRUM_CASE_MESSAGE)
        return spectrum
    if len(states) >= _MAX_SPECTRUM_SPECIALIZATIONS:
        raise ValueError(_SPECTRUM_CASE_MESSAGE)
    states[matrix] = None
    eigenvalues = matrix.eigenvals()
    generic = tuple(
        eigenvalue
        for eigenvalue in sorted(eigenvalues, key=default_sort_key)
        for _repetition in range(int(eigenvalues[eigenvalue]))
    )
    if len(generic) != matrix.rows:
        raise ValueError("the full matrix spectrum could not be determined")
    parameters = matrix.free_symbols
    poles = {root: introduced_parameter_poles(root, matrix, parameters) for root in eigenvalues}
    cases: list[tuple[Boolean, tuple[Expr, ...]]] = []
    for exceptional, affected in _spectral_pole_patterns(tuple(poles[root] for root in generic)):
        conditions, covered = parameter_pole_cover(exceptional, parameters)
        if not covered:
            raise ValueError(_SPECTRUM_CASE_MESSAGE)
        loci, complete = critical_parameter_loci(conditions, [], maximum=_MAX_SPECTRUM_CASES)
        if not complete:
            raise ValueError(_SPECTRUM_CASE_MESSAGE)
        for locus in loci:
            specialised_guard = condition_at(exceptional, locus.values)
            if specialised_guard == false:
                continue
            specialised = require_matrix(
                substitute_symbols(matrix, locus.values, simultaneous=True),
                position=1,
                square=True,
            )
            if not specialised.free_symbols < parameters:
                raise ValueError(_SPECTRUM_CASE_MESSAGE)
            remaining = list(_eigenvalue_cases(specialised, states))
            for index, root in enumerate(generic):
                if index in affected:
                    continue
                retained = require_expression(
                    substitute_symbols(root, locus.values, simultaneous=True), position=1
                )
                match = next(
                    (
                        position
                        for position, candidate in enumerate(remaining)
                        if _same_spectral_root(candidate, retained, specialised_guard)
                    ),
                    None,
                )
                if match is None:
                    raise ValueError(_SPECTRUM_CASE_MESSAGE)
                remaining.pop(match)
            if len(remaining) != len(affected):
                raise ValueError("the full matrix spectrum could not be determined")
            aligned = list(generic)
            for index, root in zip(affected, remaining, strict=True):
                aligned[index] = root
            cases.append((And(exceptional, locus.condition), tuple(aligned)))
    result = tuple(
        Piecewise(*((spectrum[index], guard) for guard, spectrum in cases), (root, true))
        for index, root in enumerate(generic)
    )
    states[matrix] = result
    return result


def _spectral_pole_patterns(
    poles: tuple[Boolean, ...],
) -> list[tuple[Boolean, tuple[int, ...]]]:
    guards = tuple(dict.fromkeys(pole for pole in poles if pole != false))
    if 2 ** len(guards) > _MAX_SPECTRUM_SPECIALIZATIONS:
        raise ValueError(_SPECTRUM_CASE_MESSAGE)
    patterns: list[tuple[Boolean, tuple[int, ...]]] = []
    for active in product((False, True), repeat=len(guards)):
        selected = {guard for guard, reached in zip(guards, active, strict=True) if reached}
        if not selected:
            continue
        condition = And(*(guard if guard in selected else Not(guard) for guard in guards))
        if condition != false:
            patterns.append(
                (condition, tuple(index for index, pole in enumerate(poles) if pole in selected))
            )
    return patterns


def _same_spectral_root(candidate: Expr, retained: Expr, guard: Boolean) -> bool:
    if candidate == retained or simplify(candidate - retained) == 0:
        return True
    if not isinstance(candidate, Piecewise):
        return simplify(And(guard, Ne(candidate, retained))) == false
    reached: Boolean = true
    for branch in candidate.args:
        branch_guard = And(guard, reached, branch.cond)
        if simplify(branch_guard) != false and not _same_spectral_root(
            branch.expr, retained, branch_guard
        ):
            return False
        reached = And(reached, Not(branch.cond))
    return simplify(And(guard, reached)) == false
