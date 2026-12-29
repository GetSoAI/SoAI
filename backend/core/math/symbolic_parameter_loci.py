"""SoAI - Bounded parameter zero loci with explicit pivot strata [backend/core/math/symbolic_parameter_loci.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sympy import (
    Add,
    Dummy,
    Eq,
    Equality,
    Expr,
    Float,
    I,
    Integer,
    Mul,
    Ne,
    Pow,
    Rational,
    S,
    Symbol,
    Tuple,
    default_sort_key,
    diff,
    factor,
    fraction,
    minimal_polynomial,
    nan,
    preorder_traversal,
    simplify,
    together,
    zoo,
)
from sympy.logic.boolalg import And, Boolean, Not, Or

from core.math.errors import MathExpressionError
from core.math.expression_limits import MAX_INTEGER_BITS
from core.math.symbolic_domain import required_condition
from core.math.symbolic_expansion_admission import (
    admit_dense_polynomial,
    admit_symbolic_expansion,
    admitted_polynomial,
)
from core.math.symbolic_factors import zero_factors
from core.math.symbolic_integer_budget import substitute_with_integer_budget
from core.math.symbolic_parameter_specialization import parameter_pole_difference
from core.math.symbolic_polynomial_components import solve_polynomial_components
from core.math.symbolic_solution_checks import solution_validity
from core.math.symbolic_values import SYMBOLIC_FAILURES, require_expression

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = (
    "ParameterLocus",
    "critical_parameter_loci",
    "generated_solution_conditions",
    "parameter_pole_cover",
)

_MAX_ELIMINATION_DEPTH = 12
_MAX_RADICAL_POLE_OPERATIONS = 32
_MAX_RADICAL_POLE_EXTENSION = 128


@dataclass(frozen=True, slots=True)
class ParameterLocus:
    values: dict[Symbol, Expr]
    condition: Boolean


def generated_solution_conditions(
    solutions: Sequence[dict[Symbol, Expr]],
    targets: Sequence[Expr | Boolean],
    unknowns: set[Symbol],
) -> tuple[list[Expr], bool]:
    original = Tuple(*targets)
    parameters = original.free_symbols - unknowns
    generated = Tuple(*dict.fromkeys(value for point in solutions for value in point.values()))
    try:
        exceptional = parameter_pole_difference(generated, original, parameters)
        conditions, complete = parameter_pole_cover(exceptional, parameters)
        return (conditions, True) if complete else ([], False)
    except SYMBOLIC_FAILURES:
        return [], False


def parameter_pole_cover(exceptional: Boolean, parameters: set[Symbol]) -> tuple[list[Expr], bool]:
    equalities = sorted(exceptional.atoms(Equality), key=default_sort_key)
    uncovered = exceptional.xreplace(dict.fromkeys(equalities, S.false))
    complete = uncovered == S.false or simplify(uncovered) == S.false
    conditions: list[Expr] = []
    for equality in equalities:
        expression = require_expression(equality.lhs - equality.rhs, position=1)
        coefficient: Expr | None
        if expression.is_polynomial(*parameters):
            coefficient = expression
        else:
            coefficient = _radical_pole_coefficient(expression)
        if (
            coefficient is None
            or coefficient.is_zero is True
            or not coefficient.is_polynomial(*parameters)
        ):
            complete = False
        elif coefficient.free_symbols and coefficient not in conditions:
            conditions.append(coefficient)
    return conditions, complete


def _radical_pole_coefficient(value: Expr) -> Expr | None:
    remaining_operations = _MAX_RADICAL_POLE_OPERATIONS
    remaining_extension = _MAX_RADICAL_POLE_EXTENSION
    coefficient_bits = 0
    radicals: set[Pow] = set()
    if value.has(I):
        remaining_extension //= 2
    for node in preorder_traversal(value):
        if isinstance(node, Pow):
            if not isinstance(node.exp, Rational):
                return None
            remaining_operations -= max(1, abs(int(node.exp.p)))
            if node not in radicals:
                remaining_extension //= int(node.exp.q)
                radicals.add(node)
        elif isinstance(node, Add | Mul):
            remaining_operations -= len(node.args) - 1
        elif isinstance(node, Rational):
            coefficient_bits += int(node.p).bit_length() + int(node.q).bit_length()
        elif not isinstance(node, Symbol) and node != I:
            return None
        if remaining_operations < 0 or remaining_extension < 1:
            return None
    if coefficient_bits * _MAX_RADICAL_POLE_EXTENSION > MAX_INTEGER_BITS * remaining_extension:
        return None
    coordinate: Symbol = Dummy("parameter_pole")
    try:
        admit_symbolic_expansion(value)
        certificate = fraction(together(minimal_polynomial(value, coordinate)))[0]
        polynomial = admitted_polynomial(certificate, coordinate)
        residual = substitute_with_integer_budget(
            certificate, {coordinate: value}, simultaneous=True
        )
        admit_symbolic_expansion(residual)
        if not polynomial.is_zero and simplify(residual) == 0:
            return polynomial.all_coeffs()[-1]
    except (MathExpressionError, *SYMBOLIC_FAILURES):
        return None
    return None


def critical_parameter_loci(
    conditions: Sequence[Expr], seeds: Sequence[dict[Symbol, Expr]], *, maximum: int
) -> tuple[list[ParameterLocus], bool]:
    found: list[ParameterLocus] = []
    complete = True
    for seed in seeds:
        locus = _locus(seed, S.true)
        if locus is not None:
            found.append(locus)
        complete &= locus is not None and all(
            not fraction(together(value))[1].free_symbols for value in seed.values()
        )
    for condition in conditions:
        symbols = sorted(condition.free_symbols, key=default_sort_key)
        numerator, denominator = fraction(together(condition))
        if not symbols or not numerator.is_polynomial(*symbols):
            complete = False
            continue
        admit_dense_polynomial(numerator)
        try:
            if condition.has(Float) and _linear_choice([numerator], symbols) is None:
                complete = False
                continue
            components = (
                zero_factors(factor(numerator)) if not numerator.has(Float) else [numerator]
            )
            candidates: list[ParameterLocus] = []
            resolved = True
            for component in components:
                component_loci, component_complete = _eliminate(
                    [component], symbols, maximum=maximum, depth=0
                )
                candidates.extend(component_loci)
                resolved &= component_complete
        except SYMBOLIC_FAILURES:
            complete = False
            continue
        complete &= resolved and not denominator.free_symbols
        for candidate in candidates:
            if candidate not in found:
                found.append(candidate)
    if len(found) > maximum:
        return found[:maximum], False
    return found, complete


def _eliminate(
    expressions: Sequence[Expr],
    symbols: Sequence[Symbol],
    *,
    maximum: int,
    depth: int,
) -> tuple[list[ParameterLocus], bool]:
    equations = list(
        dict.fromkeys(fraction(together(value))[0] for value in expressions if value != 0)
    )
    if any(not equation.free_symbols and equation.is_zero is False for equation in equations):
        return [], True
    if not equations:
        return [ParameterLocus({}, S.true)], True
    if depth >= _MAX_ELIMINATION_DEPTH or not symbols:
        return [], False
    choice = _linear_choice(equations, symbols)
    if choice is None:
        solved = solve_polynomial_components(equations, symbols)
        if solved is None:
            return [], False
        candidates, complete = solved
        loci = [
            locus
            for values in candidates
            if (locus := _checked_locus(equations, values)) is not None
        ]
        return loci[:maximum], complete and len(loci) == len(candidates) <= maximum
    index, symbol, coefficient, constant = choice
    remaining = [name for name in symbols if name != symbol]
    others = [equation for position, equation in enumerate(equations) if position != index]
    value = -constant / coefficient
    generic, complete = _eliminate(
        [require_expression(equation.subs(symbol, value), position=1) for equation in others],
        remaining,
        maximum=maximum,
        depth=depth + 1,
    )
    found: list[ParameterLocus] = []
    for child in generic:
        values = {
            symbol: require_expression(value.subs(child.values, simultaneous=True), position=1),
            **child.values,
        }
        guard = Ne(
            require_expression(coefficient.subs(child.values, simultaneous=True), position=1),
            Integer(0),
        )
        locus = _locus(values, And(child.condition, guard))
        if locus is not None:
            found.append(locus)
    if coefficient.is_zero is not False:
        singular, resolved = _eliminate(
            [coefficient, constant, *others],
            remaining,
            maximum=maximum,
            depth=depth + 1,
        )
        complete &= resolved
        found.extend(locus for locus in singular if locus not in found)
    if len(found) > maximum:
        return found[:maximum], False
    return found, complete


def _linear_choice(
    equations: Sequence[Expr], symbols: Sequence[Symbol]
) -> tuple[int, Symbol, Expr, Expr] | None:
    choices: list[tuple[int, Symbol, Expr, Expr]] = []
    approximate = any(equation.has(Float) for equation in equations)
    for index, equation in enumerate(equations):
        for symbol in symbols:
            polynomial = admitted_polynomial(equation, symbol)
            if polynomial.degree() == 1:
                coefficient, constant = polynomial.all_coeffs()
                if approximate:
                    coefficient = diff(equation, symbol)
                    if isinstance(coefficient, Float):
                        if (coefficient - 1).is_zero is True:
                            coefficient = Integer(1)
                        elif (coefficient + 1).is_zero is True:
                            coefficient = Integer(-1)
                    if coefficient not in (Integer(1), Integer(-1)):
                        continue
                    constant = require_expression(equation.subs(symbol, Integer(0)), position=1)
                choices.append((index, symbol, coefficient, constant))
    return min(
        choices,
        key=lambda choice: (bool(choice[2].free_symbols), default_sort_key(choice[1]), choice[0]),
        default=None,
    )


def _locus(values: dict[Symbol, Expr], requirement: Boolean) -> ParameterLocus | None:
    if any(value.has(zoo, nan) for value in values.values()):
        return None
    conditions: list[Boolean] = [requirement]
    for symbol, value in values.items():
        numerator, denominator = fraction(together(symbol - value))
        if denominator.free_symbols:
            conditions.extend((Ne(denominator, Integer(0)), Eq(numerator, Integer(0))))
        else:
            conditions.append(Eq(symbol, value))
    condition = And(*conditions)
    return None if condition == S.false else ParameterLocus(values, condition)


def _checked_locus(equations: Sequence[Expr], values: dict[Symbol, Expr]) -> ParameterLocus | None:
    requirements: list[Boolean] = []
    for equation in equations:
        validity = solution_validity(equation, values)
        if validity is None:
            return None
        requirements.extend(
            Or(Not(restriction.condition), required_condition(restriction))
            for restriction in validity
        )
    return _locus(values, And(*requirements))
