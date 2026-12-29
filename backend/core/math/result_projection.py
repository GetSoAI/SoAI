"""SoAI - JSON projection of math evaluation results [backend/core/math/result_projection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
import sys
from decimal import Decimal
from fractions import Fraction
from typing import TYPE_CHECKING

from core.math.errors import MathExpressionError, statement_errors
from core.math.expression_limits import (
    DISPLAY_SIGNIFICANT_DIGITS,
    MAX_ERROR_DETAIL_CHARS,
    MAX_RESULT_DIGITS,
    MAX_RESULT_TEXT_CHARS,
)
from core.security.public_text_redaction import bound_public_text
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    from collections.abc import Callable

    from core.math.program_evaluation import MathEvaluation, MathValue
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "project_program_results",
    "APPROXIMATION_NOTE",
    "COMPLEX_COMPONENT_RESULT_TYPES",
    "MATH_OUTCOMES",
    "OUTCOME_ALL_VALUES",
    "OUTCOME_BOUNDED_OSCILLATION",
    "OUTCOME_COMPLEX_INFINITY",
    "OUTCOME_CONDITIONAL",
    "OUTCOME_INFINITE",
    "OUTCOME_INFINITELY_MANY",
    "OUTCOME_NO_LIMIT",
    "OUTCOME_NO_SOLUTION",
    "OUTCOME_PARTIAL_SOLUTIONS",
    "OUTCOME_SOLUTIONS",
    "OUTCOME_UNDEFINED",
    "OUTCOME_UNDETERMINED",
    "OUTCOME_UNEVALUATED",
    "REAL_INFINITY_TEXTS",
    "RESULT_TYPES",
    "RESULT_TYPE_BOOLEAN",
    "RESULT_TYPE_COMPLEX",
    "RESULT_TYPE_EXPRESSION",
    "RESULT_TYPE_INTEGER",
    "RESULT_TYPE_LIST",
    "RESULT_TYPE_MATRIX",
    "RESULT_TYPE_INFINITY",
    "RESULT_TYPE_RATIONAL",
    "RESULT_TYPE_REAL",
    "RESULT_TYPE_SOLUTION",
    "RESULT_TYPE_SOLUTIONS",
    "RESULT_TYPE_UNDEFINED",
    "SOLUTION_OUTCOMES",
    "OUTCOMES_WITHOUT_SOLUTION_ITEMS",
    "describe_result_target",
    "ensure_displayable_integer",
    "ensure_displayable_text",
    "ensure_displayable_text_fields",
    "format_real_number",
    "math_text_fields_within_budget",
    "project_integer",
    "project_math_evaluation",
    "project_math_value",
    "project_rational",
)

RESULT_TYPE_INTEGER = "integer"
RESULT_TYPE_REAL = "real"
RESULT_TYPE_BOOLEAN = "boolean"
RESULT_TYPE_RATIONAL = "rational"
RESULT_TYPE_COMPLEX = "complex"
RESULT_TYPE_EXPRESSION = "expression"
RESULT_TYPE_LIST = "list"
RESULT_TYPE_MATRIX = "matrix"
RESULT_TYPE_SOLUTIONS = "solutions"
RESULT_TYPE_SOLUTION = "solution"
RESULT_TYPE_INFINITY = "infinity"
RESULT_TYPE_UNDEFINED = "undefined"
REAL_INFINITY_TEXTS = ("oo", "-oo")
COMPLEX_COMPONENT_RESULT_TYPES = (
    RESULT_TYPE_INTEGER,
    RESULT_TYPE_RATIONAL,
    RESULT_TYPE_REAL,
    RESULT_TYPE_EXPRESSION,
    RESULT_TYPE_INFINITY,
)
RESULT_TYPES = (
    RESULT_TYPE_INTEGER,
    RESULT_TYPE_REAL,
    RESULT_TYPE_BOOLEAN,
    RESULT_TYPE_RATIONAL,
    RESULT_TYPE_COMPLEX,
    RESULT_TYPE_EXPRESSION,
    RESULT_TYPE_LIST,
    RESULT_TYPE_MATRIX,
    RESULT_TYPE_SOLUTIONS,
    RESULT_TYPE_SOLUTION,
    RESULT_TYPE_INFINITY,
    RESULT_TYPE_UNDEFINED,
)
OUTCOME_SOLUTIONS = "solutions"
OUTCOME_NO_SOLUTION = "no_solution"
OUTCOME_ALL_VALUES = "all_values"
OUTCOME_INFINITELY_MANY = "infinitely_many"
OUTCOME_PARTIAL_SOLUTIONS = "partial_solutions"
OUTCOME_UNDETERMINED = "undetermined"
OUTCOME_CONDITIONAL = "conditional"
OUTCOME_INFINITE = "infinite"
OUTCOME_COMPLEX_INFINITY = "complex_infinity"
OUTCOME_UNDEFINED = "undefined"
OUTCOME_NO_LIMIT = "no_limit"
OUTCOME_BOUNDED_OSCILLATION = "bounded_oscillation"
OUTCOME_UNEVALUATED = "unevaluated"
OUTCOMES_WITHOUT_SOLUTION_ITEMS = (OUTCOME_NO_SOLUTION, OUTCOME_ALL_VALUES, OUTCOME_CONDITIONAL)
SOLUTION_OUTCOMES = (
    OUTCOME_SOLUTIONS,
    OUTCOME_NO_SOLUTION,
    OUTCOME_ALL_VALUES,
    OUTCOME_INFINITELY_MANY,
    OUTCOME_PARTIAL_SOLUTIONS,
    OUTCOME_UNDETERMINED,
    OUTCOME_CONDITIONAL,
)
MATH_OUTCOMES = (
    *SOLUTION_OUTCOMES,
    OUTCOME_INFINITE,
    OUTCOME_COMPLEX_INFINITY,
    OUTCOME_UNDEFINED,
    OUTCOME_NO_LIMIT,
    OUTCOME_BOUNDED_OSCILLATION,
    OUTCOME_UNEVALUATED,
)
APPROXIMATION_NOTE = (
    "The numeric result is approximate (binary64). Use result_text for the retained value."
)
_MAX_SAFE_JSON_INTEGER = 9007199254740992


def format_real_number(value: float) -> str:
    if value == 0 and math.copysign(1.0, value) < 0:
        return "-0.0"
    text = format(value, f".{DISPLAY_SIGNIFICANT_DIGITS}g")
    return text if float(text) == value else repr(value)


def describe_result_target(name: str | None) -> str:
    if name is None:
        return "Result"
    display_name = bound_public_text(name, max_length=MAX_ERROR_DETAIL_CHARS // 2)
    return f"Value of '{display_name}'"


def ensure_displayable_integer(value: int, *, name: str | None, embedded: bool = False) -> str:
    maximum_digits = MAX_RESULT_TEXT_CHARS if embedded else MAX_RESULT_DIGITS
    if value.bit_length() >= 3 * maximum_digits and abs(value) >= 10**maximum_digits:
        target = describe_result_target(name)
        raise MathExpressionError(
            f"{target} is too large to display: integers are shown exactly up to {maximum_digits} digits"
        )
    text = str(Decimal(value))
    if embedded:
        ensure_displayable_text(text, name)
    return text


def ensure_displayable_text(text: str, name: str | None) -> None:
    if len(text) > MAX_RESULT_TEXT_CHARS:
        raise MathExpressionError(
            f"{describe_result_target(name)} is too long to display ({len(text)} characters); simplify it or evaluate it numerically with N(...)"
        )


def math_text_fields_within_budget(value: JSONValue) -> bool:
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str) and len(item) > MAX_RESULT_TEXT_CHARS:
            return False
        if isinstance(item, dict):
            if any(len(key) > MAX_RESULT_TEXT_CHARS for key in item):
                return False
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    return True


def ensure_displayable_text_fields(projection: JSONDict, name: str | None) -> None:
    if not math_text_fields_within_budget(projection):
        raise MathExpressionError(
            f"{describe_result_target(name)} contains text that is too long to display; simplify the expression first"
        )


def project_integer(value: int, name: str | None = None) -> JSONDict:
    text = ensure_displayable_integer(value, name=name)
    projection: JSONDict = {"result_text": text, "result_type": RESULT_TYPE_INTEGER, "exact": True}
    if abs(value) <= _MAX_SAFE_JSON_INTEGER:
        projection["result"] = value
        return projection
    try:
        approximation = float(value)
    except OverflowError:
        return projection
    projection["result"] = approximation
    if approximation != value:
        projection["note"] = APPROXIMATION_NOTE
    return projection


def project_math_value(value: MathValue, name: str | None = None) -> JSONDict:
    if isinstance(value, bool):
        return {
            "result_text": "true" if value else "false",
            "result_type": RESULT_TYPE_BOOLEAN,
            "exact": True,
        }
    if is_strict_int(value):
        return project_integer(value, name)
    return {
        "result": value,
        "result_text": format_real_number(value),
        "result_type": RESULT_TYPE_REAL,
        "exact": False,
        "working_digits": sys.float_info.dig,
    }


def project_rational(numerator: int, denominator: int, name: str | None = None) -> JSONDict:
    rational = Fraction(numerator, denominator)
    if rational.denominator == 1:
        return project_integer(rational.numerator, name)
    numerator_text = ensure_displayable_integer(rational.numerator, name=name)
    denominator_text = ensure_displayable_integer(rational.denominator, name=name)
    projection: JSONDict = {
        "result_text": f"{numerator_text}/{denominator_text}",
        "result_type": RESULT_TYPE_RATIONAL,
    }
    try:
        approximation = float(rational)
    except OverflowError:
        return projection
    projection["result"] = 0.0 if approximation == 0 else approximation
    if approximation != rational:
        projection["note"] = (
            "Nonzero value rounded to zero by underflow. " if approximation == 0 else ""
        ) + APPROXIMATION_NOTE
    return projection


def project_math_evaluation[ValueT](
    evaluation: MathEvaluation[ValueT],
    *,
    project_value: Callable[[ValueT, str | None], JSONDict],
) -> JSONDict:
    return project_program_results(
        evaluation, lambda value, name, index: project_value(value, name)
    )


def project_program_results[ValueT](
    evaluation: MathEvaluation[ValueT], project: Callable[[ValueT, str | None, int], JSONDict]
) -> JSONDict:
    total = evaluation.statement_count
    with statement_errors(total, total):
        projection = project(evaluation.value, None, total)
        ensure_displayable_text_fields(projection, None)
    assignments: list[JSONValue] = []
    for assignment in evaluation.assignments:
        with statement_errors(assignment.statement_index, total):
            part = project(assignment.value, assignment.name, assignment.statement_index)
            ensure_displayable_text_fields(part, assignment.name)
            assignments.append({"name": assignment.name, **part})
    if assignments:
        projection["assignments"] = assignments
    return projection
