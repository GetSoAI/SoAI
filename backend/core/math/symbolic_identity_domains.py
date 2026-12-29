"""SoAI - Cardinality of identity domains after complex affine restrictions [backend/core/math/symbolic_identity_domains.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sympy import (
    Abs,
    Add,
    Dummy,
    Eq,
    Expr,
    FiniteSet,
    I,
    Integer,
    Max,
    Min,
    Mul,
    Pow,
    Rel,
    S,
    Tuple,
    conjugate,
    cos,
    cosh,
    exp,
    factorial,
    gamma,
    im,
    linsolve,
    re,
    sin,
    sinh,
    tan,
    tanh,
)
from sympy.logic.boolalg import And, Boolean, Not, Or

from core.math.symbolic_complex_admission import admitted_complex_components
from core.math.symbolic_complex_expansion import ComplexDecompositionLimit
from core.math.symbolic_domain import required_condition, undefined_condition
from core.math.symbolic_expansion_admission import admitted_polynomial
from core.math.symbolic_undefined import condition_at, relation_residual
from core.math.symbolic_values import SYMBOLIC_FAILURES, require_expression, require_expressions

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from sympy import Symbol

    from core.math.symbolic_values import DomainRestriction

__all__ = ("IdentityDomain", "identity_domain", "identity_parameter_domain")

_INTERIOR_SAMPLES = (0, 1, -1, 2, -2, 3)


@dataclass(frozen=True, slots=True)
class IdentityDomain:
    points: tuple[dict[Symbol, Expr], ...] | None
    infinite: bool = False


def identity_parameter_domain(
    unknowns: Sequence[Symbol], restrictions: Sequence[DomainRestriction]
) -> tuple[list[DomainRestriction], Boolean]:
    coordinates = set(unknowns)
    coordinate_restrictions: list[DomainRestriction] = []
    excluded_parameters: list[Boolean] = []
    for restriction in restrictions:
        involved = restriction.term.free_symbols | restriction.zero.free_symbols
        if coordinates.intersection(involved | restriction.condition.free_symbols):
            coordinate_restrictions.append(restriction)
        else:
            excluded_parameters.append(
                And(restriction.condition, Not(required_condition(restriction)))
            )
    return coordinate_restrictions, Or(*excluded_parameters)


def identity_domain(
    unknowns: Sequence[Symbol], restrictions: Sequence[DomainRestriction]
) -> IdentityDomain:
    try:
        coordinates: list[Symbol] = [
            coordinate
            for unknown in unknowns
            for coordinate in (
                Dummy(f"{unknown.name}_real", real=True),
                Dummy(f"{unknown.name}_imaginary", real=True),
            )
        ]
        bindings: dict[Symbol, Expr] = {
            unknown: coordinates[2 * index] + I * coordinates[2 * index + 1]
            for index, unknown in enumerate(unknowns)
        }
        requirement = condition_at(
            And(
                Not(undefined_condition(restrictions, {})).to_nnf(),
                *(
                    Or(Not(restriction.condition), required_condition(restriction))
                    for restriction in restrictions
                ),
            ),
            bindings,
        )
        equations = _affine_equalities(requirement, coordinates)
        if equations is None:
            return IdentityDomain(None)
        if equations:
            solutions = linsolve(equations, coordinates)
            if solutions == S.EmptySet:
                return IdentityDomain(())
            if not isinstance(solutions, FiniteSet) or len(solutions.args) != 1:
                return IdentityDomain(None)
            solution = solutions.args[0]
            if not isinstance(solution, Tuple):
                return IdentityDomain(None)
            point: dict[Symbol, Expr] = dict(
                zip(coordinates, require_expressions(solution.args), strict=True)
            )
        else:
            point = {coordinate: coordinate for coordinate in coordinates}
        remaining = condition_at(requirement, point)
        if remaining == S.false:
            return IdentityDomain(())
        free = set(coordinates).intersection(
            {symbol for value in point.values() for symbol in value.free_symbols}
        )
        if not free:
            if remaining != S.true:
                return IdentityDomain(None)
            selected = {
                unknown: require_expression(value.subs(point, simultaneous=True), position=1)
                for unknown, value in bindings.items()
            }
            excluded = undefined_condition(restrictions, selected)
            if excluded == S.true:
                return IdentityDomain(())
            return IdentityDomain((selected,)) if excluded == S.false else IdentityDomain(None)
        infinite = any(
            _has_interior(
                remaining,
                free,
                {
                    coordinate: Integer(
                        (sample if index % 2 == 0 else 0) if real_line else sample + index
                    )
                    for index, coordinate in enumerate(coordinates)
                    if coordinate in free
                },
            )
            for sample in _INTERIOR_SAMPLES
            for real_line in (False, True)
        )
        return IdentityDomain(None, infinite=infinite)
    except SYMBOLIC_FAILURES:
        return IdentityDomain(None)


def _affine_equalities(condition: Boolean, coordinates: Sequence[Symbol]) -> list[Expr] | None:
    parts = condition.args if isinstance(condition, And) else (condition,)
    equations: list[Expr] = []
    for part in parts:
        if not isinstance(part, Rel) or part.rel_op != "==":
            continue
        residual = relation_residual(part)
        if residual is None:
            return None
        try:
            components = admitted_complex_components(residual)
        except ComplexDecompositionLimit:
            return None
        for expression in components:
            if expression == 0:
                continue
            if not expression.is_polynomial(*coordinates):
                continue
            polynomial = admitted_polynomial(expression, *coordinates)
            if polynomial.total_degree() > 1:
                continue
            if expression.free_symbols - set(coordinates):
                return None
            equations.append(expression)
    return equations


def _has_interior(
    condition: Boolean, coordinates: set[Symbol], point: Mapping[Symbol, Expr]
) -> bool:
    if condition == S.true:
        return True
    if isinstance(condition, And):
        return all(
            isinstance(part, Boolean) and _has_interior(part, coordinates, point)
            for part in condition.args
        )
    if isinstance(condition, Or):
        return any(
            isinstance(part, Boolean) and _has_interior(part, coordinates, point)
            for part in condition.args
        )
    if not isinstance(condition, Rel) or condition.rel_op == "==":
        return False
    difference = relation_residual(condition)
    if difference is None:
        return False
    if condition.rel_op == "!=" and difference.is_polynomial(*coordinates):
        return difference != 0 and bool(difference.free_symbols & coordinates)
    tested = condition_at(condition, point)
    if tested != S.true or not _continuous(difference, point):
        return False
    if condition.rel_op in ("<=", ">="):
        return condition_at(Eq(difference, Integer(0)), point) == S.false
    return True


def _continuous(expression: Expr, point: Mapping[Symbol, Expr]) -> bool:
    if not expression.free_symbols:
        return expression.is_finite is True
    value = require_expression(expression.subs(point, simultaneous=True), position=1)
    if value.is_finite is not True:
        return False
    if expression.is_polynomial(*point):
        return True
    if isinstance(expression, Pow):
        if expression.exp.is_integer is True:
            return _continuous(expression.base, point)
        base = require_expression(expression.base.subs(point, simultaneous=True), position=1)
        return (
            base.is_positive is True
            and _continuous(expression.base, point)
            and _continuous(expression.exp, point)
        )
    if isinstance(
        expression,
        Add
        | Mul
        | Abs
        | Min
        | Max
        | conjugate
        | re
        | im
        | sin
        | cos
        | tan
        | sinh
        | cosh
        | tanh
        | exp
        | gamma
        | factorial,
    ):
        return all(
            isinstance(argument, Expr) and _continuous(argument, point)
            for argument in expression.args
        )
    return False
