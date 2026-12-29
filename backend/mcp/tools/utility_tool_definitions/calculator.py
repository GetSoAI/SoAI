"""SoAI - MCP utility tool definition: calculator [backend/mcp/tools/utility_tool_definitions/calculator.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.math.expression_limits import MAX_RESULT_DIGITS, MAX_VARIABLES
from core.math.function_catalog import (
    MATH_MODES,
    build_math_function_specs,
    describe_math_functions,
)
from core.math.result_projection import (
    COMPLEX_COMPONENT_RESULT_TYPES,
    MATH_OUTCOMES,
    OUTCOME_BOUNDED_OSCILLATION,
    OUTCOME_CONDITIONAL,
    OUTCOMES_WITHOUT_SOLUTION_ITEMS,
    REAL_INFINITY_TEXTS,
    RESULT_TYPE_INFINITY,
    RESULT_TYPES,
)
from core.mcp.schema import build_tool_annotation_flags, build_tool_icon_entry
from core.timing.constants import CONTROL_TIMEOUT_SEC
from mcp.tools.icons import ICON_CALC

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("build_calculator_tool_definitions",)

_VALUE_REFERENCE = "#/$defs/value"


def build_calculator_tool_definitions() -> dict[str, JSONDict]:
    specs = build_math_function_specs().values()
    numeric_functions = describe_math_functions(spec for spec in specs if spec.numeric)
    numeric_only_functions = ", ".join(
        spec.name for spec in specs if spec.numeric and not spec.symbolic
    )
    symbolic_functions = describe_math_functions(spec for spec in specs if not spec.numeric)
    mode_choices = "|".join(
        "".join(f"[{letter}{letter.upper()}]" for letter in mode) for mode in MATH_MODES
    )
    value_properties = _value_properties()
    value_rules: JSONDict = {
        "type": "object",
        "required": ["result_text", "result_type", "exact"],
        "allOf": [
            {"not": {"required": ["outcome", "result"]}},
            {
                "if": {
                    "required": ["outcome"],
                    "properties": {"outcome": {"enum": list(OUTCOMES_WITHOUT_SOLUTION_ITEMS)}},
                },
                "then": {"properties": {"items": {"maxItems": 0}}},
            },
            {
                "if": {"required": ["cases"], "properties": {"cases": {"minItems": 1}}},
                "then": {"properties": {"outcome": {"const": OUTCOME_CONDITIONAL}}},
            },
        ],
    }
    return {
        "calculator": {
            "title": "Calculator",
            "execution": {"taskSupport": "optional"},
            "description": (
                "Evaluate numeric expressions, including factorial and statistics (mean, stdev), or "
                "use symbolic mode for exact algebra, equation solving, calculus, matrices, and "
                "eigenvalues (eigenvals). Use == for equations and pass unknowns explicitly, as in "
                "solve(x + 2 == 5, x). Named values are returned in assignments."
            ),
            "icons": [build_tool_icon_entry(ICON_CALC)],
            "input_schema": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "expression": {
                        "type": "string",
                        "pattern": (
                            r"[^\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a"
                            r"\u2028\u2029\u202f\u205f\u3000]"
                        ),
                        "description": (
                            "Separate statements with semicolons or newlines. The last is the result. "
                            "Example: r = 3; pi*r^2. "
                            "Use + - * / // % ^, comparisons, and/or/not, and a if c else b. "
                            f"Constants: pi, e, tau. Numeric functions: {numeric_functions}. "
                            "Aggregates such as mean also take a list. "
                            "Finite summation and product include both endpoints. When high = low - 1, "
                            "the sum is 0 and the product is 1. For other reversed finite ranges, "
                            "negate the sum or take the reciprocal of the product from high + 1 through low - 1. "
                            f"Additional symbolic functions: {symbolic_functions}. "
                            "Index results with s[0], s[0][x], or M[i,j]. Limits are two-sided "
                            "unless side is 1 or -1. Series approach finite points from the right "
                            "and infinity along the real line. Check exact, constraints, outcome "
                            "and cases before interpreting the result."
                        ),
                    },
                    "variables": {
                        "type": ["object", "null"],
                        "maxProperties": MAX_VARIABLES,
                        "description": (
                            "Optional named numbers. Null means no variables. JSON decimal and "
                            "exponent tokens must convert to finite binary64 values. In symbolic "
                            "mode, put larger exact decimal literals in the expression."
                        ),
                        "additionalProperties": {"type": "number"},
                    },
                    "mode": {
                        "type": ["string", "null"],
                        "pattern": f"^(?:{mode_choices})(?![\\s\\S])",
                        "examples": list(MATH_MODES),
                        "description": (
                            f"Numeric (default, including null): integers up to {MAX_RESULT_DIGITS} "
                            "digits and floating-point decimals. Binary64 arithmetic can round decimal inputs, change equality tests and underflow to zero. Symbolic: exact decimals, free "
                            "symbols, I and oo. Inside solve, a plain expression is equated to zero. "
                            f"The numeric-only functions {numeric_only_functions} are unavailable in symbolic mode. "
                            f"Symbolic execution is limited to {CONTROL_TIMEOUT_SEC:g} s after admission. "
                            "Mode names are case-insensitive."
                        ),
                    },
                },
                "required": ["expression"],
            },
            "output_schema": {
                **value_rules,
                "$defs": {"value": {**value_rules, "properties": value_properties}},
                "properties": {
                    **value_properties,
                    "expression": {
                        "type": "string",
                        "description": "Human-readable expression",
                    },
                    "assignments": {
                        "type": "array",
                        "description": "Values of 'name = expression' statements",
                        "items": _labeled_value("name"),
                    },
                },
            },
            "annotations": build_tool_annotation_flags(
                read_only=True,
                destructive=False,
                idempotent=True,
                open_world=False,
            ),
        },
    }


def _value_properties() -> JSONDict:
    component: JSONDict = {
        "$ref": _VALUE_REFERENCE,
        "properties": {
            "result_type": {"enum": list(COMPLEX_COMPONENT_RESULT_TYPES)},
            "outcome": {"not": {"const": OUTCOME_BOUNDED_OSCILLATION}},
        },
        "if": {"properties": {"result_type": {"const": RESULT_TYPE_INFINITY}}},
        "then": {"properties": {"result_text": {"enum": list(REAL_INFINITY_TEXTS)}}},
    }
    return {
        "result": {
            "type": "number",
            "description": "The finite real JSON-number projection. Large integers, fractions and irrational values may round, and very small nonzero values may underflow to zero. Consult 'result_text', 'exact' and 'working_digits' for the retained representation",
        },
        "result_text": {
            "type": "string",
            "description": "Display text may use notation unavailable as input. Reuse intermediate values by assignment within the same call. Consult 'exact' and 'working_digits': in symbolic mode, a simplified integer or expression can still carry approximation from earlier arithmetic",
        },
        "result_type": {"type": "string", "enum": list(RESULT_TYPES)},
        "exact": {
            "type": "boolean",
            "description": "In numeric mode, true for an integer or Boolean result; earlier floating-point arithmetic is not tracked. In symbolic mode, true for an exact value with exact required conditions; approximation history is retained through simplification, except when discrete-result semantics or proven independence make the result exact",
        },
        "working_digits": {
            "type": "integer",
            "description": "Decimal digits an approximate value is carried with. Not a count of correct digits: rounding and cancellation lose accuracy, so apply N(...) as the last step",
        },
        "outcome": {
            "type": "string",
            "enum": list(MATH_OUTCOMES),
            "description": "Kind of special result, such as no_solution, partial_solutions, conditional or no_limit",
        },
        "note": {
            "type": "string",
            "description": "Explanation of the outcome, approximation or display notation",
        },
        "items": {
            "type": "array",
            "description": "Each list entry or solution as its own result",
            "items": {"$ref": _VALUE_REFERENCE},
        },
        "values": {
            "type": "object",
            "description": "Solved value of each unknown, keyed by its name",
            "additionalProperties": {"$ref": _VALUE_REFERENCE},
        },
        "cases": {
            "type": "array",
            "description": "For outcome 'conditional': the result under each parameter condition",
            "items": _labeled_value("condition"),
        },
        "constraints": {
            "type": "array",
            "description": "Conditions the value needs, such as x != 0, because the original expression is undefined elsewhere; substituting a value that breaks one gives nan",
            "items": {"type": "string"},
        },
        "entries": {
            "type": "array",
            "description": "Matrix rows of entries as text, exact unless 'exact' is false",
            "items": {"type": "array", "items": {"type": "string"}},
        },
        "components": {
            "type": "object",
            "description": "Real and imaginary parts of a complex number",
            "properties": {
                "real": component,
                "imaginary": component,
            },
            "required": ["real", "imaginary"],
            "additionalProperties": False,
        },
    }


def _labeled_value(label: str) -> JSONDict:
    return {
        "allOf": [{"$ref": _VALUE_REFERENCE}],
        "properties": {label: {"type": "string"}},
        "required": [label],
    }
