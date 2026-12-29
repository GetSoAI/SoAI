"""SoAI - Interior certificates for symbolic integer lattice equalities [backend/core/math/symbolic_integer_lattice.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import Basic, Eq, Integer, Lt, Rel, diff, false, floor, fraction, together
from sympy.logic.boolalg import And, Not, Or

from core.math.symbolic_bindings import substitute_symbols
from core.math.symbolic_guard_logic import settle_connective
from core.math.symbolic_polynomial_coefficients import sparse_polynomial_coefficients
from core.math.symbolic_undefined import condition_at
from core.math.symbolic_values import require_expression
from core.math.symbolic_vanishing import vanishing_coefficients

if TYPE_CHECKING:
    from sympy import Expr, Symbol
    from sympy.logic.boolalg import Boolean

__all__ = (
    "integer_lattice_interior",
    "integer_lattice_operand",
    "is_closed_integer_region",
    "reduce_integer_lattice_region",
)


def integer_lattice_operand(condition: Basic) -> Expr | None:
    if not isinstance(condition, Rel) or condition.rel_op != "==":
        return None
    difference = condition.lhs - condition.rhs
    for rounded in difference.atoms(floor):
        operand = require_expression(rounded.args[0], position=1)
        if difference in (operand - rounded, rounded - operand):
            return operand
    return None


def reduce_integer_lattice_region(condition: Boolean, coordinate: Symbol) -> Boolean:
    operand = integer_lattice_operand(condition)
    if operand is not None and coordinate in operand.free_symbols:
        interior = integer_lattice_interior(operand, coordinate)
        if interior is not None:
            return interior
    if isinstance(condition, And):
        replacements: dict[Basic, Basic] = {}
        guards: list[Boolean] = []
        for part in condition.args:
            operand = integer_lattice_operand(part)
            if operand is None or coordinate not in operand.free_symbols:
                continue
            interior = integer_lattice_interior(operand, coordinate)
            if interior == false:
                return false
            if interior is not None:
                guards.append(interior)
                replacements[operand] = substitute_symbols(operand, {coordinate: Integer(0)})
        if replacements:
            condition = And(*guards, condition_at(condition, replacements))
    if isinstance(condition, And | Or | Not):
        return settle_connective(
            condition, lambda part: reduce_integer_lattice_region(part, coordinate)
        )
    return condition


def is_closed_integer_region(condition: Boolean, symbol: Symbol) -> bool:
    parts = condition.args if isinstance(condition, And) else (condition,)
    for equality in parts:
        argument = integer_lattice_operand(equality)
        if argument is None or not argument.is_polynomial(symbol):
            continue
        negative = Lt(argument, 0)
        if negative not in parts:
            continue
        if all(
            symbol not in part.free_symbols
            or isinstance(part, Rel)
            and part.rel_op == "=="
            and (part.lhs - part.rhs).is_polynomial(symbol)
            for part in parts
            if part not in (equality, negative)
        ):
            return True
    return False


def integer_lattice_interior(value: Expr, coordinate: Symbol) -> Boolean | None:
    if value.is_polynomial(coordinate):
        coefficients = sparse_polynomial_coefficients(value, coordinate)
        constant = coefficients.pop(0, Integer(0))
        return And(
            *(Eq(coefficient, Integer(0)) for coefficient in coefficients.values()),
            Eq(constant, floor(constant)),
        )
    if value.free_symbols == {coordinate} and value.is_rational_function(coordinate):
        derivative, _denominator = fraction(together(diff(value, coordinate)))
        if vanishing_coefficients(derivative, coordinate) == false:
            return false
    return None
