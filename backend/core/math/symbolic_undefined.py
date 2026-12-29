"""SoAI - Where symbolic values and conditions are undefined at a point [backend/core/math/symbolic_undefined.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import itertools
from typing import TYPE_CHECKING

from sympy import (
    AccumBounds,
    Basic,
    Contains,
    Dummy,
    Eq,
    Expr,
    Float,
    Integer,
    Piecewise,
    Rel,
    S,
    Symbol,
    Tuple,
    false,
    nan,
    oo,
    piecewise_fold,
    simplify,
    true,
    zoo,
)
from sympy.logic.boolalg import And, Boolean, Not, Or

from core.math.symbolic_bindings import (
    substitute_operation_operands,
    substitute_symbols,
    transform_deferred,
)
from core.math.symbolic_complex_admission import admitted_complex_components
from core.math.symbolic_precision import evaluate_symbolic_precision, stable_real_sum
from core.math.symbolic_values import UNEVALUATED_SYMBOLIC_TYPES, require_boolean_condition
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping, Sequence

    from core.math.symbolic_values import Substitution, SymbolicValue

__all__ = (
    "oscillation_condition",
    "absorb_undefined",
    "condition_at",
    "decided_relations",
    "expression_value_nodes",
    "finite_complex_condition",
    "has_nonfinite_value",
    "numerically_zero",
    "relation_residual",
    "reports_undefined",
    "term_reachability",
    "undefined_branches",
    "undefined_when",
)

_MAX_UNDECIDED_RELATIONS = 3
_NUMERIC_DIGITS = 50


def condition_at(condition: Boolean, point: Substitution) -> Boolean:
    point = {key: Integer(item) if is_strict_int(item) else item for key, item in point.items()}
    try:
        masks: dict[Basic, Basic] = {}
        memberships: dict[Basic, Basic] = {}
        for membership in condition.atoms(Contains):
            element, domain = membership.args
            if domain != S.Complexes or element == nan:
                continue
            marker = Dummy("finite_complex")
            masks[membership] = marker
            try:
                memberships[marker] = finite_complex_condition(substitute_symbols(element, point))
            except (TypeError, ValueError, ArithmeticError):
                memberships[marker] = false
        resolved = substitute_symbols(condition.xreplace(masks), point).xreplace(memberships)
    except TypeError:
        return _possible_condition(condition, point)
    return decided_relations(resolved) if isinstance(resolved, Boolean) else true


def finite_complex_condition(value: Basic) -> Boolean:
    if isinstance(value, Expr) and value.has(AccumBounds) and value.has(Piecewise):
        value = piecewise_fold(value)
    if not isinstance(value, Expr):
        return false
    if isinstance(value, Piecewise):
        branches: list[Boolean] = []
        reached: Boolean = true
        for branch in value.args:
            branches.append(And(reached, branch.cond, finite_complex_condition(branch.expr)))
            reached = And(reached, Not(branch.cond))
        return Or(*branches)
    if value.has(AccumBounds):
        return Not(undefined_branches(value))
    if value.has(*UNEVALUATED_SYMBOLIC_TYPES):
        return Contains(value, S.Complexes, evaluate=False)
    if value.is_finite is True and (
        value.is_real is True
        or (isinstance(value, Symbol) and value.assumptions0.get("complex") is True)
    ):
        return true
    if not value.free_symbols and value.has(oo):
        value = substitute_operation_operands(value, {})
    if value.free_symbols:
        return Contains(value, S.Complexes, evaluate=False)
    membership = Contains(Tuple(*admitted_complex_components(value)), S.Complexes)
    return (
        membership if membership in (true, false) else Contains(value, S.Complexes, evaluate=False)
    )


def decided_relations(condition: Boolean) -> Boolean:
    decided: dict[Basic, Basic] = {}
    for relation in condition.atoms(Rel):
        if relation.free_symbols:
            continue
        truth = _numeric_relation(relation)
        if truth is not None:
            decided[relation] = truth
    if not decided:
        return condition
    resolved = condition.xreplace(decided)
    return resolved if isinstance(resolved, Boolean) else condition


def numerically_zero(value: Expr) -> bool:
    if value.has(*UNEVALUATED_SYMBOLIC_TYPES):
        return False
    if value.is_zero is not None or not value.is_number:
        return value.is_zero is True
    if simplify(value) == 0:
        return True
    try:
        approximate = evaluate_symbolic_precision(value, _NUMERIC_DIGITS)
    except (TypeError, ValueError, ArithmeticError):
        return False
    return approximate.is_zero is True


def reports_undefined(value: SymbolicValue | None) -> bool:
    return isinstance(value, Expr) and (
        value == nan or (not value.has(*UNEVALUATED_SYMBOLIC_TYPES) and value.is_finite is False)
    )


def expression_value_nodes(value: Expr, *opaque: type[Expr]) -> Iterator[Expr]:
    pending = [value]
    visited: set[Expr] = set()
    while pending:
        current = pending.pop()
        if current in visited or isinstance(current, opaque):
            continue
        visited.add(current)
        yield current
        if isinstance(current, Piecewise):
            pending.extend(branch.expr for branch in current.args)
        else:
            pending.extend(argument for argument in current.args if isinstance(argument, Expr))


def has_nonfinite_value(value: Expr, *opaque: type[Expr]) -> bool:
    return any(term in (oo, -oo, zoo, nan) for term in expression_value_nodes(value, *opaque))


def relation_residual(relation: Rel) -> Expr | None:
    if any(
        has_nonfinite_value(operand, *UNEVALUATED_SYMBOLIC_TYPES)
        for operand in (relation.lhs, relation.rhs)
    ):
        return None
    if relation.has(Float) and isinstance(relation.lhs, Expr) and isinstance(relation.rhs, Expr):
        return stable_real_sum((relation.lhs, -relation.rhs))
    return relation.lhs - relation.rhs


def absorb_undefined(
    operands: Sequence[SymbolicValue],
    result: SymbolicValue,
    point: Mapping[Symbol, Expr] | None = None,
    bound: Symbol | None = None,
) -> SymbolicValue:
    if not isinstance(result, Basic) or result.has(zoo, nan) or reports_undefined(result):
        return result
    preserves_oscillation = result.has(AccumBounds)
    undefined = condition_at(
        Or(
            *(
                require_boolean_condition(transform_deferred(operand, undefined_branches))
                for operand in operands
                if isinstance(operand, Basic)
                and (
                    operand.has(zoo, nan)
                    or (not preserves_oscillation and operand.has(AccumBounds))
                )
            )
        ),
        point or {},
    )
    if undefined == true:
        return nan
    if undefined == false or not isinstance(result, Expr) or bound in undefined.free_symbols:
        return result
    return undefined_when(result, undefined)


def undefined_when(result: Expr, condition: Boolean) -> Expr:
    return piecewise_fold(Piecewise((nan, condition), (result, true)))


def term_reachability(
    value: Basic,
    term: Basic,
    *,
    include_conditions: bool = True,
    opaque_deferred: bool = False,
) -> Boolean:
    conditions: list[Boolean] = []
    pending: list[tuple[Basic, Boolean]] = [(value, true)]
    visited: set[tuple[Basic, Boolean]] = set()
    while pending:
        current, reached = pending.pop()
        if reached == false or (current, reached) in visited or not current.has(term):
            continue
        visited.add((current, reached))
        if (
            current == term
            or not current.has(Piecewise)
            or opaque_deferred
            and isinstance(current, UNEVALUATED_SYMBOLIC_TYPES)
        ):
            conditions.append(reached)
        elif isinstance(current, Piecewise):
            for branch in current.args:
                if include_conditions:
                    pending.append((branch.cond, reached))
                pending.append((branch.expr, And(reached, branch.cond)))
                reached = And(reached, Not(branch.cond))
        else:
            pending.extend((argument, reached) for argument in current.args)
    return Or(*conditions)


def undefined_branches(value: Basic, *, vanishing: bool = False) -> Boolean:
    if isinstance(value, Expr):
        value = piecewise_fold(value)
    if isinstance(value, Piecewise):
        branches: list[Boolean] = []
        reached: Boolean = true
        for branch in value.args:
            met = undefined_branches(branch.expr, vanishing=vanishing)
            branches.append(And(reached, branch.cond, met))
            reached = And(reached, Not(branch.cond))
        return Or(*branches)
    if isinstance(value, AccumBounds):
        nonsingle = Not(Eq(value.min, value.max))
        return Or(nonsingle, Eq(value.min, Integer(0))) if vanishing else nonsingle
    if vanishing and isinstance(value, Expr) and value.has(*UNEVALUATED_SYMBOLIC_TYPES):
        return Or(Eq(value, Integer(0), evaluate=False), Not(finite_complex_condition(value)))
    if (
        vanishing
        and isinstance(value, Expr)
        and (numerically_zero(value) or value.is_finite is False)
    ):
        return true
    if not _has_undefined(value):
        return false
    if isinstance(value, Not):
        return Or(*(undefined_branches(argument) for argument in value.args))
    if isinstance(value, And | Or):
        return _undecided_connective(value)
    if not value.args:
        return true
    return Or(*(undefined_branches(argument) for argument in value.args))


def _undecided_connective(value: And | Or) -> Boolean:
    operands = [operand for operand in value.args if isinstance(operand, Boolean)]
    undefined = [undefined_branches(operand) for operand in operands]
    deciding = [Not(operand) if isinstance(value, And) else operand for operand in operands]
    decided = Or(
        *(And(decides, Not(lacks)) for decides, lacks in zip(deciding, undefined, strict=True))
    )
    return And(Or(*undefined), Not(decided))


def _possible_condition(condition: Boolean, point: Substitution) -> Boolean:
    undecided: list[Rel] = []
    for atom in condition.atoms(Rel):
        try:
            substitute_symbols(atom, point)
        except TypeError:
            undecided.append(atom)
    if not undecided or len(undecided) > _MAX_UNDECIDED_RELATIONS:
        return true
    options: list[Boolean] = []
    for choice in itertools.product((true, false), repeat=len(undecided)):
        try:
            resolved = substitute_symbols(
                condition.subs(dict(zip(undecided, choice, strict=True))), point
            )
        except TypeError:
            return true
        options.append(resolved if isinstance(resolved, Boolean) else true)
    return Or(*options)


def _numeric_relation(relation: Rel) -> Boolean | None:
    if relation.has(*UNEVALUATED_SYMBOLIC_TYPES):
        return None
    try:
        difference = relation_residual(relation)
        if difference is None:
            return None
        real, imaginary = evaluate_symbolic_precision(difference, _NUMERIC_DIGITS).as_real_imag()
    except (TypeError, ValueError, ArithmeticError):
        return None
    if not (real.is_number and imaginary.is_number):
        return None
    if reports_undefined(real) or reports_undefined(imaginary):
        return None
    vanishes = real.is_zero is True and imaginary.is_zero is True
    if relation.rel_op in ("==", "!="):
        return true if vanishes == (relation.rel_op == "==") else false
    if vanishes or imaginary.is_zero is not True:
        return None
    holds = {">": real > 0, ">=": real > 0, "<": real < 0, "<=": real < 0}[relation.rel_op]
    return true if holds else false


def _has_undefined(value: Basic) -> bool:
    return value.has(zoo, nan, AccumBounds)


def oscillation_condition(value: Basic) -> Boolean:
    return undefined_branches(value) if value.has(AccumBounds) else false
