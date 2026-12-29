"""SoAI - Structural text for completed and deferred symbolic values [backend/core/math/symbolic_text.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ast
import re
import sys
from typing import TYPE_CHECKING, override

from sympy import Basic, Expr, ImmutableMatrix, NumberSymbol, Order, Rel, Symbol, nan, zoo
from sympy.printing.str import StrPrinter

from core.math.function_catalog import SYMBOLIC_CONSTANT_NAMES, build_math_function_specs
from core.math.result_projection import (
    APPROXIMATION_NOTE,
    OUTCOME_PARTIAL_SOLUTIONS,
    ensure_displayable_integer,
)
from core.math.symbolic_values import (
    OPAQUE_SERIES_NAME,
    UNEVALUATED_SYMBOLIC_TYPES,
    SymbolicOutcome,
)
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sympy import Integer, Rational
    from sympy.logic.boolalg import Boolean
    from sympy.printing.str import Printable

    from core.math.expression_parsing import MathStatement
    from core.math.symbolic_values import SymbolicValue
    from core.types.json import JSONDict

__all__ = (
    "describe_symbolic_display",
    "describe_condition",
    "display_symbolic_description",
    "format_symbolic_text",
    "symbolic_display_names",
)

_NATIVE_SPELLINGS = (
    ("S.Exp1", "E"),
    ("S.EulerGamma", "EulerGamma"),
    ("S.Catalan", "Catalan"),
    ("S.GoldenRatio", "GoldenRatio"),
    ("S.TribonacciConstant", "TribonacciConstant"),
    ("S.ComplexInfinity", "zoo"),
    ("S.NaN", "nan"),
)


def display_symbolic_description(text: str, names: frozenset[str]) -> str:
    if "S." not in text:
        return text
    spellings = dict(_NATIVE_SPELLINGS)

    def render(match: re.Match[str]) -> str:
        qualified = match.group()
        native = spellings.get(qualified, qualified)
        if native in names:
            return "e" if qualified == "S.Exp1" else qualified
        return native

    return re.sub(r"\bS\.[A-Za-z][A-Za-z0-9]*\b", render, text)


def symbolic_display_names(statements: Sequence[MathStatement]) -> frozenset[str]:
    names = {statement.target for statement in statements if statement.target is not None}
    names.update(
        node.id
        for statement in statements
        for node in ast.walk(statement.expression)
        if isinstance(node, ast.Name)
    )
    return frozenset(names.difference(SYMBOLIC_CONSTANT_NAMES))


class _CalculatorStrPrinter(StrPrinter):
    @override
    def _print(self, expr: Printable, **kwargs: Basic | str | int | None) -> str:
        if isinstance(expr, Order) and any(
            symbol.name == OPAQUE_SERIES_NAME for symbol in expr.variables
        ):
            return "O(1)"
        text = super()._print(expr, **kwargs)
        if isinstance(expr, NumberSymbol) or expr is nan or expr is zoo:
            qualified = f"S.{type(expr).__name__}"
            if any(qualified == spelling for spelling, _ in _NATIVE_SPELLINGS):
                return qualified
        return text

    @override
    def _print_Integer(self, expr: Integer) -> str:
        return ensure_displayable_integer(expr.p, name=None, embedded=True)

    @override
    def _print_Rational(self, expr: Rational) -> str:
        numerator = ensure_displayable_integer(expr.p, name=None, embedded=True)
        if expr.q == 1:
            return numerator
        return f"{numerator}/{ensure_displayable_integer(expr.q, name=None, embedded=True)}"


def format_symbolic_text(
    value: Basic | Sequence[Basic], *, names: frozenset[str] | None = None
) -> str:
    entries = (value,) if isinstance(value, Basic) else value
    pending = (item for entry in entries for item in entry.atoms(*UNEVALUATED_SYMBOLIC_TYPES))
    order = "none" if any(not item.free_symbols for item in pending) else None
    printer = _CalculatorStrPrinter({"order": order})
    if isinstance(value, ImmutableMatrix) and (rows := value.tolist()):
        text = f"Matrix({printer.doprint(rows)})"
    else:
        text = printer.doprint(value)
    if names is None or "S." not in text:
        return text
    names = names.union(symbol.name for item in entries for symbol in item.atoms(Symbol))
    return display_symbolic_description(text, names)


def describe_condition(condition: Boolean) -> str:
    if isinstance(condition, Rel):
        left = format_symbolic_text(condition.lhs)
        right = format_symbolic_text(condition.rhs)
        return f"{left} {condition.rel_op} {right}"
    return format_symbolic_text(condition)


def _display_hint(text: str, names: frozenset[str]) -> str:
    notes: list[str] = []
    if "E" not in names and re.search(r"\bE\b", text):
        notes.append(
            "Displayed E is Euler's number. Enter e or exp(1) because E is a free symbol in input."
        )
    calls = set(re.findall(r"\b([a-zA-Z]\w*)\(", text))
    if calls:
        specs = build_math_function_specs()
        unsupported = sorted(
            name for name in calls if name not in specs or not specs[name].symbolic
        )
        if unsupported:
            notes.append(
                f"Display-only notation includes {', '.join(unsupported)}. Reuse the value by assignment within the same call."
            )
    return " ".join(notes)


def describe_symbolic_display(
    projection: JSONDict, value: SymbolicValue, display_names: frozenset[str]
) -> str:
    text = str(projection["result_text"])
    if isinstance(value, SymbolicOutcome) and any(
        case.outcome == OUTCOME_PARTIAL_SOLUTIONS
        and any(
            isinstance(item, Expr) and item.free_symbols and case.restrictions_of(item)
            for item in case.items
        )
        for case in (value, *(child for _, child in value.cases))
    ):
        text = f"Candidates subject to individual constraints — {text}"
        projection["result_text"] = text
    hint = _display_hint(text, display_names)
    digits = projection.get("working_digits")
    high_precision = (
        is_strict_int(digits) and digits > sys.float_info.dig and "result" in projection
    )
    if (
        projection.get("result") == 0
        and isinstance(value, Expr)
        and value.is_zero is False
        and "note" not in projection
    ):
        hint = f"Nonzero value rounded to zero by underflow. {APPROXIMATION_NOTE} {hint}"
    elif high_precision and "note" not in projection:
        hint = f"{APPROXIMATION_NOTE} {hint}"
    if high_precision:
        hint = f"Working digits do not restore accuracy lost in earlier steps. {hint}"
    if hint:
        projection["note"] = f"{projection.get('note', '')} {hint}".strip()
    return text
