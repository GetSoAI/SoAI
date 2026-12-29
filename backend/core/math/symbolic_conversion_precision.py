"""SoAI - Precision evidence for evaluated symbolic syntax [backend/core/math/symbolic_conversion_precision.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

from sympy import Dict, Eq, ImmutableMatrix, Integer, Not, Symbol, false, sstr, true

from core.math.expression_limits import DISPLAY_SIGNIFICANT_DIGITS
from core.math.expression_structure import read_math_call
from core.math.function_catalog import MATH_MODE_SYMBOLIC
from core.math.symbolic_arithmetic_precision import (
    binary_symbolic_precision,
    product_symbolic_precision,
)
from core.math.symbolic_binding_precision import binding_symbolic_precision
from core.math.symbolic_complex_admission import numeric_components_for_precision
from core.math.symbolic_condition_precision import conditioned_symbolic_precision
from core.math.symbolic_matrix_layout import matrix_symbolic_precision
from core.math.symbolic_matrix_spectra import triangular_spectrum_precision
from core.math.symbolic_numeric_precision import numeric_symbolic_precision
from core.math.symbolic_operation_domains import BOUNDED_BODY_FUNCTIONS, bound_body_reachability
from core.math.symbolic_precision_evidence import (
    alternative_symbolic_precision,
    carry_symbolic_conditions,
    carry_symbolic_precision,
    independent_symbolic_precision,
    infer_symbolic_precision,
    symbolic_component_precision,
    symbolic_entry_value,
    transformed_symbolic_precision,
)
from core.math.symbolic_precision_reconciliation import reconcile_symbolic_precision
from core.math.symbolic_syntax import read_symbolic_literal
from core.math.symbolic_values import (
    SymbolicConvertedValue,
    SymbolicOutcome,
    SymbolicPrecisionEvidence,
    is_evaluated_symbolic_number,
    require_boolean_condition,
    require_expression,
)

if TYPE_CHECKING:
    from core.math.symbolic_values import SymbolicEvaluationContext, SymbolicValue

__all__ = ("record_symbolic_precision",)

_DISCRETE_FUNCTIONS = frozenset(
    {"floor", "ceil", "sign", "rank", "gcd", "lcm", "factorial", "comb", "perm"}
)
_SELECTING_FUNCTIONS = frozenset({"min", "max", "clamp"})
_ENTRYWISE_FUNCTIONS = frozenset(
    {"N", "simplify", "expand", "factor", "cancel", "together", "trigsimp", "apart"}
)


def record_symbolic_precision(
    node: ast.AST, value: SymbolicValue, context: SymbolicEvaluationContext
) -> SymbolicValue:
    recorded = context.named_precisions.get(node.id) if isinstance(node, ast.Name) else None
    if isinstance(node, ast.Name):
        evidence = recorded if recorded is not None else infer_symbolic_precision(value)
    elif isinstance(node, ast.List):
        evidence = SymbolicPrecisionEvidence(
            parts=tuple(context.converted[item].precision for item in node.elts)
        )
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.UAdd | ast.USub):
        evidence = context.converted[node.operand].precision
    elif isinstance(node, ast.BinOp):
        evidence = (
            independent_symbolic_precision(
                value,
                [context.converted[node.left].precision, context.converted[node.right].precision],
            )
            if isinstance(node.op, ast.Div | ast.Sub)
            and _same_expression(node.left, node.right, context.source)
            else binary_symbolic_precision(
                node.op, context.converted[node.left], context.converted[node.right], value
            )
        )
    elif isinstance(node, ast.Subscript):
        evidence = _indexed(node, context)
    elif isinstance(node, ast.Call):
        evidence = _call(node, value, context)
    elif isinstance(node, ast.IfExp):
        condition = context.converted[node.test].value
        if condition in (true, false):
            evidence = alternative_symbolic_precision(
                [
                    (
                        true,
                        context.converted[
                            node.body if condition == true else node.orelse
                        ].precision,
                    )
                ],
                condition_bits=min(
                    context.converted[node.test].precision.precisions(), default=None
                ),
            )
        else:
            evidence = alternative_symbolic_precision(
                [
                    (
                        require_boolean_condition(condition),
                        (
                            context.converted[node.body].precision
                            if node.body in context.converted
                            else SymbolicPrecisionEvidence()
                        ),
                    ),
                    (
                        Not(require_boolean_condition(condition)),
                        (
                            context.converted[node.orelse].precision
                            if node.orelse in context.converted
                            else SymbolicPrecisionEvidence()
                        ),
                    ),
                ],
                condition_bits=min(
                    context.converted[node.test].precision.precisions(), default=None
                ),
            )
    else:
        evidence = carry_symbolic_precision(
            value,
            (
                context.converted[child].precision
                for child in ast.iter_child_nodes(node)
                if child in context.converted
            ),
        )
    reconciled = (
        evidence
        if recorded is not None
        and isinstance(node, ast.Name)
        and context.variables.get(node.id) is value
        else reconcile_symbolic_precision(value, evidence)
    )
    context.converted[node] = SymbolicConvertedValue(
        value, conditioned_symbolic_precision(node, value, reconciled, context)
    )
    return value


def _same_expression(left: ast.AST, right: ast.AST, source: str) -> bool:
    pending = [(left, right)]
    while pending:
        first, second = pending.pop()
        if type(first) is not type(second):
            return False
        if isinstance(first, ast.Name) and isinstance(second, ast.Name) and first.id != second.id:
            return False
        if (
            isinstance(first, ast.Constant)
            and isinstance(second, ast.Constant)
            and read_symbolic_literal(first, source=source)
            != read_symbolic_literal(second, source=source)
        ):
            return False
        first_children, second_children = list(ast.iter_child_nodes(first)), list(
            ast.iter_child_nodes(second)
        )
        if len(first_children) != len(second_children):
            return False
        pending.extend(zip(first_children, second_children, strict=True))
    return True


def _indexed(node: ast.Subscript, context: SymbolicEvaluationContext) -> SymbolicPrecisionEvidence:
    container = context.converted[node.value]
    nodes = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
    indices = [context.converted[index].value for index in nodes]
    value = container.value
    selected = SymbolicPrecisionEvidence()
    if isinstance(value, ImmutableMatrix) and len(indices) == 2:
        row, column = indices
        if isinstance(row, Integer) and isinstance(column, Integer):
            selected = container.precision.parts[
                (int(row) % value.rows) * value.cols + int(column) % value.cols
            ]
    elif isinstance(value, Dict) and isinstance(indices[0], Symbol):
        keys = sorted((key for key, _item in value.items()), key=sstr)
        selected = container.precision.parts[keys.index(indices[0])]
    elif isinstance(value, list | SymbolicOutcome) and isinstance(indices[0], Integer):
        selected = container.precision.parts[int(indices[0])]
    condition = min(
        (bits for index in nodes for bits in context.converted[index].precision.precisions()),
        default=None,
    )
    return carry_symbolic_conditions(
        selected, [container.precision, SymbolicPrecisionEvidence(condition_bits=condition)]
    )


def _call(
    node: ast.Call, value: SymbolicValue, context: SymbolicEvaluationContext
) -> SymbolicPrecisionEvidence:
    spec, argument_nodes = read_math_call(node, mode=MATH_MODE_SYMBOLIC, specs=context.specs)
    arguments = [
        context.converted[argument] for argument in argument_nodes if argument in context.converted
    ]
    if spec.accepts_value_list and len(arguments) == 1 and isinstance(arguments[0].value, list):
        arguments = [
            SymbolicConvertedValue(item, precision)
            for item, precision in zip(
                arguments[0].value, arguments[0].precision.parts, strict=True
            )
        ]
    name = spec.name
    if (
        binding := binding_symbolic_precision(
            name, value, arguments, restrictions=context.restrictions
        )
    ) is not None:
        return binding
    if name in _DISCRETE_FUNCTIONS and isinstance(value, Integer):
        return independent_symbolic_precision(value, [argument.precision for argument in arguments])
    if name in _SELECTING_FUNCTIONS:
        if name == "clamp" and arguments[1].value == arguments[2].value:
            arguments = arguments[1:]
        selected = [argument.precision for argument in arguments if argument.value == value]
        selection = alternative_symbolic_precision(
            [(true, precision) for precision in selected]
            if selected
            else [
                (
                    Eq(
                        require_expression(value, position=1),
                        require_expression(argument.value, position=1),
                        evaluate=False,
                    ),
                    argument.precision,
                )
                for argument in arguments
            ]
        )
        return carry_symbolic_conditions(selection, [argument.precision for argument in arguments])
    if name == "N":
        requested = (
            arguments[1].value if len(arguments) > 1 else Integer(DISPLAY_SIGNIFICANT_DIGITS)
        )
        if isinstance(requested, Integer):
            return carry_symbolic_conditions(
                numeric_symbolic_precision(value, arguments[0], int(requested)),
                [argument.precision for argument in arguments[1:]],
            )
    if (
        name in BOUNDED_BODY_FUNCTIONS
        and len(arguments) == 4
        and bound_body_reachability(name, [argument.value for argument in arguments]) == false
    ):
        arguments = arguments[1:]
    if name == "Matrix" and isinstance(value, ImmutableMatrix):
        return matrix_symbolic_precision(arguments[0])
    if (
        name == "eigenvals"
        and (spectrum := triangular_spectrum_precision(arguments[0])) is not None
    ):
        return spectrum
    if name == "transpose" and isinstance(original := arguments[0].value, ImmutableMatrix):
        return carry_symbolic_conditions(
            SymbolicPrecisionEvidence(
                parts=tuple(
                    arguments[0].precision.parts[row * original.cols + column]
                    for column in range(original.cols)
                    for row in range(original.rows)
                )
            ),
            [arguments[0].precision],
        )
    if name in _ENTRYWISE_FUNCTIONS and value == arguments[0].value:
        return arguments[0].precision
    if (
        name in _ENTRYWISE_FUNCTIONS
        and isinstance(value, ImmutableMatrix)
        and isinstance(arguments[0].value, ImmutableMatrix)
    ):
        return carry_symbolic_conditions(
            SymbolicPrecisionEvidence(
                parts=tuple(
                    _entrywise_precision(entry, symbolic_entry_value(arguments[0], index))
                    for index, entry in enumerate(value)
                )
            ),
            [arguments[0].precision],
        )
    if name in ("sum", "mean") and isinstance(value, ImmutableMatrix):
        return carry_symbolic_conditions(
            SymbolicPrecisionEvidence(
                parts=tuple(
                    carry_symbolic_precision(
                        entry,
                        [symbolic_entry_value(argument, index).precision for argument in arguments],
                    )
                    for index, entry in enumerate(value)
                )
            ),
            [argument.precision for argument in arguments],
        )
    if name == "prod":
        return product_symbolic_precision(value, arguments)
    if (
        name in ("sum", "mean")
        and is_evaluated_symbolic_number(value)
        and (components := numeric_components_for_precision(value)) is not None
        and (
            infer_symbolic_precision(value).parts
            or any(argument.precision.parts for argument in arguments)
        )
    ):
        return carry_symbolic_conditions(
            SymbolicPrecisionEvidence(
                parts=tuple(
                    carry_symbolic_precision(
                        component,
                        [symbolic_component_precision(argument, index) for argument in arguments],
                    )
                    for index, component in enumerate(components)
                )
            ),
            [argument.precision for argument in arguments],
        )
    return carry_symbolic_precision(
        value,
        [transformed_symbolic_precision(argument.precision) for argument in arguments],
    )


def _entrywise_precision(
    value: SymbolicValue, original: SymbolicConvertedValue
) -> SymbolicPrecisionEvidence:
    return (
        original.precision
        if value == original.value
        else carry_symbolic_precision(value, [transformed_symbolic_precision(original.precision)])
    )
