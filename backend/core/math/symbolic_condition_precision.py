"""SoAI - Precision dependencies of symbolic zero boundaries [backend/core/math/symbolic_condition_precision.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ast
from dataclasses import replace
from typing import TYPE_CHECKING

from sympy import Expr

from core.math.symbolic_complex_expansion import complex_power_expansion_is_bounded
from core.math.symbolic_values import UNEVALUATED_SYMBOLIC_TYPES, SymbolicPrecisionEvidence

if TYPE_CHECKING:
    from core.math.symbolic_values import SymbolicEvaluationContext, SymbolicValue

__all__ = ("conditioned_symbolic_precision",)

_ZERO_PRESERVING_FUNCTIONS = frozenset({"abs", "sqrt", "cbrt"})
_ZERO_DOMAIN_FUNCTIONS = frozenset({"ln", "log", "log10", "log2"})
_POLE_DOMAIN_FUNCTIONS = frozenset({"gamma", "factorial", "comb", "perm", "atan", "atanh"})
_TRANSFORMING_FUNCTIONS = frozenset(
    {"simplify", "expand", "factor", "cancel", "together", "trigsimp", "apart"}
)


def conditioned_symbolic_precision(
    node: ast.AST,
    value: SymbolicValue,
    evidence: SymbolicPrecisionEvidence,
    context: SymbolicEvaluationContext,
) -> SymbolicPrecisionEvidence:
    conditions = [] if evidence.condition_bits is None else [evidence.condition_bits]
    if isinstance(node, ast.BinOp):
        left = context.converted[node.left]
        right = context.converted[node.right]
        boundary = None
        if isinstance(node.op, ast.Div | ast.FloorDiv | ast.Mod):
            boundary = right.precision.zero_condition_bits
        elif (
            isinstance(node.op, ast.Pow)
            and isinstance(right.value, Expr)
            and (
                right.value.has(*UNEVALUATED_SYMBOLIC_TYPES)
                or not complex_power_expansion_is_bounded(right.value)
                or right.value.is_nonnegative is not True
            )
        ):
            boundary = left.precision.zero_condition_bits
        if boundary is not None:
            conditions.append(boundary)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        arguments = [context.converted[item] for item in node.args if item in context.converted]
        if node.func.id in _ZERO_DOMAIN_FUNCTIONS and arguments:
            boundary = arguments[0].precision.zero_condition_bits
            if boundary is not None:
                conditions.append(boundary)
            if len(arguments) > 1 and isinstance(arguments[1].value, Expr):
                if arguments[1].value.free_symbols:
                    conditions.extend(arguments[1].precision.precisions())
        elif node.func.id in _POLE_DOMAIN_FUNCTIONS:
            for argument in arguments:
                if isinstance(argument.value, Expr) and argument.value.free_symbols:
                    conditions.extend(argument.precision.precisions())
    return replace(
        evidence,
        condition_bits=min(conditions, default=None),
        zero_condition_bits=_zero_boundary(node, value, evidence, context),
    )


def _zero_boundary(
    node: ast.AST,
    value: SymbolicValue,
    evidence: SymbolicPrecisionEvidence,
    context: SymbolicEvaluationContext,
) -> int | None:
    if not isinstance(value, Expr):
        return None
    is_zero = (
        None
        if value.has(*UNEVALUATED_SYMBOLIC_TYPES) or not complex_power_expansion_is_bounded(value)
        else value.is_zero
    )
    if is_zero is False:
        return None
    if isinstance(node, ast.Name):
        return evidence.zero_condition_bits
    if isinstance(node, ast.UnaryOp):
        return context.converted[node.operand].precision.zero_condition_bits
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult | ast.Div | ast.Pow):
        if is_zero is not True:
            operands = [context.converted[node.left].precision]
            if isinstance(node.op, ast.Mult):
                operands.append(context.converted[node.right].precision)
            return min(
                (
                    operand.zero_condition_bits
                    for operand in operands
                    if operand.zero_condition_bits is not None
                ),
                default=None,
            )
    if isinstance(node, ast.Subscript):
        return evidence.zero_condition_bits
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.args:
        if node.func.id in _ZERO_PRESERVING_FUNCTIONS | _TRANSFORMING_FUNCTIONS:
            return context.converted[node.args[0]].precision.zero_condition_bits
    return min(evidence.inherited_precisions(), default=None)
