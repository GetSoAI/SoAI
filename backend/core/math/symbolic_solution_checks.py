"""SoAI - Validity conditions that make a candidate solution enforceable [backend/core/math/symbolic_solution_checks.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    Abs,
    Add,
    Contains,
    Dummy,
    Expr,
    Float,
    Integer,
    Mul,
    Ne,
    Not,
    Piecewise,
    Rational,
    Rel,
    S,
    Symbol,
    cancel,
    default_sort_key,
    diff,
    exp,
    expand,
    fraction,
    log,
    piecewise_fold,
    together,
)
from sympy.logic.boolalg import Boolean

from core.math.result_projection import (
    OUTCOME_NO_SOLUTION,
    OUTCOME_PARTIAL_SOLUTIONS,
    OUTCOME_SOLUTIONS,
    OUTCOME_UNDETERMINED,
)
from core.math.symbolic_calculus_domains import record_generated_restrictions
from core.math.symbolic_complex_admission import admitted_complex_components
from core.math.symbolic_complex_expansion import ComplexDecompositionLimit
from core.math.symbolic_domain import is_excluded, region_restriction
from core.math.symbolic_expansion_admission import admitted_polynomial
from core.math.symbolic_piecewise_forms import real_piecewise, undefined_region
from core.math.symbolic_precision import bounded_float_replacements
from core.math.symbolic_text import format_symbolic_text
from core.math.symbolic_undefined import condition_at, reports_undefined
from core.math.symbolic_values import (
    SYMBOLIC_FAILURES,
    SymbolicOutcome,
    float_precision_bits,
    require_expression,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from sympy import FiniteSet

    from core.math.symbolic_values import DomainRestriction

__all__ = (
    "as_relations",
    "finite_solutions",
    "solution_validity",
)


def solution_validity(
    expression: Expr,
    point: Mapping[Symbol, Expr],
    requirement: Boolean = S.true,
    *,
    periodic_parameters: Sequence[Symbol] = (),
) -> tuple[DomainRestriction, ...] | None:
    if requirement == S.false or any(_nonfinite_arithmetic(value) for value in point.values()):
        return None
    restrictions: list[DomainRestriction] = []
    for value in point.values():
        record_generated_restrictions(restrictions, value)
    if len(point) > 1:
        restrictions = [
            region_restriction(undefined_region(restriction)) for restriction in restrictions
        ]
    if requirement != S.true:
        restrictions.append(region_restriction(Not(requirement)))
    substituted = require_expression(expression.subs(point, simultaneous=True), position=1)
    try:
        if periodic_parameters and substituted.is_zero is not True:
            substituted = require_expression(substituted.rewrite(log).rewrite(exp), position=1)
        residual = cancel(substituted)
    except SYMBOLIC_FAILURES:
        residual = substituted
    if (
        residual.free_symbols
        and not _nonfinite_arithmetic(residual)
        and isinstance(requirement, Rel)
        and requirement.rel_op in ("<", "<=", ">", ">=")
    ):
        for coordinate, bound in (
            (requirement.lhs, requirement.rhs),
            (requirement.rhs, requirement.lhs),
        ):
            if isinstance(coordinate, Symbol) and bound.is_real is True:
                residual = require_expression(
                    piecewise_fold(
                        Piecewise(
                            (real_piecewise(residual, coordinate), requirement),
                            (Integer(0), S.true),
                        )
                    ),
                    position=1,
                )
                break
    if _nonfinite_arithmetic(residual):
        return None
    if residual.is_zero is True or _within_rounding_error(expression, point):
        return tuple(restrictions)
    if not residual.free_symbols and residual.is_zero is False:
        return None
    restrictions.append(
        region_restriction(Ne(residual, Integer(0), evaluate=bool(residual.free_symbols)))
    )
    return tuple(restrictions)


def _nonfinite_arithmetic(value: Expr) -> bool:
    return reports_undefined(value) or (
        isinstance(value, Add | Mul)
        and any(
            _nonfinite_arithmetic(argument) for argument in value.args if isinstance(argument, Expr)
        )
    )


def finite_solutions(
    solution_set: FiniteSet,
    expression: Expr,
    symbol: Symbol,
    restrictions: Sequence[DomainRestriction],
    *,
    real_only: bool,
    requirement: Boolean,
    condition: str,
) -> SymbolicOutcome:
    candidates = sorted(solution_set.args, key=default_sort_key)
    validity: dict[Expr, tuple[DomainRestriction, ...]] = {}
    unresolved: list[Expr] = []
    for candidate in candidates:
        value = candidate
        point = {symbol: value}
        needed = condition_at(requirement, point)
        if needed == S.false or is_excluded(restrictions, point):
            continue
        valid = solution_validity(expression, point, needed)
        if valid is None and value.has(Float) and not _nonfinite_arithmetic(value):
            inverse = _logarithmic_candidate(expression, symbol)
            if inverse is not None:
                value = inverse
                point = {symbol: value}
                needed = condition_at(requirement, point)
                if needed == S.false or is_excluded(restrictions, point):
                    continue
                valid = solution_validity(expression, point, needed)
            if valid is None:
                unresolved.append(value)
        if valid is not None:
            validity[value] = valid
    solutions = tuple(validity)
    if unresolved:
        prefix = f"{format_symbolic_text(list(solutions))}; " if solutions else ""
        return SymbolicOutcome(
            outcome=OUTCOME_PARTIAL_SOLUTIONS if solutions else OUTCOME_UNDETERMINED,
            text=f"{prefix}unverified rounded candidates: {format_symbolic_text(unresolved)}",
            note=f"rounded candidates could not be verified at their carried precision; their existence and completeness remain undetermined{condition}",
            items=solutions,
            item_restrictions=tuple(validity.values()),
            approximate_numbers=tuple(
                requirement.atoms(Float)
                | {number for value in unresolved for number in value.atoms(Float)}
            ),
        )
    if not solutions:
        return SymbolicOutcome(
            outcome=OUTCOME_NO_SOLUTION,
            text="no solution",
            note="no candidate is defined and satisfies the original equation, so there is no solution",
        )
    completeness = "all real solutions" if real_only else "all solutions, including complex ones"
    removed = (
        "; candidates that were undefined or did not satisfy the original equation were removed"
        if len(solutions) < len(candidates)
        else ""
    )
    return SymbolicOutcome(
        outcome=OUTCOME_SOLUTIONS,
        text=format_symbolic_text(list(solutions)),
        note=f"{completeness}{condition}{removed}",
        items=solutions,
        item_restrictions=tuple(validity.values()),
        approximate_numbers=tuple(requirement.atoms(Float)),
    )


def _logarithmic_candidate(expression: Expr, symbol: Symbol) -> Expr | None:
    coordinate = Dummy("logarithm")
    linear = require_expression(expression.xreplace({log(symbol): coordinate}), position=1)
    if symbol in linear.free_symbols or not linear.is_polynomial(coordinate):
        return None
    polynomial = admitted_polynomial(linear, coordinate)
    if polynomial.degree() != 1:
        return None
    coefficient = diff(linear, coordinate)
    constant = require_expression(linear.subs(coordinate, Integer(0)), position=1)
    if coefficient not in (Integer(-1), Integer(1)):
        return None
    target = -constant / coefficient
    if target.is_real is not True or target.is_finite is not True:
        return None
    return exp(target, evaluate=False)


def _within_rounding_error(expression: Expr, point: Mapping[Symbol, Expr]) -> bool:
    approximate = expression.atoms(Float) | {
        number for value in point.values() for number in value.atoms(Float)
    }
    if not approximate or not expression.is_polynomial(*point):
        return False
    exact = bounded_float_replacements(expression)
    for value in point.values():
        exact.update(bounded_float_replacements(value))
    exact_point = {
        symbol: require_expression(value.xreplace(exact), position=1)
        for symbol, value in point.items()
    }
    expanded = expand(require_expression(expression.xreplace(exact), position=1))
    terms = expanded.args if isinstance(expanded, Add) else (expanded,)
    substituted = [
        together(require_expression(term.subs(exact_point, simultaneous=True), position=1))
        for term in terms
    ]
    parameters = sorted(
        {symbol for term in substituted for symbol in term.free_symbols}, key=default_sort_key
    )
    denominator = Mul(*{fraction(term)[1] for term in substituted})
    coefficients: dict[Expr, list[Expr]] = {}
    for term in substituted:
        expanded = expand(term * denominator)
        for component in expanded.args if isinstance(expanded, Add) else (expanded,):
            coefficient, monomial = require_expression(component, position=1).as_independent(
                *parameters, as_Add=False
            )
            if coefficient.is_finite is not True:
                return False
            if monomial not in coefficients:
                coefficients[monomial] = []
            coefficients[monomial].append(coefficient)
    precision = min(float_precision_bits(number) for number in approximate)
    operations = 2 * admitted_polynomial(
        expression, *(point or (Dummy("constant"),))
    ).total_degree() + len(terms)
    relative_error = operations * Rational(1, 2) ** (precision - 1)
    if relative_error >= 1:
        raise ValueError(
            "the numerical solution cannot be verified at its carried precision; use exact coefficients or increase the precision with N(expr, digits)"
        )
    tolerance = relative_error / (1 - relative_error)
    try:
        return all(
            (
                _coefficient_norm(Add(*values))
                <= tolerance * Add(*(_coefficient_norm(value) for value in values))
            )
            == S.true
            for values in coefficients.values()
        )
    except ComplexDecompositionLimit:
        return False


def _coefficient_norm(value: Expr) -> Expr:
    return Add(
        *(
            Rational(abs(part.p), part.q) if isinstance(part, Rational) else Abs(part)
            for part in admitted_complex_components(value)
        )
    )


def as_relations(condition: Boolean) -> Boolean:
    if not isinstance(condition, Contains):
        return condition
    element, values = condition.args
    probe = Dummy("value", real=True)
    relations = values.as_relational(probe).xreplace({probe: element})
    return relations if isinstance(relations, Boolean) else condition
