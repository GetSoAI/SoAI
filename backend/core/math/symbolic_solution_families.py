"""SoAI - Validated solution families and their admitted parameter sets [backend/core/math/symbolic_solution_families.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    Complement,
    ConditionSet,
    Dummy,
    Eq,
    FiniteSet,
    Float,
    ImageSet,
    Integer,
    Lambda,
    Pow,
    Rational,
    S,
    Union,
    diff,
    fraction,
    log,
    together,
)
from sympy.logic.boolalg import And, Boolean, Not, Or

from core.math.result_projection import (
    OUTCOME_INFINITELY_MANY,
    OUTCOME_SOLUTIONS,
    OUTCOME_UNDETERMINED,
)
from core.math.symbolic_condition_sets import condition_set
from core.math.symbolic_domain import required_condition
from core.math.symbolic_exclusions import describe_set, excluded_points
from core.math.symbolic_expansion_admission import admitted_polynomial
from core.math.symbolic_solution_checks import solution_validity
from core.math.symbolic_text import describe_condition
from core.math.symbolic_undefined import condition_at, reports_undefined
from core.math.symbolic_values import SymbolicOutcome, require_expression
from core.math.symbolic_vanishing import zero_set

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from sympy import Expr, Set, Symbol

    from core.math.symbolic_values import DomainRestriction

__all__ = ("checked_solution_families", "family_outcome")


def family_outcome(
    checked: Set,
    admitted: Set,
    symbol: Symbol,
    restrictions: Sequence[DomainRestriction],
    *,
    real_only: bool,
    requirement: Boolean,
) -> SymbolicOutcome:
    text = describe_set(checked, symbol)
    numbers = checked.atoms(Float) | requirement.atoms(Float)
    excluded = excluded_points(restrictions, symbol, approximate_numbers=numbers)
    if excluded:
        text = f"{text}, except {excluded}"
    exclusion = (
        f", excluding {excluded} where the original expression is undefined" if excluded else ""
    )
    condition = "" if requirement == S.true else f" when {describe_condition(requirement)}"
    infinite = _has_infinite_solutions(admitted)
    resolved = infinite or admitted.is_finite_set is True
    description = "infinitely many solutions" if infinite else "all solutions"
    real_only = real_only or admitted.is_subset(S.Reals) is True
    scope = (
        " over the real numbers" if real_only else ", including complex ones" if infinite else ""
    )
    return SymbolicOutcome(
        outcome=(
            OUTCOME_INFINITELY_MANY
            if infinite
            else OUTCOME_SOLUTIONS if resolved else OUTCOME_UNDETERMINED
        ),
        text=text,
        note=(
            f"{description}{scope}{condition}{exclusion}"
            if resolved
            else f"the solution set is conditional or could not be verified; its cardinality is undetermined{condition}{exclusion}"
        ),
        approximate_numbers=tuple(numbers),
    )


def checked_solution_families(
    values: Set,
    expression: Expr,
    symbol: Symbol,
    restrictions: Sequence[DomainRestriction],
    requirement: Boolean,
) -> tuple[Set, Set]:
    if isinstance(values, Union):
        parts = [
            checked_solution_families(part, expression, symbol, restrictions, requirement)
            for part in values.args
        ]
        return Union(*(part[0] for part in parts)), Union(*(part[1] for part in parts))
    if isinstance(values, Complement):
        base, removed = values.args
        checked, admitted = checked_solution_families(
            base, expression, symbol, restrictions, requirement
        )
        return Complement(checked, removed), Complement(admitted, removed)
    if isinstance(values, ImageSet):
        return _checked_image(values, expression, symbol, restrictions, requirement)
    checked = condition_set(
        And(requirement, Eq(expression, Integer(0))), symbol, values, find_zeros=zero_set
    )
    return checked, condition_set(
        _requirements(restrictions, {symbol: symbol}), symbol, checked, find_zeros=zero_set
    )


def _checked_image(
    values: ImageSet,
    expression: Expr,
    symbol: Symbol,
    restrictions: Sequence[DomainRestriction],
    requirement: Boolean,
) -> tuple[Set, Set]:
    function = values.args[0]
    if len(values.base_sets) != 1 or len(function.variables) != 1:
        checked = condition_set(
            And(requirement, Eq(expression, Integer(0))), symbol, values, find_zeros=zero_set
        )
        return checked, condition_set(
            _requirements(restrictions, {symbol: symbol}), symbol, checked, find_zeros=zero_set
        )
    (base,) = values.base_sets
    (bound,) = function.variables
    index = (
        Dummy(bound.name, integer=True)
        if base.is_subset(S.Integers) is True
        else Dummy(bound.name, real=True) if base.is_subset(S.Reals) is True else Dummy(bound.name)
    )
    generator = require_expression(function.expr.subs(bound, index), position=1)
    point = {symbol: generator}
    validity = solution_validity(
        expression, point, condition_at(requirement, point), periodic_parameters=(index,)
    )
    if validity is None:
        if reports_undefined(generator) or not generator.has(Float):
            return S.EmptySet, S.EmptySet
        unresolved = ConditionSet(
            symbol, And(requirement, Eq(expression, Integer(0), evaluate=False)), values
        )
        return unresolved, condition_set(
            _requirements(restrictions, {symbol: symbol}), symbol, unresolved, find_zeros=zero_set
        )
    checked_base = condition_set(_requirements(validity, {}), index, base, find_zeros=zero_set)
    admitted_base = condition_set(
        _requirements(restrictions, point), index, checked_base, find_zeros=zero_set
    )
    checked = (
        values
        if checked_base == base and index in generator.free_symbols
        else _image(generator, index, checked_base)
    )
    admitted = checked if admitted_base == checked_base else _image(generator, index, admitted_base)
    return checked, admitted


def _requirements(
    restrictions: Sequence[DomainRestriction], point: Mapping[Symbol, Expr]
) -> Boolean:
    return And(
        *(
            Or(
                Not(condition_at(restriction.condition, point)),
                condition_at(required_condition(restriction), point),
            )
            for restriction in restrictions
        )
    )


def _image(generator: Expr, index: Symbol, domain: Set) -> Set:
    if domain == S.EmptySet:
        return domain
    if isinstance(domain, FiniteSet):
        return FiniteSet(*(generator.subs(index, value) for value in domain.args))
    return ImageSet(Lambda(index, generator), domain)


def _has_infinite_solutions(values: Set) -> bool:
    if isinstance(values, Union):
        return any(_has_infinite_solutions(part) for part in values.args)
    if isinstance(values, Complement):
        base, removed = values.args
        return removed.is_finite_set is True and _has_infinite_solutions(base)
    if isinstance(values, ConditionSet):
        return values.sym not in values.condition.free_symbols and _has_infinite_solutions(
            values.base_set
        )
    if isinstance(values, ImageSet):
        function = values.args[0]
        if len(values.base_sets) != 1 or len(function.variables) != 1:
            return False
        (base,) = values.base_sets
        (index,) = function.variables
        assumptions = base.condition if isinstance(base, ConditionSet) else S.true
        return _has_infinite_solutions(base) and _finite_fibres(function.expr, index, assumptions)
    return values.is_finite_set is False


def _finite_fibres(expression: Expr, symbol: Symbol, assumptions: Boolean) -> bool:
    if symbol not in expression.free_symbols:
        return False
    if expression.is_rational_function(symbol):
        numerator, _denominator = fraction(together(diff(expression, symbol)))
        return any(
            coefficient.is_zero is False or And(assumptions, Eq(coefficient, Integer(0))) == S.false
            for coefficient in admitted_polynomial(numerator, symbol).all_coeffs()
        )
    constant, varying = expression.as_independent(symbol, as_Add=True)
    if constant != Integer(0):
        return _finite_fibres(varying, symbol, assumptions)
    factor, varying = expression.as_independent(symbol, as_Add=False)
    if factor != Integer(1) and factor.is_zero is False:
        return _finite_fibres(varying, symbol, assumptions)
    if isinstance(expression, Pow) and isinstance(expression.exp, Rational):
        return expression.exp != Integer(0) and _finite_fibres(expression.base, symbol, assumptions)
    if isinstance(expression, log) and len(expression.args) == 1:
        return _finite_fibres(
            require_expression(expression.args[0], position=1), symbol, assumptions
        )
    return False
