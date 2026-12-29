"""SoAI - Symbolic syntax validation and exact literals [backend/core/math/symbolic_syntax.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ast
import math
from functools import partial
from typing import TYPE_CHECKING

from sympy import Basic, I, Integer, Rational

from core.math.errors import MathExpressionError
from core.math.exact_integers import exact_decimal_ratio
from core.math.expression_parsing import read_real_literal
from core.math.expression_structure import MathStructureContext, validate_math_structure
from core.math.function_catalog import MATH_MODE_SYMBOLIC
from core.math.symbolic_values import LIST_VALUE_MESSAGE
from core.serialization.json_numbers import JSONDecimalNumber

if TYPE_CHECKING:
    from core.math.symbolic_values import SymbolicEvaluationContext

__all__ = ("exact_rational", "read_symbolic_literal", "validate_symbolic_structure")


def exact_rational(value: int | float) -> Rational:
    if isinstance(value, JSONDecimalNumber):
        return Rational(*exact_decimal_ratio(value.decimal_text))
    return Rational(repr(value)) if isinstance(value, float) else Integer(value)


def read_symbolic_literal(node: ast.Constant, *, source: str) -> Basic:
    value = node.value
    token = ast.get_source_segment(source, node)
    if isinstance(value, float | complex) and token is not None:
        exact = Rational(*exact_decimal_ratio(token.rstrip("jJ").replace("_", "")))
        return exact * I if isinstance(value, complex) else exact
    if isinstance(value, complex):
        if not (math.isfinite(value.real) and math.isfinite(value.imag)):
            raise MathExpressionError("Numbers must be finite")
        return exact_rational(value.real) + exact_rational(value.imag) * I
    return exact_rational(read_real_literal(node))


def validate_symbolic_structure(
    node: ast.AST, context: SymbolicEvaluationContext, *, depth: int, allow_list: bool = False
) -> None:
    structure = MathStructureContext(
        mode=MATH_MODE_SYMBOLIC,
        variables=context.variables,
        constants=context.constants,
        specs=context.specs,
        max_depth=context.max_depth,
        read_literal=partial(read_symbolic_literal, source=context.source),
        list_message=LIST_VALUE_MESSAGE,
    )
    validate_math_structure(node, structure, depth=depth, allow_list=allow_list)
