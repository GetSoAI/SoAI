"""SoAI - Shared math syntax and call validation [backend/core/math/expression_structure.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.math.errors import (
    MathExpressionError,
    build_multiple_results_error,
    build_unsupported_element_error,
    ensure_supported_comparisons,
)
from core.math.expression_parsing import read_binary_chain
from core.math.expression_text import normalize_math_identifier
from core.math.function_catalog import (
    MATH_MODE_SYMBOLIC,
    require_math_function_spec,
    resolve_math_name,
    validate_math_call_arity,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from core.math.function_catalog import MathFunctionSpec

__all__ = (
    "NUMERIC_LIST_ARGUMENT_MESSAGE",
    "MathStructureContext",
    "read_math_call",
    "validate_math_structure",
)

NUMERIC_LIST_ARGUMENT_MESSAGE = "Lists are only allowed as the single argument of functions that take several values, such as sum([1, 2, 3]) or mean([...])"


@dataclass(frozen=True, slots=True)
class MathStructureContext[ValueT]:
    mode: str
    variables: Mapping[str, ValueT]
    constants: Mapping[str, ValueT]
    specs: Mapping[str, MathFunctionSpec]
    max_depth: int
    read_literal: Callable[[ast.Constant], ValueT]
    list_message: str
    check_execution: Callable[[], None] | None = None


def read_math_call(
    node: ast.Call, *, mode: str, specs: Mapping[str, MathFunctionSpec]
) -> tuple[MathFunctionSpec, Sequence[ast.expr]]:
    if not isinstance(node.func, ast.Name):
        raise MathExpressionError(
            "Only direct function calls are allowed (e.g. sin(x)); write multiplication explicitly, e.g. 2*(x + 1)"
        )
    spec = require_math_function_spec(node.func.id, mode=mode, specs=specs)
    if node.keywords:
        raise MathExpressionError("Keyword arguments are not supported")
    arguments = node.args
    if spec.accepts_value_list and len(arguments) == 1 and isinstance(arguments[0], ast.List):
        arguments = arguments[0].elts
    validate_math_call_arity(spec, len(arguments))
    return spec, arguments


def validate_math_structure[ValueT](
    node: ast.AST,
    context: MathStructureContext[ValueT],
    *,
    depth: int,
    allow_list: bool = False,
) -> None:
    if context.check_execution is not None:
        context.check_execution()
    if depth > context.max_depth:
        raise MathExpressionError("Expression is too deeply nested")
    if isinstance(node, ast.Expression):
        validate_math_structure(node.body, context, depth=depth + 1)
    elif isinstance(node, ast.Constant):
        context.read_literal(node)
    elif isinstance(node, ast.Name):
        normalize_math_identifier(node.id)
        resolve_math_name(
            node.id, variables=context.variables, constants=context.constants, specs=context.specs
        )
    elif isinstance(node, ast.Call):
        _spec, arguments = read_math_call(node, mode=context.mode, specs=context.specs)
        for argument in arguments:
            validate_math_structure(
                argument, context, depth=depth + 1, allow_list=context.mode == MATH_MODE_SYMBOLIC
            )
    elif isinstance(node, ast.BinOp):
        leftmost, links = read_binary_chain(node)
        for link in reversed(links):
            if not isinstance(
                link.op, ast.Add | ast.Sub | ast.Mult | ast.Div | ast.FloorDiv | ast.Mod | ast.Pow
            ):
                raise build_unsupported_element_error(link.op)
        validate_math_structure(leftmost, context, depth=depth + 1)
        for link in links:
            validate_math_structure(link.right, context, depth=depth + 1)
    elif isinstance(node, ast.UnaryOp):
        if not isinstance(node.op, ast.UAdd | ast.USub | ast.Not):
            raise build_unsupported_element_error(node.op)
        validate_math_structure(node.operand, context, depth=depth + 1)
    elif isinstance(node, ast.Compare):
        ensure_supported_comparisons(node)
        for operand in [node.left, *node.comparators]:
            validate_math_structure(operand, context, depth=depth + 1)
    elif isinstance(node, ast.BoolOp):
        for operand in node.values:
            validate_math_structure(operand, context, depth=depth + 1)
    elif isinstance(node, ast.IfExp):
        for branch in (node.test, node.body, node.orelse):
            validate_math_structure(branch, context, depth=depth + 1)
    elif isinstance(node, ast.Subscript) and context.mode == MATH_MODE_SYMBOLIC:
        indices = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        if any(isinstance(index, ast.Slice) for index in indices):
            raise MathExpressionError(
                "Slices are not supported; index one element at a time, such as s[0]"
            )
        validate_math_structure(node.value, context, depth=depth + 1)
        for index in indices:
            validate_math_structure(index, context, depth=depth + 1)
    elif isinstance(node, ast.List):
        if not allow_list:
            raise build_multiple_results_error(context.list_message)
        for element in node.elts:
            validate_math_structure(element, context, depth=depth + 1, allow_list=True)
    else:
        raise build_unsupported_element_error(node)
