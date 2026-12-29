"""SoAI - Arithmetic operator semantics for sympy values [backend/core/math/symbolic_operators.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

from sympy import (
    Add,
    Eq,
    Expr,
    Float,
    Ge,
    Gt,
    ImmutableMatrix,
    Integer,
    Le,
    Lt,
    Mod,
    Ne,
    Rational,
    floor,
    nan,
    true,
    zoo,
)

from core.math.errors import (
    UNSUPPORTED_COMPARISON_MESSAGE,
    MathDomainError,
    MathExpressionError,
    build_unsupported_element_error,
)
from core.math.exact_integers import exact_integer_power
from core.math.symbolic_bindings import combine_deferred
from core.math.symbolic_component_precision import reduce_exact_sum
from core.math.symbolic_matrix_algebra import matrix_inverse
from core.math.symbolic_matrix_layout import ensure_matrix_shape_fits_worker
from core.math.symbolic_native_admission import ensure_symbolic_value_within_budget
from core.math.symbolic_operation_domains import record_operator_restriction
from core.math.symbolic_power_admission import symbolic_power
from core.math.symbolic_products import retained_symbolic_product
from core.math.symbolic_reductions import stable_symbolic_sum
from core.math.symbolic_simplification_domains import (
    record_cancelled_operands,
    record_function_simplification,
)
from core.math.symbolic_undefined import oscillation_condition
from core.math.symbolic_values import (
    require_arithmetic,
    require_expression,
    require_expressions,
    require_matrix,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sympy import Basic
    from sympy.logic.boolalg import Boolean

    from core.math.symbolic_values import DomainRestriction, SymbolicValue

__all__ = (
    "apply_symbolic_binary_operator",
    "apply_symbolic_comparison",
    "reduce_symbolic_arguments",
)

_MATRIX_OPERATOR_MESSAGE = "This operator is not supported for matrices"
_UNDEFINED_COMPARISON_MESSAGE = "Comparisons need defined values, but one side is undefined (nan or complex infinity), as in 0/0 or log(0)"


def apply_symbolic_binary_operator(
    operator: ast.operator,
    left_value: SymbolicValue,
    right_value: SymbolicValue,
    *,
    restrictions: list[DomainRestriction],
) -> Basic:
    left = require_arithmetic(left_value)
    right = require_arithmetic(right_value)
    record_operator_restriction(restrictions, operator, left, right)
    if isinstance(left, ImmutableMatrix) or isinstance(right, ImmutableMatrix):
        return _apply_matrix_operator(operator, left, right, restrictions)
    return _apply_scalar_operator(operator, left, right, restrictions)


def _apply_scalar_operator(
    operator: ast.operator, left: Expr, right: Expr, restrictions: list[DomainRestriction]
) -> Expr:
    result = combine_deferred(
        (left, right), lambda operands: _calculate_scalar(operator, operands[0], operands[1])
    )
    record_cancelled_operands(restrictions, operator, left, right, result)
    return result


def _calculate_scalar(operator: ast.operator, left: Expr, right: Expr) -> Expr:
    if isinstance(operator, ast.Add):
        result = left + right
    elif isinstance(operator, ast.Sub):
        result = left - right
    elif isinstance(operator, ast.Mult):
        result = retained_symbolic_product((left, right))
    elif isinstance(operator, ast.Pow):
        result = _apply_power(left, right)
    else:
        if right.is_zero is True:
            raise MathDomainError(
                "Modulo by zero" if isinstance(operator, ast.Mod) else "Division by zero"
            )
        if isinstance(operator, ast.Div):
            result = retained_symbolic_product((left, 1 / right))
        elif isinstance(operator, ast.FloorDiv):
            result = floor(left / right)
        elif isinstance(operator, ast.Mod):
            result = Mod(left, right)
        else:
            raise build_unsupported_element_error(operator)
    result = reduce_exact_sum(result)
    ensure_symbolic_value_within_budget(result)
    return result


def reduce_symbolic_arguments(
    operator: ast.Add | ast.Mult,
    values: Sequence[SymbolicValue],
    *,
    restrictions: list[DomainRestriction],
) -> Basic:
    expressions = require_expressions(values)
    matrices = [value for value in values if isinstance(value, ImmutableMatrix)]
    scalars = [value for value in expressions if not isinstance(value, ImmutableMatrix)]
    addition = isinstance(operator, ast.Add)
    if not matrices or any(value.has(ImmutableMatrix) for value in scalars):
        return (
            stable_symbolic_sum(expressions) if addition else retained_symbolic_product(expressions)
        )
    scalar = stable_symbolic_sum(scalars) if addition else retained_symbolic_product(scalars)
    record_function_simplification(restrictions, "sum" if addition else "prod", scalars, scalar)
    if addition:
        summed_matrix = _matrix_sum(matrices, restrictions)
        return Add(scalar, require_expression(summed_matrix, position=1))
    result = matrices[0]
    for matrix in matrices[1:]:
        result = _apply_matrix_operator(operator, result, matrix, restrictions)
    return _apply_matrix_operator(ast.Mult(), result, scalar, restrictions)


def _matrix_sum(
    matrices: Sequence[ImmutableMatrix], restrictions: list[DomainRestriction]
) -> ImmutableMatrix:
    first = matrices[0]
    if any(matrix.shape != first.shape for matrix in matrices[1:]):
        raise MathExpressionError("Matrix dimensions must match for addition and subtraction")
    return ImmutableMatrix(
        first.rows,
        first.cols,
        [_sum_entries(entries, restrictions) for entries in zip(*matrices, strict=True)],
    )


def _sum_entries(values: Sequence[Expr], restrictions: list[DomainRestriction]) -> Expr:
    result = stable_symbolic_sum(values)
    ensure_symbolic_value_within_budget(result)
    record_function_simplification(restrictions, "sum", values, result)
    return result


def apply_symbolic_comparison(
    operator: ast.cmpop,
    left: Expr | ImmutableMatrix,
    right: Expr | ImmutableMatrix,
) -> Boolean:
    entries = (
        entry
        for operand in (left, right)
        for entry in (operand if isinstance(operand, ImmutableMatrix) else (operand,))
    )
    oscillating = False
    for entry in entries:
        if entry in (nan, zoo):
            raise MathDomainError(_UNDEFINED_COMPARISON_MESSAGE)
        oscillating |= oscillation_condition(entry) == true
    if oscillating:
        raise MathDomainError(
            "Comparisons need defined values, but an oscillating result has no single value"
        )
    if isinstance(operator, ast.Eq):
        return Eq(left, right)
    if isinstance(operator, ast.NotEq):
        return Ne(left, right)
    if isinstance(left, ImmutableMatrix) or isinstance(right, ImmutableMatrix):
        raise MathExpressionError("Matrices can only be compared with == or !=")
    if isinstance(operator, ast.Lt):
        return Lt(left, right)
    if isinstance(operator, ast.LtE):
        return Le(left, right)
    if isinstance(operator, ast.Gt):
        return Gt(left, right)
    if isinstance(operator, ast.GtE):
        return Ge(left, right)
    raise MathExpressionError(UNSUPPORTED_COMPARISON_MESSAGE)


def _apply_power(base: Expr, exponent: Expr) -> Expr:
    if base.is_zero is True and exponent.is_negative is True:
        raise MathDomainError("Invalid power operation: zero cannot be raised to a negative power")
    if isinstance(base, Rational) and isinstance(exponent, Integer):
        magnitude = abs(int(exponent))
        numerator = exact_integer_power(int(base.p), magnitude)
        denominator = exact_integer_power(int(base.q), magnitude)
        if int(exponent) < 0:
            return Rational(denominator, numerator)
        return Rational(numerator, denominator)
    return symbolic_power(base, exponent)


def _apply_matrix_operator(
    operator: ast.operator,
    left: Expr | ImmutableMatrix,
    right: Expr | ImmutableMatrix,
    restrictions: list[DomainRestriction],
) -> ImmutableMatrix:
    if isinstance(left, ImmutableMatrix) and isinstance(right, ImmutableMatrix):
        if isinstance(operator, ast.Add | ast.Sub):
            if left.shape != right.shape:
                raise MathExpressionError(
                    "Matrix dimensions must match for addition and subtraction"
                )
            return ImmutableMatrix(
                left.rows,
                left.cols,
                [
                    _apply_scalar_operator(operator, first, second, restrictions)
                    for first, second in zip(left, right, strict=True)
                ],
            )
        if isinstance(operator, ast.Mult):
            return _matrix_product(left, right, restrictions)
        raise MathExpressionError(_MATRIX_OPERATOR_MESSAGE)
    if isinstance(left, ImmutableMatrix) and isinstance(right, Expr):
        if isinstance(operator, ast.Mult | ast.Div):
            if isinstance(operator, ast.Div) and right.is_zero is True:
                raise MathDomainError("Division by zero")
            return ImmutableMatrix(
                left.rows,
                left.cols,
                [_apply_scalar_operator(operator, entry, right, restrictions) for entry in left],
            )
        if isinstance(operator, ast.Pow) and isinstance(right, Integer):
            return _matrix_power(left, right, restrictions)
        raise MathExpressionError(_MATRIX_OPERATOR_MESSAGE)
    if (
        isinstance(left, Expr)
        and isinstance(right, ImmutableMatrix)
        and isinstance(operator, ast.Mult)
    ):
        return _apply_matrix_operator(
            operator=operator, left=right, right=left, restrictions=restrictions
        )
    raise MathExpressionError(_MATRIX_OPERATOR_MESSAGE)


def _matrix_product(
    left: ImmutableMatrix, right: ImmutableMatrix, restrictions: list[DomainRestriction]
) -> ImmutableMatrix:
    if left.cols != right.rows:
        raise MathExpressionError(
            "The left matrix column count must equal the right matrix row count"
        )
    ensure_matrix_shape_fits_worker(left.rows, right.cols)
    if _has_exact_finite_entries(left) and _has_exact_finite_entries(right):
        result = left * right
        ensure_symbolic_value_within_budget(result)
        return result
    entries: list[Expr] = []
    for row in range(left.rows):
        for column in range(right.cols):
            products = [
                _apply_scalar_operator(
                    ast.Mult(), left[row, index], right[index, column], restrictions
                )
                for index in range(left.cols)
            ]
            entries.append(_sum_entries(products, restrictions))
    return ImmutableMatrix(left.rows, right.cols, entries)


def _matrix_power(
    matrix: ImmutableMatrix, exponent: Integer, restrictions: list[DomainRestriction]
) -> ImmutableMatrix:
    require_matrix(matrix, position=1, square=True)
    if exponent in (0, 1):
        return matrix**exponent
    factor = matrix if exponent > 0 else matrix_inverse(matrix)
    ensure_symbolic_value_within_budget(factor)
    remaining = abs(int(exponent)) - 1
    result = factor
    while remaining:
        if remaining % 2:
            result = _matrix_product(result, factor, restrictions)
        remaining //= 2
        if remaining:
            squared = _matrix_product(factor, factor, restrictions)
            if squared == factor and (
                _has_exact_finite_entries(factor) or _has_identity_entries(factor)
            ):
                return _matrix_product(result, factor, restrictions)
            factor = squared
    return result


def _has_exact_finite_entries(matrix: ImmutableMatrix) -> bool:
    return (
        not matrix.free_symbols
        and not matrix.has(Float)
        and all(entry.is_finite is True for entry in matrix)
    )


def _has_identity_entries(matrix: ImmutableMatrix) -> bool:
    return all(
        (matrix[row, column] - (1 if row == column else 0)).is_zero is True
        for row in range(matrix.rows)
        for column in range(matrix.cols)
    )
