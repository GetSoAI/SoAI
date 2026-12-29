"""SoAI - Complete bounded polynomial components and rational family coverage [backend/core/math/symbolic_polynomial_components.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from itertools import product
from math import prod
from typing import TYPE_CHECKING

from sympy import (
    Dict,
    Dummy,
    Expr,
    FiniteSet,
    Float,
    ImmutableMatrix,
    Integer,
    Mul,
    Rational,
    S,
    Tuple,
    default_sort_key,
    factor_list,
    fraction,
    groebner,
    linear_eq_to_matrix,
    linsolve,
    nan,
    nonlinsolve,
    together,
)

from core.math.result_projection import OUTCOME_SOLUTIONS
from core.math.symbolic_complex_expansion import ComplexDecompositionLimit
from core.math.symbolic_expansion_admission import admit_dense_polynomial, admitted_polynomial
from core.math.symbolic_integer_budget import prepare_symbolic_transformation
from core.math.symbolic_matrix_algebra import certified_matrix_value, transform_compact_matrix
from core.math.symbolic_matrix_intervals import compact_float_constants
from core.math.symbolic_solution_checks import solution_validity
from core.math.symbolic_text import format_symbolic_text
from core.math.symbolic_values import (
    SYMBOLIC_FAILURES,
    SymbolicOutcome,
    require_expression,
    require_expressions,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from sympy import Basic, Poly, Set, Symbol

__all__ = (
    "compact_linear_point",
    "polynomial_solutions_cover",
    "prepare_system_equations",
    "solve_polynomial_components",
)

_MAX_COMPONENTS = 64
_MAX_COVERAGE_BRANCHES = 64


def _admits_exact_system_certificate(targets: Sequence[Expr], unknowns: Sequence[Symbol]) -> bool:
    polynomials: list[Poly] = []
    for expression in targets:
        if not expression.is_rational_function(*unknowns):
            return False
        numerator, _denominator = fraction(together(expression))
        polynomials.append(admitted_polynomial(numerator, *unknowns))
    degree = max(polynomial.total_degree() for polynomial in polynomials)
    if degree <= 1:
        return True
    return (
        len(targets) == len(unknowns) == 2
        and degree == 2
        and all(
            isinstance(coefficient, Rational | Float)
            for polynomial in polynomials
            for coefficient in polynomial.coeffs()
        )
    )


def compact_linear_point(
    equations: ImmutableMatrix, unknowns: Sequence[Symbol]
) -> dict[Symbol, Expr] | None:
    if (
        equations.rows != len(unknowns)
        or equations.rows > 2
        or not compact_float_constants(equations)
        or not all(expression.is_polynomial(*unknowns) for expression in equations)
    ):
        return None

    def reduce(matrix: ImmutableMatrix, is_zero: Callable[[Expr], bool | None]) -> Basic:
        targets = list(matrix)
        try:
            coefficients, constants = linear_eq_to_matrix(targets, unknowns)
        except SYMBOLIC_FAILURES:
            return S.EmptySet
        determinant = coefficients.det()
        if is_zero(determinant) is not False:
            return S.EmptySet
        return Tuple(*(coefficients.adjugate() * constants / determinant))

    result = transform_compact_matrix(equations, reduce)
    if not isinstance(result, Tuple):
        return None
    coordinates = require_expressions(result.args)
    if any(value == nan or value.is_finite is False for value in coordinates):
        return None
    return dict(zip(unknowns, coordinates, strict=True))


def prepare_system_equations(
    targets: Sequence[Expr], unknowns: Sequence[Symbol], *, specialized: bool, restricted: bool
) -> ImmutableMatrix | SymbolicOutcome:
    normalized = ImmutableMatrix(
        [
            require_expression(prepare_symbolic_transformation(target), position=1)
            for target in targets
        ]
    )
    exact_floats = specialized or (
        len(targets) >= len(unknowns)
        and any(target.has(Float) for target in targets)
        and _admits_exact_system_certificate(list(normalized), unknowns)
    )
    try:
        return certified_matrix_value(normalized, exact_floats=exact_floats)
    except ComplexDecompositionLimit:
        point = compact_linear_point(normalized, unknowns) if not restricted else None
        if point is None:
            raise
        solution = Dict(point)
        return SymbolicOutcome(
            outcome=OUTCOME_SOLUTIONS,
            text=format_symbolic_text([solution]),
            note="all solutions of the system, including complex ones",
            items=(solution,),
        )


def solve_polynomial_components(
    expressions: Sequence[Expr], unknowns: Sequence[Symbol]
) -> tuple[list[dict[Symbol, Expr]], bool] | None:
    expressions = [
        require_expression(prepare_symbolic_transformation(expression), position=1)
        for expression in expressions
    ]
    expressions = list(certified_matrix_value(ImmutableMatrix(list(expressions))))
    for expression in expressions:
        numerator = fraction(together(expression))[0]
        admit_dense_polynomial(numerator, *unknowns)
    try:
        native = _solution_points(nonlinsolve(expressions, list(unknowns)), expressions, unknowns)
    except SYMBOLIC_FAILURES:
        native = None
    numerators = [fraction(together(expression))[0] for expression in expressions]
    components = _components(numerators, unknowns)
    found = list(native or ())
    complete = True
    for component in components:
        rational = [
            candidate
            for candidate in found
            if all(
                not value.has(Float) and value.is_rational_function(*unknowns)
                for value in candidate.values()
            )
        ]
        if rational and polynomial_solutions_cover(component, rational, unknowns):
            continue
        linear = all(
            admitted_polynomial(expression, *unknowns).total_degree() <= 1
            for expression in component
        )
        if not linear and component == list(expressions):
            candidates = native
        else:
            solved = (
                linsolve(component, list(unknowns))
                if linear
                else nonlinsolve(component, list(unknowns))
            )
            candidates = _solution_points(solved, component, unknowns)
        if candidates is None:
            return None
        complete &= linear or polynomial_solutions_cover(component, candidates, unknowns)
        for candidate in candidates:
            if candidate not in found:
                found.append(candidate)
    return found, complete


def _solution_points(
    solved: Set, expressions: Sequence[Expr], unknowns: Sequence[Symbol]
) -> list[dict[Symbol, Expr]] | None:
    if solved == S.EmptySet:
        return []
    if not isinstance(solved, FiniteSet) or any(
        not isinstance(solution, Tuple)
        or len(solution.args) != len(unknowns)
        or any(not isinstance(value, Expr) for value in solution.args)
        for solution in solved.args
    ):
        return None
    candidates = [
        {
            symbol: value
            for symbol, value in zip(unknowns, require_expressions(solution.args), strict=True)
            if symbol != value
        }
        for solution in solved.args
    ]
    return [
        candidate
        for candidate in candidates
        if all(solution_validity(expression, candidate) is not None for expression in expressions)
    ]


def _components(expressions: Sequence[Expr], unknowns: Sequence[Symbol]) -> list[list[Expr]]:
    if any(expression.has(Float) for expression in expressions):
        return [list(expressions)]
    factors: list[tuple[Expr, ...]] = []
    for expression in expressions:
        try:
            _coefficient, decomposition = factor_list(expression, *unknowns)
        except SYMBOLIC_FAILURES:
            return [list(expressions)]
        values = tuple(factor for factor, _multiplicity in decomposition)
        factors.append(values or (expression,))
        if prod(len(parts) for parts in factors) > _MAX_COMPONENTS:
            return [list(expressions)]
    selected: list[frozenset[Expr]] = []
    for component in product(*factors):
        equations = frozenset(component)
        if any(previous <= equations for previous in selected):
            continue
        selected = [previous for previous in selected if not equations <= previous]
        selected.append(equations)
    return [sorted(component, key=default_sort_key) for component in selected]


def polynomial_solutions_cover(
    expressions: Sequence[Expr],
    candidates: Sequence[dict[Symbol, Expr]],
    unknowns: Sequence[Symbol],
) -> bool:
    if any(expression.has(Float) for expression in expressions) or any(
        value.has(Float) for candidate in candidates for value in candidate.values()
    ):
        return False
    try:
        basis = groebner(expressions, *unknowns)
        if basis.contains(Integer(1)):
            return not candidates
        violations = [_family_violations(candidate, unknowns) for candidate in candidates]
        if any(parts is None for parts in violations):
            return False
        branches = [parts for parts in violations if parts is not None]
        if any(not parts for parts in branches):
            return True
        if prod(len(parts) for parts in branches) > _MAX_COVERAGE_BRANCHES:
            return False
        auxiliary = Dummy("nonzero_product")
        for branch in product(*branches):
            equalities = [polynomial for polynomial, nonzero in branch if not nonzero]
            inequalities = [polynomial for polynomial, nonzero in branch if nonzero]
            equations = [*expressions, *equalities]
            symbols = list(unknowns)
            if inequalities:
                equations.append(auxiliary * Mul(*inequalities) - 1)
                symbols.append(auxiliary)
            if not groebner(equations, *symbols).contains(Integer(1)):
                return False
    except SYMBOLIC_FAILURES:
        return False
    return True


def _family_violations(
    candidate: dict[Symbol, Expr], unknowns: Sequence[Symbol]
) -> list[tuple[Expr, bool]] | None:
    violations: list[tuple[Expr, bool]] = []
    for symbol, value in candidate.items():
        if not value.is_rational_function(*unknowns):
            return None
        numerator, denominator = fraction(together(symbol - value))
        if numerator != 0:
            violations.append((numerator, True))
        if denominator.free_symbols & set(unknowns):
            violations.append((denominator, False))
    return violations
