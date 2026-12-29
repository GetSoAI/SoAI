"""SoAI - Function calls that solve, bind or substitute through domain restrictions [backend/core/math/symbolic_restricted_calls.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING

from sympy import (
    AccumBounds,
    Add,
    Basic,
    Expr,
    Function,
    Mul,
    Product,
    Sum,
    Symbol,
    false,
    nan,
    true,
    zoo,
)
from sympy.logic.boolalg import Boolean, Or

from core.math.symbolic_binding_domains import (
    bound_variable,
    keep_call_restrictions,
    prepare_rounded_limit,
)
from core.math.symbolic_calculus_domains import (
    record_calculus_restrictions,
    record_series_restrictions,
)
from core.math.symbolic_call_admission import prepare_native_call_arguments
from core.math.symbolic_domain import (
    active_restrictions,
    extend_restrictions,
    region_condition,
    undefined_condition,
)
from core.math.symbolic_exponential_integrals import resolve_exponential_integral_constants
from core.math.symbolic_functions import RESTRICTED_ARITHMETIC_FUNCTIONS
from core.math.symbolic_integer_budget import replace_symbolic_nodes
from core.math.symbolic_operation_domains import BOUNDED_BODY_FUNCTIONS
from core.math.symbolic_precision import ACCURACY_SENSITIVE_FUNCTIONS
from core.math.symbolic_simplification_domains import record_function_simplification
from core.math.symbolic_text import describe_condition
from core.math.symbolic_undefined import absorb_undefined, undefined_when
from core.math.symbolic_values import (
    UNEVALUATED_SYMBOLIC_TYPES,
    SymbolicOutcome,
    is_complex_pole_expression,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from core.math.symbolic_values import DomainRestriction, SymbolicValue

__all__ = ("call_with_restrictions",)


def call_with_restrictions(
    name: str,
    function: Callable[..., SymbolicValue],
    arguments: Sequence[SymbolicValue],
    restrictions: list[DomainRestriction],
    argument_domains: Sequence[Sequence[DomainRestriction]],
    introduced: Sequence[DomainRestriction],
) -> SymbolicValue:
    scoped = name in ("subs", "diff") or bound_variable(name, arguments) is not None
    operand: list[DomainRestriction] = list(argument_domains[0]) if scoped else []
    if name == "limit" and operand:
        arguments, operand = prepare_rounded_limit(arguments, operand)
    if not scoped:
        for domain in argument_domains:
            extend_restrictions(operand, domain)
        extend_restrictions(operand, introduced)
    kept, crossing = keep_call_restrictions(name, arguments, operand)
    if crossing != false:
        function = partial(function, crossing=crossing)
    if scoped:
        for domain in argument_domains[1:]:
            extend_restrictions(kept, domain)
        extend_restrictions(kept, introduced)
    try:
        if name in RESTRICTED_ARITHMETIC_FUNCTIONS:
            function = partial(function, restrictions=kept)
        result = _stable_result(_call(name, function, arguments, operand, kept))
        record_function_simplification(kept, name, arguments, result)
        if name == "diff" or (name == "integrate" and len(arguments) == 2):
            record_calculus_restrictions(kept, arguments, result, derivative=name == "diff")
        elif name == "series":
            record_series_restrictions(kept, arguments)
        return result
    finally:
        extend_restrictions(restrictions, kept)


def _stable_result(value: SymbolicValue) -> SymbolicValue:
    if isinstance(value, list):
        return [_stable_result(item) for item in value]
    if isinstance(value, SymbolicOutcome):
        return _stable_outcome(value)
    if isinstance(value, Expr):
        value = resolve_exponential_integral_constants(value)
    if not value.has(*ACCURACY_SENSITIVE_FUNCTIONS):
        return value
    return replace_symbolic_nodes(value, {}, numerical_evaluation=True)


def _stable_outcome(value: SymbolicOutcome) -> SymbolicOutcome:
    return replace(
        value,
        items=tuple(_stable_result(item) for item in value.items),
        cases=tuple((condition, _stable_outcome(case)) for condition, case in value.cases),
    )


def _call(
    name: str,
    function: Callable[..., SymbolicValue],
    arguments: Sequence[SymbolicValue],
    collected: Sequence[DomainRestriction],
    kept: Sequence[DomainRestriction],
) -> SymbolicValue:
    if name == "solve":
        return function(
            *prepare_native_call_arguments(name, arguments),
            excluded=tuple(
                restriction for restriction in collected if restriction.nonfinite_bindings is None
            ),
        )
    substitution = _substitution(arguments) if name == "subs" else None
    if substitution is None:
        constant = [
            restriction
            for restriction in kept
            if not restriction.zero.free_symbols and not restriction.substitution_symbols
        ]
        if undefined_condition(constant, {}) == true:
            return nan
        bound = bound_variable(name, arguments)
        operands = (
            arguments[1:] if bound is not None and name in BOUNDED_BODY_FUNCTIONS else arguments
        )
        return absorb_undefined(
            operands, function(*prepare_native_call_arguments(name, arguments)), bound=bound
        )
    target, point = substitution
    indexed_source = [restriction for restriction in collected if restriction.indexed_source]
    if indexed_source:
        collected = [restriction for restriction in collected if not restriction.indexed_source]
    source_undefined = undefined_condition(indexed_source, point)
    regions = [
        restriction for restriction in collected if region_condition(restriction.zero) is not None
    ]
    if source_undefined == true or undefined_condition(regions, point) == true:
        return nan
    found: SymbolicValue | None = None
    try:
        found = function(*arguments)
    except TypeError:
        if source_undefined == false and undefined_condition(collected, point) == false:
            raise
    if found == nan:
        return nan
    preserve_pole = is_complex_pole_expression(found)
    considered = collected
    if preserve_pole and not target.has(zoo):
        considered = active_restrictions(collected, [target])
        extend_restrictions(
            considered,
            [
                restriction
                for restriction in collected
                if restriction.nonfinite_bindings is not None
                or (found != zoo and not isinstance(restriction.term, Function))
            ],
        )
    if isinstance(found, AccumBounds) and (surviving := _affine_function(target)) is not None:
        considered = [
            restriction
            for restriction in considered
            if restriction.nonfinite_bindings or _affine_function(restriction.term) != surviving
        ]
    check = partial(
        undefined_condition,
        point=point,
        substitute_binding=partial(function, variable=arguments[1], replacement=arguments[2]),
        preserve_complex_pole=preserve_pole,
        preserved_value=found if isinstance(found, Basic) else None,
    )
    indexed_undefined: Boolean = source_undefined
    if isinstance(found, Expr) and any(value.is_finite is False for value in point.values()):
        indexed: list[DomainRestriction] = []
        ordinary: list[DomainRestriction] = []
        for restriction in considered:
            if restriction.nonfinite_bindings is not None and restriction.term.has(Sum, Product):
                indexed.append(restriction)
            else:
                ordinary.append(restriction)
        indexed_undefined = Or(source_undefined, check(indexed))
        considered = ordinary
    undefined = Or(check(considered), indexed_undefined)
    if undefined == true:
        return nan
    if found is None:
        raise ValueError(
            f"the result is undefined when {describe_condition(undefined)}; substitute values for the parameters in that condition first"
        )
    if (
        isinstance(found, Expr)
        and indexed_undefined != false
        and not indexed_undefined.has(*UNEVALUATED_SYMBOLIC_TYPES)
    ):
        found = undefined_when(
            found, indexed_undefined if undefined.has(*UNEVALUATED_SYMBOLIC_TYPES) else undefined
        )
    return absorb_undefined([target], found, point)


def _affine_function(value: Basic) -> Function | None:
    while isinstance(value, Add | Mul):
        varying = [operand for operand in value.args if operand.free_symbols]
        if len(varying) != 1 or any(
            not isinstance(operand, Expr)
            or operand.is_real is not True
            or (isinstance(value, Mul) and operand.is_zero is not False)
            for operand in value.args
            if not operand.free_symbols
        ):
            return None
        value = varying[0]
    return value if isinstance(value, Function) else None


def _substitution(
    arguments: Sequence[SymbolicValue],
) -> tuple[Basic, dict[Symbol, Expr]] | None:
    target, variable, replacement = arguments
    if isinstance(target, Basic) and isinstance(variable, Symbol) and isinstance(replacement, Expr):
        return target, {variable: replacement}
    return None
