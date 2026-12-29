"""SoAI - Symbolic worker result contract validation [backend/core/math/symbolic_response_validation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
from collections.abc import Collection, Mapping
from decimal import Context, Decimal, DecimalException
from typing import TYPE_CHECKING

from core.math.errors import MathExpressionError
from core.math.expression_limits import MAX_RESULT_DIGITS, MAX_RESULT_TEXT_CHARS
from core.math.result_projection import (
    COMPLEX_COMPONENT_RESULT_TYPES,
    MATH_OUTCOMES,
    OUTCOME_BOUNDED_OSCILLATION,
    OUTCOME_COMPLEX_INFINITY,
    OUTCOME_CONDITIONAL,
    OUTCOME_INFINITE,
    OUTCOME_NO_LIMIT,
    OUTCOME_UNDEFINED,
    OUTCOME_UNEVALUATED,
    OUTCOMES_WITHOUT_SOLUTION_ITEMS,
    REAL_INFINITY_TEXTS,
    RESULT_TYPE_BOOLEAN,
    RESULT_TYPE_COMPLEX,
    RESULT_TYPE_EXPRESSION,
    RESULT_TYPE_INFINITY,
    RESULT_TYPE_INTEGER,
    RESULT_TYPE_LIST,
    RESULT_TYPE_MATRIX,
    RESULT_TYPE_RATIONAL,
    RESULT_TYPE_REAL,
    RESULT_TYPE_SOLUTION,
    RESULT_TYPE_SOLUTIONS,
    RESULT_TYPE_UNDEFINED,
    RESULT_TYPES,
    SOLUTION_OUTCOMES,
    math_text_fields_within_budget,
    project_integer,
    project_rational,
)
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    from core.types.json import JSONDict, JSONValue

__all__ = ("is_valid_symbolic_projection",)

_VALUE_KEYS = frozenset(
    {
        "result",
        "result_text",
        "result_type",
        "exact",
        "working_digits",
        "outcome",
        "note",
        "items",
        "cases",
        "entries",
        "components",
        "values",
        "constraints",
    }
)
_COMPONENT_KEYS = frozenset({"real", "imaginary"})
_LABEL_KEYS = frozenset({"name", "condition"})
_RESULT_PARTS = (
    (RESULT_TYPE_LIST, "items"),
    (RESULT_TYPE_MATRIX, "entries"),
    (RESULT_TYPE_COMPLEX, "components"),
    (RESULT_TYPE_SOLUTION, "values"),
    (RESULT_TYPE_SOLUTIONS, "items"),
    (RESULT_TYPE_SOLUTIONS, "cases"),
)


def is_valid_symbolic_projection(projection: JSONDict) -> bool:
    return math_text_fields_within_budget(projection) and _is_valid_projection(
        projection, extra_keys=("assignments",)
    )


def _is_valid_projection(
    projection: Mapping[str, JSONValue], *, extra_keys: Collection[str]
) -> bool:
    if not set(projection) <= _VALUE_KEYS | set(extra_keys):
        return False
    if not isinstance(projection.get("result_text"), str):
        return False
    if projection.get("result_type") not in RESULT_TYPES:
        return False
    if not isinstance(projection.get("exact"), bool):
        return False
    if "result" in projection and not _is_finite_number(projection["result"]):
        return False
    if "working_digits" in projection and (
        projection["exact"] is not False or not _is_positive_integer(projection["working_digits"])
    ):
        return False
    if "outcome" in projection and projection["outcome"] not in MATH_OUTCOMES:
        return False
    if "note" in projection and not isinstance(projection["note"], str):
        return False
    if any(
        not isinstance(projection.get(key), str) for key in _LABEL_KEYS.intersection(extra_keys)
    ):
        return False
    return (
        _has_consistent_result_type(projection)
        and _has_consistent_exact_number_result(projection)
        and _has_valid_parts(projection)
        and _are_valid_projections(projection.get("assignments", []), extra_keys=("name",))
    )


def _has_consistent_result_type(projection: Mapping[str, JSONValue]) -> bool:
    result_type = projection.get("result_type")
    if not isinstance(result_type, str):
        return False
    parts = {part for _projection_type, part in _RESULT_PARTS if part in projection}
    expected_parts = {
        part for projection_type, part in _RESULT_PARTS if projection_type == result_type
    }
    if result_type == RESULT_TYPE_SOLUTIONS:
        if not parts <= expected_parts or len(parts) > 1:
            return False
    elif not parts <= expected_parts:
        return False
    if "result" in projection and result_type not in (
        RESULT_TYPE_INTEGER,
        RESULT_TYPE_RATIONAL,
        RESULT_TYPE_REAL,
        RESULT_TYPE_EXPRESSION,
    ):
        return False
    text = projection.get("result_text")
    outcome = projection.get("outcome")
    if result_type == RESULT_TYPE_BOOLEAN and text not in ("true", "false"):
        return False
    if result_type == RESULT_TYPE_REAL:
        return (
            outcome is None
            and projection.get("exact") is False
            and isinstance(text, str)
            and _real_projection_agrees(text, projection.get("result"))
        )
    if result_type == RESULT_TYPE_INFINITY:
        return (text in REAL_INFINITY_TEXTS and outcome in (None, OUTCOME_INFINITE)) or (
            text in ("zoo", "S.ComplexInfinity") and outcome in (None, OUTCOME_COMPLEX_INFINITY)
        )
    if result_type == RESULT_TYPE_UNDEFINED:
        return (
            outcome is None
            or (text in ("nan", "S.NaN") and outcome == OUTCOME_UNDEFINED)
            or outcome == OUTCOME_NO_LIMIT
        )
    if result_type == RESULT_TYPE_SOLUTIONS:
        return (
            (outcome is None or (isinstance(outcome, str) and outcome in SOLUTION_OUTCOMES))
            and (not projection.get("cases") or outcome in (None, OUTCOME_CONDITIONAL))
            and not (outcome in OUTCOMES_WITHOUT_SOLUTION_ITEMS and projection.get("items"))
        )
    if result_type == RESULT_TYPE_EXPRESSION:
        return outcome is None or (
            "result" not in projection
            and outcome in (OUTCOME_UNEVALUATED, OUTCOME_BOUNDED_OSCILLATION)
        )
    return outcome is None


def _real_projection_agrees(text: str, result: JSONValue) -> bool:
    try:
        context = Context(prec=len(text) + 2)
        displayed = Decimal(text, context=context)
        if not displayed.is_finite():
            return False
        if result is None:
            return True
        if not isinstance(result, int | float) or isinstance(result, bool):
            return False
        if not math.isfinite(float(result)):
            return False
        if result == float(displayed):
            return True
        if not -325 <= displayed.adjusted() <= 309:
            return False
        parts = displayed.as_tuple()
        if not isinstance(parts.exponent, int):
            return False
        half_place = Decimal((0, (5,), parts.exponent - 1))
        lower = float(context.subtract(displayed, half_place))
        upper = float(context.add(displayed, half_place))
        return lower <= result <= upper
    except (DecimalException, ValueError, OverflowError):
        return False


def _has_consistent_exact_number_result(projection: Mapping[str, JSONValue]) -> bool:
    result_type = projection.get("result_type")
    if result_type not in (RESULT_TYPE_INTEGER, RESULT_TYPE_RATIONAL):
        return True
    text = projection.get("result_text")
    if not isinstance(text, str):
        return False
    try:
        if result_type == RESULT_TYPE_INTEGER:
            expected = project_integer(_read_result_integer(text))
        else:
            parts = text.split("/")
            if len(parts) != 2:
                return False
            expected = project_rational(
                _read_result_integer(parts[0]), _read_result_integer(parts[1])
            )
    except (ValueError, ZeroDivisionError, MathExpressionError):
        return False
    return (
        expected["result_type"] == result_type
        and expected["result_text"] == text
        and ("result" not in projection or projection["result"] == expected.get("result"))
    )


def _read_result_integer(text: str) -> int:
    digits = text.removeprefix("-")
    if not (0 < len(digits) <= MAX_RESULT_DIGITS and digits.isascii() and digits.isdecimal()):
        raise ValueError("Expected a bounded decimal integer")
    return int(Decimal(text))


def _has_valid_parts(projection: Mapping[str, JSONValue]) -> bool:
    components = projection.get("components", {})
    values = projection.get("values", {})
    entries = projection.get("entries", [])
    return (
        _are_valid_projections(projection.get("items", []), extra_keys=(), parent=projection)
        and _are_valid_projections(
            projection.get("cases", []), extra_keys=("condition",), parent=projection
        )
        and isinstance(components, Mapping)
        and ("components" not in projection or set(components) == _COMPONENT_KEYS)
        and all(
            isinstance(part, Mapping)
            and part.get("result_type") in COMPLEX_COMPONENT_RESULT_TYPES
            and part.get("outcome") != OUTCOME_BOUNDED_OSCILLATION
            and (
                part.get("result_type") != RESULT_TYPE_INFINITY
                or part.get("result_text") in REAL_INFINITY_TEXTS
            )
            for part in components.values()
        )
        and _are_valid_projections(list(components.values()), extra_keys=(), parent=projection)
        and isinstance(values, Mapping)
        and _are_valid_projections(list(values.values()), extra_keys=(), parent=projection)
        and _has_valid_constraints(projection.get("constraints", []))
        and isinstance(entries, list)
        and all(_is_text_list(row) for row in entries)
        and len({len(row) for row in entries if isinstance(row, list)}) <= 1
    )


def _are_valid_projections(
    projections: JSONValue,
    *,
    extra_keys: Collection[str],
    parent: Mapping[str, JSONValue] | None = None,
) -> bool:
    return isinstance(projections, list) and all(
        isinstance(projection, Mapping)
        and _is_valid_projection(projection, extra_keys=extra_keys)
        and (parent is None or _has_consistent_part_precision(parent, projection))
        for projection in projections
    )


def _has_consistent_part_precision(
    parent: Mapping[str, JSONValue], part: Mapping[str, JSONValue]
) -> bool:
    if parent["exact"] is True and part["exact"] is False:
        return False
    parent_digits = parent.get("working_digits")
    part_digits = part.get("working_digits")
    return not (
        is_strict_int(parent_digits) and is_strict_int(part_digits) and parent_digits > part_digits
    )


def _is_text_list(value: JSONValue) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _has_valid_constraints(value: JSONValue) -> bool:
    if not isinstance(value, list):
        return False
    characters = 0
    for constraint in value:
        if not isinstance(constraint, str):
            return False
        characters += len(constraint)
    return characters <= MAX_RESULT_TEXT_CHARS


def _is_positive_integer(value: JSONValue) -> bool:
    return is_strict_int(value) and value > 0


def _is_finite_number(value: JSONValue) -> bool:
    if isinstance(value, bool):
        return False
    if is_strict_int(value):
        return True
    return isinstance(value, float) and math.isfinite(value)
