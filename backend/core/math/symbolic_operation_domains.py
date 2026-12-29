"""SoAI - Domains introduced by symbolic operations [backend/core/math/symbolic_operation_domains.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

from sympy import (
    AccumBounds,
    And,
    Contains,
    Eq,
    Expr,
    Float,
    Gt,
    ImmutableMatrix,
    Integer,
    Lt,
    Ne,
    Not,
    Rel,
    S,
    Symbol,
    atan,
    atan2,
    atanh,
    cos,
    cosh,
    factorial,
    false,
    floor,
    gamma,
    im,
    log,
    oo,
    re,
    tan,
    tanh,
    true,
)
from sympy.logic.boolalg import Boolean

from core.math.errors import MathDomainError
from core.math.symbolic_bindings import combine_deferred
from core.math.symbolic_domain import (
    record_restriction,
    region_restriction,
)
from core.math.symbolic_matrix_algebra import (
    is_triangular_matrix,
    matrix_determinant,
)
from core.math.symbolic_power_admission import ensure_symbolic_power_within_budget, symbolic_power
from core.math.symbolic_undefined import finite_complex_condition, undefined_branches
from core.math.symbolic_values import (
    UNEVALUATED_SYMBOLIC_TYPES,
    DomainRestriction,
    require_expression,
    require_matrix,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from core.math.symbolic_values import SymbolicValue

__all__ = (
    "BOUNDED_BODY_FUNCTIONS",
    "bound_body_reachability",
    "record_comparison_restrictions",
    "record_function_restriction",
    "record_operator_restriction",
)

_LOGARITHMS = frozenset({"ln", "log", "log10", "log2"})
BOUNDED_BODY_FUNCTIONS = frozenset({"integrate", "summation", "product"})


def bound_body_reachability(name: str, arguments: Sequence[SymbolicValue]) -> Boolean:
    low = require_expression(arguments[2], position=3)
    high = require_expression(arguments[3], position=4)
    if name != "integrate" and (low.is_finite is False or high.is_finite is False):
        return true
    return Ne(high, low if name == "integrate" else low - 1)


def record_operator_restriction(
    restrictions: list[DomainRestriction],
    operator: ast.operator,
    left: SymbolicValue,
    right: SymbolicValue,
) -> None:
    if isinstance(right, ImmutableMatrix):
        return
    if isinstance(operator, ast.Div | ast.FloorDiv | ast.Mod) and isinstance(right, Expr):
        term = combine_deferred((right,), lambda values: 1 / values[0])
        record_restriction(restrictions, DomainRestriction(term=term, zero=right))
        return
    if not isinstance(operator, ast.Pow) or not isinstance(right, Expr):
        return
    if isinstance(left, Expr):
        ensure_symbolic_power_within_budget(left, right)
    if (
        isinstance(left, ImmutableMatrix)
        and isinstance(right, Integer)
        and right.is_negative is True
    ):
        _record_inverse(restrictions, left)
    elif isinstance(left, Expr) and (
        right.has(*UNEVALUATED_SYMBOLIC_TYPES) or right.is_nonnegative is not True
    ):
        try:
            negative = (
                Lt(right, Integer(0), evaluate=False)
                if right.has(*UNEVALUATED_SYMBOLIC_TYPES)
                else true if right.is_negative is True else Lt(right, Integer(0))
            )
        except TypeError:
            negative = true
        if isinstance(negative, Rel):
            negative = negative.canonical
        record_restriction(
            restrictions,
            DomainRestriction(
                term=combine_deferred(
                    (left, right), lambda values: symbolic_power(values[0], values[1])
                ),
                zero=left,
                condition=negative,
            ),
        )


def record_function_restriction(
    restrictions: list[DomainRestriction], name: str, arguments: Sequence[SymbolicValue]
) -> None:
    if name in ("summation", "product") and len(arguments) == 4:
        low, high = arguments[2:]
        if (
            isinstance(low, Expr)
            and isinstance(high, Expr)
            and low not in (oo, -oo)
            and high not in (oo, -oo)
        ):
            requirement = Contains(high - low, S.Integers)
            if requirement == false:
                raise ValueError("finite summation and product bounds must differ by an integer")
            record_restriction(restrictions, region_restriction(Not(requirement)))
    if name in ("min", "max", "clamp"):
        _record_real_arguments(restrictions, arguments)
    if name in ("comb", "perm"):
        for value in arguments:
            if isinstance(value, Expr) and value.free_symbols:
                record_restriction(
                    restrictions,
                    region_restriction(
                        And(
                            Eq(im(value), Integer(0)),
                            Lt(-oo, re(value)),
                            Lt(re(value), 0),
                            Eq(re(value), floor(re(value))),
                        )
                    ),
                )
    argument = arguments[0] if arguments else None
    if isinstance(argument, ImmutableMatrix):
        if name == "inv":
            _record_inverse(restrictions, argument)
        elif name in ("det", "rank", "eigenvals"):
            if name != "rank":
                require_matrix(argument, position=1, square=True)
            _record_matrix_field(restrictions, argument)
            if name == "rank":
                _record_matrix_field(restrictions, argument.free_symbols)
        return
    if not isinstance(argument, Expr):
        return
    second = arguments[1] if len(arguments) > 1 else None
    if name in _LOGARITHMS:
        record_restriction(restrictions, DomainRestriction(term=log(argument), zero=argument))
        if isinstance(second, Expr):
            record_restriction(restrictions, DomainRestriction(term=log(second), zero=second))
            record_restriction(
                restrictions, DomainRestriction(term=1 / log(second), zero=log(second))
            )
    elif name == "tan":
        record_restriction(
            restrictions,
            DomainRestriction(term=tan(argument, evaluate=False), zero=cos(argument)),
        )
    elif name == "tanh":
        record_restriction(
            restrictions,
            DomainRestriction(term=tanh(argument, evaluate=False), zero=cosh(argument)),
        )
    elif name == "atan":
        record_restriction(
            restrictions, DomainRestriction(term=atan(argument), zero=argument**2 + 1)
        )
    elif name == "atanh":
        record_restriction(
            restrictions, DomainRestriction(term=atanh(argument), zero=argument**2 - 1)
        )
    elif name == "atan2" and isinstance(second, Expr):
        record_restriction(
            restrictions,
            DomainRestriction(
                term=atan2(argument, second, evaluate=False), zero=argument**2 + second**2
            ),
        )
    elif name == "gamma" and argument.free_symbols:
        record_restriction(
            restrictions, DomainRestriction(term=gamma(argument), zero=1 / gamma(argument))
        )
    elif name == "clamp" and len(arguments) == 3:
        _record_bound_order(restrictions, arguments[1], arguments[2])
    elif name == "factorial" and argument.free_symbols:
        record_restriction(
            restrictions,
            DomainRestriction(term=factorial(argument), zero=1 / gamma(argument + 1)),
        )


def _record_bound_order(
    restrictions: list[DomainRestriction], low: SymbolicValue, high: SymbolicValue
) -> None:
    if not (isinstance(low, Expr) and isinstance(high, Expr)):
        return
    try:
        reversed_bounds = Gt(low - high, Integer(0)) if (low - high).is_number else Gt(low, high)
    except TypeError:
        return
    if reversed_bounds not in (true, false):
        record_restriction(restrictions, region_restriction(reversed_bounds))


def _record_inverse(restrictions: list[DomainRestriction], matrix: ImmutableMatrix) -> None:
    require_matrix(matrix, position=1, square=True)
    _record_matrix_field(restrictions, matrix)
    if matrix.free_symbols:
        determinants = (
            tuple(
                matrix_determinant(ImmutableMatrix([[matrix[index, index]]]), certify_floats=True)
                for index in range(matrix.rows)
            )
            if matrix.has(Float) and is_triangular_matrix(matrix)
            else (matrix_determinant(matrix, certify_floats=True),)
        )
        for determinant in determinants:
            record_restriction(restrictions, region_restriction(Eq(determinant, Integer(0))))


def _record_matrix_field(restrictions: list[DomainRestriction], values: Iterable[Expr]) -> None:
    for entry in values:
        membership = finite_complex_condition(entry)
        if membership == false:
            raise MathDomainError(
                "Matrix algebra requires finite, defined scalar entries; substitute finite values first"
            )
        record_restriction(restrictions, region_restriction(Not(membership)))


def record_comparison_restrictions(
    restrictions: list[DomainRestriction],
    operator: ast.cmpop,
    left: Expr | ImmutableMatrix,
    right: Expr | ImmutableMatrix,
) -> None:
    for operand in (left, right):
        if operand.has(AccumBounds):
            record_restriction(restrictions, region_restriction(undefined_branches(operand)))
    if left.has(*UNEVALUATED_SYMBOLIC_TYPES) or right.has(*UNEVALUATED_SYMBOLIC_TYPES):
        raise MathDomainError(
            "Comparisons with unevaluated symbolic operations require a completed value"
        )
    if isinstance(operator, ast.Eq | ast.NotEq):
        _record_equality_domains(restrictions, left, right)
        return
    if isinstance(left, ImmutableMatrix) or isinstance(right, ImmutableMatrix):
        return
    if left.is_extended_real is False or right.is_extended_real is False:
        raise MathDomainError("Invalid comparison: ordered comparisons require real values")
    _record_real_arguments(restrictions, (left, right))


def _record_equality_domains(
    restrictions: list[DomainRestriction],
    left: Expr | ImmutableMatrix,
    right: Expr | ImmutableMatrix,
) -> None:
    for operand in (left, right):
        entries = tuple(operand) if isinstance(operand, ImmutableMatrix) else (operand,)
        for entry in entries:
            for symbol in entry.free_symbols:
                record_restriction(
                    restrictions,
                    DomainRestriction(
                        term=entry,
                        zero=symbol,
                        condition=Not(Contains(symbol, S.Complexes)),
                        nonfinite_bindings=(),
                    ),
                )
    if Eq(left, right) != false:
        return
    pairs: list[tuple[Expr, Expr]]
    if isinstance(left, ImmutableMatrix) and isinstance(right, ImmutableMatrix):
        if left.shape != right.shape:
            return
        pairs = list(zip(left, right, strict=True))
    elif isinstance(left, Expr) and isinstance(right, Expr):
        pairs = [(left, right)]
    else:
        return
    disproved = [(first, second) for first, second in pairs if Eq(first, second) == false]
    if any(not (first.free_symbols | second.free_symbols) for first, second in disproved):
        return
    prerequisites: set[Symbol] = {
        symbol for first, second in disproved for symbol in first.free_symbols | second.free_symbols
    }
    for symbol in prerequisites:
        record_restriction(restrictions, region_restriction(Not(finite_complex_condition(symbol))))


def _record_real_arguments(
    restrictions: list[DomainRestriction], arguments: Sequence[SymbolicValue]
) -> None:
    for value in arguments:
        if not isinstance(value, Expr):
            continue
        if value.is_extended_real is False:
            raise MathDomainError("Ordered operations require real values")
        if value.free_symbols:
            record_restriction(
                restrictions, region_restriction(Ne(im(value, evaluate=False), Integer(0)))
            )
