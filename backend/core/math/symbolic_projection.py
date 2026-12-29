"""SoAI - JSON projection of symbolic math results [backend/core/math/symbolic_projection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from sympy import (
    AccumBounds,
    Basic,
    Dict,
    Expr,
    Float,
    ImmutableMatrix,
    Integer,
    Rational,
    oo,
)
from sympy.logic.boolalg import BooleanAtom

from core.math.errors import MathExpressionError
from core.math.expression_limits import MAX_RESULT_TEXT_CHARS
from core.math.result_projection import (
    OUTCOME_BOUNDED_OSCILLATION,
    OUTCOME_NO_LIMIT,
    OUTCOME_UNEVALUATED,
    RESULT_TYPE_COMPLEX,
    RESULT_TYPE_EXPRESSION,
    RESULT_TYPE_LIST,
    RESULT_TYPE_MATRIX,
    RESULT_TYPE_REAL,
    RESULT_TYPE_SOLUTION,
    RESULT_TYPE_SOLUTIONS,
    RESULT_TYPE_UNDEFINED,
    describe_result_target,
    ensure_displayable_text,
    ensure_displayable_text_fields,
    project_integer,
    project_math_value,
    project_rational,
)
from core.math.symbolic_complex_admission import admitted_complex_components
from core.math.symbolic_complex_expansion import complex_power_expansion_is_bounded
from core.math.symbolic_domain import active_restrictions
from core.math.symbolic_exclusions import describe_constraints
from core.math.symbolic_nonfinite_projection import project_symbolic_nonfinite
from core.math.symbolic_precision import evaluate_symbolic_precision
from core.math.symbolic_precision_evidence import (
    project_float_precision,
    project_precision_evidence,
)
from core.math.symbolic_text import (
    describe_symbolic_display,
    display_symbolic_description,
    format_symbolic_text,
)
from core.math.symbolic_values import UNEVALUATED_SYMBOLIC_TYPES, SymbolicOutcome
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    from collections.abc import Sequence

    from core.math.symbolic_values import (
        DomainRestriction,
        SymbolicPrecisionEvidence,
        SymbolicValue,
    )
    from core.types.json import JSONDict, JSONValue

__all__ = ("project_symbolic_value",)

_APPROXIMATION_DIGITS = 17


def project_symbolic_value(
    value: SymbolicValue,
    name: str | None = None,
    restrictions: Sequence[DomainRestriction] = (),
    *,
    precision: SymbolicPrecisionEvidence | None = None,
    display_names: frozenset[str] = frozenset(),
) -> JSONDict:
    projection = _project_value(value, name, restrictions, display_names)
    if precision is not None:
        project_precision_evidence(projection, precision)
    text = describe_symbolic_display(projection, value, display_names)
    ensure_displayable_text(text, name)
    ensure_displayable_text_fields(projection, name)
    if isinstance(value, SymbolicOutcome) and value.outcome != OUTCOME_NO_LIMIT:
        return projection
    approximate: set[Float] = set()
    descriptions = describe_constraints(
        (
            restrictions
            if isinstance(value, Dict)
            else active_restrictions(restrictions, _parts(value))
        ),
        approximate_numbers=approximate,
    )
    constraints = [display_symbolic_description(text, display_names) for text in descriptions]
    if sum(len(constraint) for constraint in constraints) > MAX_RESULT_TEXT_CHARS:
        raise MathExpressionError(
            f"The conditions that {describe_result_target(name).lower()} needs are too long to display; simplify the expression first"
        )
    if constraints:
        _with_parts(
            projection, "constraints", [project_float_precision(approximate)], [*constraints]
        )
    return projection


def _project_value(
    value: SymbolicValue,
    name: str | None,
    restrictions: Sequence[DomainRestriction],
    display_names: frozenset[str],
) -> JSONDict:
    if isinstance(value, SymbolicOutcome):
        return _project_outcome(value, name, display_names)
    if isinstance(value, list):
        return _with_parts(
            {
                "result_text": _symbolic_text(value, name, display_names),
                "result_type": RESULT_TYPE_LIST,
            },
            "items",
            [
                project_symbolic_value(item, name, restrictions, display_names=display_names)
                for item in value
            ],
        )
    if isinstance(value, ImmutableMatrix):
        projection: JSONDict = {
            "result_text": _symbolic_text(value, name, display_names),
            "result_type": RESULT_TYPE_MATRIX,
            "entries": [
                [_symbolic_text(entry, name, display_names) for entry in row]
                for row in value.tolist()
            ],
        }
        return {**projection, **project_float_precision(value.atoms(Float))}
    if isinstance(value, Dict):
        return _project_solution(value, name, restrictions, display_names)
    if isinstance(value, BooleanAtom):
        return project_math_value(bool(value), name)
    if isinstance(value, Integer):
        return project_integer(int(value), name)
    special = project_symbolic_nonfinite(value, display_names)
    if special is not None:
        return special
    return {
        **_project_expression(value, name, display_names),
        **project_float_precision(value.atoms(Float)),
    }


def _parts(value: SymbolicValue) -> list[Basic]:
    if isinstance(value, list):
        return [part for item in value for part in _parts(item)]
    return [value] if isinstance(value, Basic) else []


def _project_expression(value: Basic, name: str | None, display_names: frozenset[str]) -> JSONDict:
    if isinstance(value, Rational):
        return project_rational(int(value.p), int(value.q), name)
    if isinstance(value, Float):
        return _with_approximation(
            {
                "result_text": _symbolic_text(value, name, display_names),
                "result_type": RESULT_TYPE_REAL,
            },
            float(value),
        )
    projection: JSONDict = {
        "result_text": _symbolic_text(value, name, display_names),
        "result_type": RESULT_TYPE_EXPRESSION,
    }
    if isinstance(value, AccumBounds):
        if value.min == -oo or value.max == oo:
            projection["result_type"] = RESULT_TYPE_UNDEFINED
            projection["outcome"] = OUTCOME_NO_LIMIT
            projection["note"] = (
                "there is no single limit: the values oscillate without finite bounds"
            )
            return projection
        projection["outcome"] = OUTCOME_BOUNDED_OSCILLATION
        projection["note"] = "there is no single value: it keeps oscillating within these bounds"
        return projection
    if value.has(AccumBounds):
        projection["outcome"] = OUTCOME_UNEVALUATED
        projection["note"] = "An oscillating input has no single value on the affected branches"
        return projection
    if value.has(*UNEVALUATED_SYMBOLIC_TYPES):
        projection["outcome"] = OUTCOME_UNEVALUATED
        projection["note"] = (
            "no closed form is reported: the operation remains unevaluated; substitute parameter values or simplify it before applying N(...)"
        )
        return projection
    if isinstance(value, Expr) and value.is_number:
        real, imaginary = (
            (value, Integer(0))
            if complex_power_expansion_is_bounded(value) and value.is_real is True
            else admitted_complex_components(value)
        )
        if imaginary.is_zero is True:
            absolute = False
            try:
                approximation = evaluate_symbolic_precision(real, _APPROXIMATION_DIGITS)
            except MathExpressionError:
                absolute = True
                try:
                    approximation = evaluate_symbolic_precision(
                        real, _APPROXIMATION_DIGITS, absolute_error=True
                    )
                except MathExpressionError:
                    approximation = None
            if isinstance(approximation, Float | Rational):
                _with_approximation(projection, float(approximation))
            if absolute:
                projection["note"] = (
                    f"The decimal approximation has an absolute error below 1e-{_APPROXIMATION_DIGITS}; relative accuracy could not be established"
                    if "result" in projection
                    else "No reliable decimal approximation was found; simplify the exact expression to reduce cancellation"
                )
            return projection
        if imaginary.is_zero is False:
            projection["result_type"] = RESULT_TYPE_COMPLEX
            projection["components"] = {
                "real": project_symbolic_value(real, name, display_names=display_names),
                "imaginary": project_symbolic_value(imaginary, name, display_names=display_names),
            }
    return projection


def _project_outcome(
    outcome: SymbolicOutcome, name: str | None, display_names: frozenset[str]
) -> JSONDict:
    projection: JSONDict = {
        "result_text": display_symbolic_description(outcome.text, display_names),
        "result_type": (
            RESULT_TYPE_UNDEFINED if outcome.outcome == OUTCOME_NO_LIMIT else RESULT_TYPE_SOLUTIONS
        ),
        "outcome": outcome.outcome,
        "note": display_symbolic_description(outcome.note, display_names),
        **project_float_precision(outcome.approximate_numbers),
    }
    if outcome.cases:
        return _with_parts(
            projection,
            "cases",
            [
                {
                    "condition": display_symbolic_description(condition, display_names),
                    **project_symbolic_value(case, name, display_names=display_names),
                }
                for condition, case in outcome.cases
            ],
        )
    if outcome.items:
        return _with_parts(
            projection,
            "items",
            [
                project_symbolic_value(
                    item, name, outcome.restrictions_of(item), display_names=display_names
                )
                for item in outcome.items
            ],
        )
    return projection


def _project_solution(
    solution: Dict,
    name: str | None,
    restrictions: Sequence[DomainRestriction],
    display_names: frozenset[str],
) -> JSONDict:
    values: dict[str, JSONDict] = {
        format_symbolic_text(variable): project_symbolic_value(
            value, name, restrictions, display_names=display_names
        )
        for variable, value in sorted(
            solution.items(), key=lambda pair: format_symbolic_text(pair[0])
        )
    }
    return _with_parts(
        {
            "result_text": _symbolic_text(solution, name, display_names),
            "result_type": RESULT_TYPE_SOLUTION,
        },
        "values",
        list(values.values()),
        values,
    )


def _with_parts(
    projection: JSONDict, key: str, parts: list[JSONDict], stored: JSONValue | None = None
) -> JSONDict:
    projection[key] = parts if stored is None else stored
    projection["exact"] = projection.get("exact", True) is True and all(
        part.get("exact") is True for part in parts
    )
    precisions = [
        digits
        for part in (projection, *parts)
        if is_strict_int(digits := part.get("working_digits"))
    ]
    if precisions:
        projection["working_digits"] = min(precisions)
    return projection


def _with_approximation(projection: JSONDict, approximation: float) -> JSONDict:
    if math.isfinite(approximation):
        projection["result"] = 0.0 if approximation == 0 else approximation
    return projection


def _symbolic_text(value: SymbolicValue, name: str | None, display_names: frozenset[str]) -> str:
    if isinstance(value, SymbolicOutcome):
        return display_symbolic_description(value.text, display_names)
    if isinstance(value, list):
        text = f"[{', '.join(_symbolic_text(item, name, display_names) for item in value)}]"
    else:
        try:
            text = format_symbolic_text(value, names=display_names)
        except ValueError as exception:
            raise MathExpressionError(
                f"{describe_result_target(name)} is too large to display"
            ) from exception
    ensure_displayable_text(text, name)
    return text
