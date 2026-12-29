"""SoAI - Exact integer admission for symbolic values [backend/core/math/symbolic_integer_budget.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from sympy import (
    Add,
    Basic,
    ConditionSet,
    Contains,
    Derivative,
    Dummy,
    Expr,
    Float,
    Function,
    Integer,
    Lambda,
    Mul,
    Order,
    Piecewise,
    Pow,
    Rel,
    Subs,
    Symbol,
    binomial,
    default_sort_key,
    exp,
    factorial,
    false,
    ff,
    gamma,
    harmonic,
    im,
    nan,
    oo,
    preorder_traversal,
    re,
    rf,
    true,
    zoo,
)
from sympy.logic.boolalg import And, Boolean, Or

from core.math.symbolic_complex_expansion import (
    ComplexDecompositionLimit,
    complex_power_expansion_is_bounded,
)
from core.math.symbolic_function_endpoints import preserve_function_endpoints
from core.math.symbolic_native_admission import (
    ensure_symbolic_function_within_budget,
    ensure_symbolic_value_within_budget,
)
from core.math.symbolic_power_admission import (
    prepare_symbolic_transformation_node,
    symbolic_power,
)
from core.math.symbolic_precision import (
    ACCURACY_SENSITIVE_FUNCTIONS,
    stable_real_sum,
)
from core.math.symbolic_products import retained_symbolic_product
from core.math.symbolic_stable_functions import stable_numeric_function
from core.math.symbolic_stable_gamma import evaluate_stable_combinatorial
from core.math.symbolic_values import (
    OPAQUE_SERIES_NAME,
    UNEVALUATED_SYMBOLIC_TYPES,
    is_evaluated_symbolic_number,
    require_boolean_condition,
    require_expression,
    require_expressions,
)

if TYPE_CHECKING:
    from core.math.symbolic_values import Substitution

__all__ = (
    "SUBSTITUTION_BINDERS",
    "prepare_symbolic_transformation",
    "rebuild_symbolic_operation",
    "replace_symbolic_nodes",
    "substitute_with_integer_budget",
)

_NUMERIC_EVALUATION_BARRIERS = (*UNEVALUATED_SYMBOLIC_TYPES, Order)
SUBSTITUTION_BINDERS = (*_NUMERIC_EVALUATION_BARRIERS, Subs, Lambda, ConditionSet)


def substitute_with_integer_budget(
    value: Basic, point: Substitution, *, simultaneous: bool
) -> Basic:
    replacements: dict[Basic, Basic] = dict(point.items())
    if not replacements:
        return value
    if simultaneous:
        if all(isinstance(original, Symbol) for original in replacements) and not value.has(
            *SUBSTITUTION_BINDERS
        ):
            return (
                replace_symbolic_nodes(value, replacements)
                if value.free_symbols & replacements.keys()
                else value
            )
        markers = {original: Dummy("admitted_substitution") for original in replacements}
        substituted = value.subs(markers, simultaneous=True)
        return (
            value
            if substituted is value
            else replace_symbolic_nodes(
                substituted,
                {marker: replacements[original] for original, marker in markers.items()},
            )
        )
    ordered = sorted(
        replacements,
        key=lambda original: (
            replacements[original] not in (nan, oo, -oo, zoo),
            -_substitution_size(original),
            default_sort_key(original),
        ),
    )
    for original in ordered:
        replacement = replacements[original]
        if original == replacement and type(original) is type(replacement):
            continue
        if isinstance(original, Symbol) and not value.has(*SUBSTITUTION_BINDERS):
            if original in value.free_symbols:
                value = replace_symbolic_nodes(value, {original: replacement})
            continue
        marker = Dummy(
            "admitted_substitution",
            **(
                replacement.assumptions0
                if isinstance(replacement, Symbol)
                else (
                    {"real": True}
                    if isinstance(replacement, Expr)
                    and is_evaluated_symbolic_number(replacement)
                    and replacement.is_real is True
                    else {}
                )
            ),
        )
        coordinate_stage = not isinstance(replacement, Symbol | Boolean)
        staged = Add(marker, Integer(0), evaluate=False) if coordinate_stage else marker
        substituted = value.subs({original: staged})
        if substituted is not value:
            value = replace_symbolic_nodes(substituted, {marker: replacement})
    return value


def _substitution_size(value: Basic) -> float:
    if isinstance(value, Derivative):
        return _substitution_size(value.expr) + sum(int(count) for _, count in value.variable_count)
    return sum(0.5 if isinstance(node, Float) else 1 for node in preorder_traversal(value))


def prepare_symbolic_transformation(
    value: Basic, *, collect_exponent_factors: bool = False
) -> Basic:
    return replace_symbolic_nodes(
        value, {}, transformation=True, collect_exponent_factors=collect_exponent_factors
    )


def replace_symbolic_nodes(
    value: Basic,
    completed: dict[Basic, Basic],
    *,
    transformation: bool = False,
    collect_exponent_factors: bool = False,
    numerical_evaluation: bool = False,
) -> Basic:
    if value in completed:
        return completed[value]
    if numerical_evaluation and isinstance(value, _NUMERIC_EVALUATION_BARRIERS):
        return value
    if isinstance(value, Order) and not transformation:
        result = _substitute_remainder(value, completed)
        completed[value] = result
        return result
    if transformation and isinstance(value, UNEVALUATED_SYMBOLIC_TYPES):
        return value
    original = value
    if transformation:
        value = prepare_symbolic_transformation_node(
            value, collect_exponent_factors=collect_exponent_factors
        )
    if not value.args:
        return value
    if isinstance(value, And | Or):
        deciding = false if isinstance(value, And) else true
        operands: list[Basic] = []
        for argument in value.args:
            resolved = replace_symbolic_nodes(
                argument,
                completed,
                transformation=transformation,
                collect_exponent_factors=collect_exponent_factors,
                numerical_evaluation=numerical_evaluation,
            )
            if resolved == deciding:
                completed[original] = deciding
                return deciding
            operands.append(resolved)
        result = value.func(*operands)
    elif isinstance(value, Piecewise):
        branches: list[tuple[Expr, Boolean]] = []
        for branch in value.args:
            condition = replace_symbolic_nodes(
                branch.cond,
                completed,
                transformation=transformation,
                collect_exponent_factors=collect_exponent_factors,
                numerical_evaluation=numerical_evaluation,
            )
            if condition == false:
                continue
            branches.append(
                (
                    require_expression(
                        replace_symbolic_nodes(
                            branch.expr,
                            completed,
                            transformation=transformation,
                            collect_exponent_factors=collect_exponent_factors,
                            numerical_evaluation=numerical_evaluation,
                        ),
                        position=1,
                    ),
                    require_boolean_condition(condition),
                )
            )
            if condition == true:
                break
        result = Piecewise(*branches)
    else:
        arguments = tuple(
            replace_symbolic_nodes(
                argument,
                completed,
                transformation=transformation,
                collect_exponent_factors=collect_exponent_factors,
                numerical_evaluation=numerical_evaluation,
            )
            for argument in value.args
        )
        has_stable_arguments = (
            arguments == value.args
            and not isinstance(value, Rel)
            and not isinstance(value, ACCURACY_SENSITIVE_FUNCTIONS)
        )
        if has_stable_arguments and (
            transformation or numerical_evaluation or isinstance(value, re | im)
        ):
            result = value
        elif numerical_evaluation and isinstance(value, Add | Mul | Pow):
            result = value.func(*arguments, evaluate=False)
        else:
            result = rebuild_symbolic_operation(value, arguments)
    ensure_symbolic_value_within_budget(result)
    completed[original] = result
    return result


def _substitute_remainder(value: Order, completed: dict[Basic, Basic]) -> Basic:
    expression = require_expression(replace_symbolic_nodes(value.expr, completed), position=1)
    points = tuple(
        require_expression(replace_symbolic_nodes(point, completed), position=3)
        for point in value.point
    )
    replacements: dict[Basic, Basic] = {
        variable: completed[variable] for variable in value.variables if variable in completed
    }
    for coordinate, replacement in replacements.items():
        if isinstance(replacement, Expr) and not isinstance(replacement, Symbol):
            symbols = replacement.free_symbols
            if len(symbols) == 1 or coordinate in symbols:
                parameter = coordinate if coordinate in symbols else next(iter(symbols))
                center = points[value.variables.index(coordinate)]
                substitute_with_integer_budget(replacement, {parameter: center}, simultaneous=False)
    template = Order(Integer(1), *zip(value.variables, points, strict=True))
    mapped = Basic.subs(template, replacements)
    if not isinstance(mapped, Order):
        raise ValueError("The series coordinate mapping did not preserve its remainder")
    coordinates = tuple(zip(mapped.variables, mapped.point, strict=True))
    return Order(expression, *(coordinates or ((Symbol(OPAQUE_SERIES_NAME), Integer(0)),)))


def rebuild_symbolic_operation(value: Basic, arguments: tuple[Basic, ...]) -> Basic:
    if isinstance(value, Add | Mul):
        operation = stable_real_sum if isinstance(value, Add) else retained_symbolic_product
        result: Basic = operation(require_expressions(arguments))
    elif isinstance(value, rf) and isinstance(arguments[1], Integer):
        total, chosen = require_expressions(arguments)
        if total in (nan, oo, -oo):
            result = rf(total, chosen)
        elif chosen >= 0:
            result = evaluate_stable_combinatorial("FallingFactorial", total + chosen - 1, chosen)
        else:
            result = 1 / evaluate_stable_combinatorial("FallingFactorial", total - 1, -chosen)
    elif isinstance(value, harmonic) and arguments[0] == 0:
        result = Integer(0)
    elif (
        isinstance(value, harmonic)
        and (len(arguments) == 1 or isinstance(arguments[1], Integer))
        and arguments[0] == 1
    ):
        result = Integer(1)
    elif isinstance(value, harmonic) and len(arguments) == 2 and arguments[1] == 0:
        result = arguments[0]
    elif (
        isinstance(value, harmonic)
        and len(arguments) == 2
        and (arguments[0] == -1 and isinstance(arguments[1], Integer) and arguments[1] < 0)
    ):
        result = Integer(0)
    elif isinstance(value, binomial | ff):
        total, chosen = require_expressions(arguments)
        result = evaluate_stable_combinatorial(
            "binomial" if isinstance(value, binomial) else "FallingFactorial", total, chosen
        )
    elif isinstance(value, Pow):
        if len(arguments) != 2:
            raise ValueError("A power needs a base and an exponent")
        result = symbolic_power(*require_expressions(arguments))
    elif isinstance(value, Contains) and not complex_power_expansion_is_bounded(arguments[0]):
        result = value.func(*arguments, evaluate=False)
    else:
        if isinstance(value, re | im) and not complex_power_expansion_is_bounded(arguments[0]):
            raise ComplexDecompositionLimit()
        if isinstance(value, gamma | factorial | exp | harmonic):
            name = (
                "gamma"
                if isinstance(value, gamma)
                else (
                    "exp"
                    if isinstance(value, exp)
                    else "harmonic" if isinstance(value, harmonic) else "factorial"
                )
            )
            ensure_symbolic_function_within_budget(name, require_expressions(arguments))
        original = value.func(*arguments, evaluate=False) if isinstance(value, Function) else None
        stable = stable_numeric_function(original) if isinstance(original, Expr) else None
        result = value.func(*arguments) if stable is None else stable
        if isinstance(original, Expr) and isinstance(result, Expr):
            result = preserve_function_endpoints(original, result)
    ensure_symbolic_value_within_budget(result)
    return result
