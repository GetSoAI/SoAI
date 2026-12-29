"""SoAI - Math program parsing and statement validation [backend/core/math/expression_parsing.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import ast
import keyword
import math
import re
import sys
import tokenize
from collections.abc import Collection
from dataclasses import dataclass
from io import StringIO
from itertools import pairwise

from core.math.errors import MathExpressionError, build_unsupported_element_error, statement_errors
from core.math.exact_integers import ensure_integer_within_budget, exact_decimal_ratio
from core.math.expression_limits import (
    MAX_PROGRAM_NODES,
    MAX_REWRITTEN_EXPRESSION_CHARS,
    MAX_STATEMENTS,
)
from core.math.expression_text import (
    detect_unsupported_notation,
    normalize_expression_text,
    normalize_math_identifier,
    rewrite_common_operator_aliases,
)
from core.validation.integers import is_strict_int

__all__ = (
    "MathProgram",
    "MathStatement",
    "build_syntax_error_message",
    "count_nodes",
    "parse_math_program",
    "read_real_literal",
    "read_binary_chain",
    "validate_assignment_name",
)

_EXPLICIT_MULTIPLICATION_HINT = "write multiplication explicitly, e.g. 2*pi or 3*x"
_SYNTAX_HINTS = (
    ("invalid decimal literal", _EXPLICIT_MULTIPLICATION_HINT),
    ("invalid imaginary literal", _EXPLICIT_MULTIPLICATION_HINT),
)
_MAX_REPORTED_TOKEN_CHARS = 40


@dataclass(frozen=True, slots=True)
class MathStatement:
    target: str | None
    expression: ast.expr


@dataclass(frozen=True, slots=True)
class MathProgram:
    source: str
    statements: tuple[MathStatement, ...]


def count_nodes(parsed: ast.AST) -> int:
    return sum(1 for _node in ast.walk(parsed))


def read_binary_chain(node: ast.BinOp) -> tuple[ast.expr, list[ast.BinOp]]:
    links: list[ast.BinOp] = []
    leftmost: ast.expr = node
    while isinstance(leftmost, ast.BinOp):
        links.append(leftmost)
        leftmost = leftmost.left
    links.reverse()
    return leftmost, links


def parse_math_program(
    expression: str,
    *,
    reserved_names: Collection[str],
    max_nodes: int,
) -> MathProgram:
    normalized = normalize_expression_text(expression)
    try:
        rewritten = _rewrite_program(normalized)
    except MathExpressionError:
        sources = _logical_statements(normalized)
        if len(sources) > 1:
            for index, source in enumerate(sources, 1):
                with statement_errors(index, len(sources)):
                    _rewrite_program(source)
        raise
    if len(rewritten) > MAX_REWRITTEN_EXPRESSION_CHARS:
        raise MathExpressionError("expression exceeds max length after normalization")
    try:
        module = ast.parse(rewritten, mode="exec")
    except SyntaxError as exception:
        raise MathExpressionError(build_syntax_error_message(exception)) from exception
    except ValueError as exception:
        raise MathExpressionError("Invalid expression syntax: invalid identifier") from exception
    except RecursionError as exception:
        raise MathExpressionError("Expression is too deeply nested") from exception
    except MemoryError as exception:
        raise MathExpressionError(
            "There was not enough memory to parse the expression; simplify it or split it into smaller steps"
        ) from exception
    if not module.body:
        raise MathExpressionError("expression must contain at least one calculation")
    if len(module.body) > MAX_STATEMENTS:
        raise MathExpressionError(
            f"Expression is too complex: at most {MAX_STATEMENTS} statements are allowed"
        )
    statements: list[MathStatement] = []
    total_nodes = 0
    for index, statement in enumerate(module.body, 1):
        with statement_errors(index, len(module.body)):
            statement_nodes = count_nodes(statement)
            if statement_nodes > max_nodes:
                raise MathExpressionError(
                    f"Expression is too complex: a statement may contain at most {max_nodes} elements; pass many values as one list, such as sum([...]), or split the work into steps"
                )
            total_nodes += statement_nodes
            if total_nodes > MAX_PROGRAM_NODES:
                raise MathExpressionError(
                    f"Expression is too complex: a calculation may contain at most {MAX_PROGRAM_NODES} elements; split it into separate calls"
                )
            statements.append(_build_statement(statement, reserved_names=reserved_names))
    return MathProgram(source=rewritten, statements=tuple(statements))


def _rewrite_program(source: str) -> str:
    rewritten = rewrite_common_operator_aliases(source)
    detect_unsupported_notation(rewritten)
    return _normalize_number_tokens(rewritten)


def _logical_statements(source: str) -> list[str]:
    statements: list[str] = []
    lines = source.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    start = 0
    try:
        for token in tokenize.generate_tokens(StringIO(source).readline):
            if token.type == tokenize.NEWLINE or token.string == ";":
                end = offsets[token.start[0] - 1] + token.start[1]
                if statement := source[start:end].strip():
                    statements.append(statement)
                start = end + len(token.string)
    except (tokenize.TokenError, IndentationError):
        return []
    return statements


def read_real_literal(node: ast.Constant) -> int | float:
    value = node.value
    if isinstance(value, bool):
        raise MathExpressionError("Booleans are not allowed in expressions")
    if is_strict_int(value):
        return ensure_integer_within_budget(value, subject="Number is too large")
    if isinstance(value, float):
        if not math.isfinite(value):
            raise MathExpressionError("Numbers must be finite")
        return value
    raise build_unsupported_element_error(node)


def validate_assignment_name(name: str, *, reserved_names: Collection[str]) -> str:
    name = normalize_math_identifier(name)
    if name.startswith("_"):
        raise MathExpressionError(f"Invalid variable name: {name}")
    if name in reserved_names:
        raise MathExpressionError(f"Variable name '{name}' is reserved")
    return name


def build_syntax_error_message(exception: SyntaxError) -> str:
    detail = str(exception.msg or "invalid syntax").strip() or "invalid syntax"
    for marker, hint in _SYNTAX_HINTS:
        if marker in detail:
            detail = f"{detail} ({hint})"
            break
    lineno_raw = exception.lineno
    offset_raw = exception.offset
    if lineno_raw is None or offset_raw is None:
        return f"Invalid expression syntax: {detail}"
    lineno = int(lineno_raw)
    offset = int(offset_raw)
    if lineno <= 0 or offset <= 0:
        return f"Invalid expression syntax: {detail}"
    text_value = exception.text
    if isinstance(text_value, str):
        snippet = text_value.strip().replace("\t", " ")
        if snippet:
            if len(snippet) > 80:
                snippet = f"{snippet[:77].rstrip()}..."
            return f"Invalid expression syntax at line {lineno}, column {offset}: {detail} (near: {snippet})"
    return f"Invalid expression syntax at line {lineno}, column {offset}: {detail}"


def _normalize_number_tokens(expression: str) -> str:
    lines = expression.split("\n")
    replacements: list[tuple[int, int, int, str]] = []
    digit_limit = sys.get_int_max_str_digits()
    try:
        for number, following in pairwise(tokenize.generate_tokens(StringIO(expression).readline)):
            if number.type != tokenize.NUMBER:
                continue
            literal, suffix = number.string, ""
            end = number.end[1]
            if following.type in (tokenize.NAME, tokenize.NUMBER) and number.end == following.start:
                literal, name = _split_number_from_keyword(
                    literal + following.string, following.string
                )
                end = following.end[1]
                suffix = f" {name}"
            if digit_limit and len(literal) > digit_limit:
                literal = _normalize_wide_decimal_literal(literal, digit_limit)
            if suffix or literal != number.string:
                line, start = number.start
                replacements.append((line - 1, start, end, literal + suffix))
    except tokenize.TokenError as exception:
        syntax_error = exception.__context__
        if isinstance(syntax_error, SyntaxError):
            syntax_error.offset = max(1, syntax_error.offset or 1)
            if syntax_error.lineno is not None and 1 <= syntax_error.lineno <= len(lines):
                syntax_error.text = lines[syntax_error.lineno - 1]
            raise MathExpressionError(build_syntax_error_message(syntax_error)) from exception
        raise MathExpressionError(f"Invalid expression syntax: {exception}") from exception
    except IndentationError as exception:
        raise MathExpressionError(build_syntax_error_message(exception)) from exception
    for line, start, end, replacement in reversed(replacements):
        lines[line] = lines[line][:start] + replacement + lines[line][end:]
    return "\n".join(lines)


def _normalize_wide_decimal_literal(literal: str, digit_limit: int) -> str:
    if re.fullmatch(r"(?:[1-9](?:_?[0-9])*|0(?:_?0)*)", literal):
        digits = literal.replace("_", "")
        if len(digits) > digit_limit:
            integer, _scale = exact_decimal_ratio(digits)
            return hex(integer).ljust(len(literal))
    return literal


def _split_number_from_keyword(token: str, name: str) -> tuple[str, str]:
    if keyword.iskeyword(name):
        return token[: -len(name)], name
    if token[:2].lower() == "0x":
        for candidate in keyword.kwlist:
            if len(candidate) > len(name) and token.endswith(candidate):
                literal = token[: -len(candidate)]
                if len(literal) > 2 and literal[-1] != "_":
                    return literal, candidate
    reported = token[:_MAX_REPORTED_TOKEN_CHARS]
    raise MathExpressionError(
        f"Invalid expression syntax: '{reported}' is not a valid number ({_EXPLICIT_MULTIPLICATION_HINT})"
    )


def _build_statement(
    statement: ast.stmt,
    *,
    reserved_names: Collection[str],
) -> MathStatement:
    if isinstance(statement, ast.Expr):
        return MathStatement(target=None, expression=statement.value)
    if isinstance(statement, ast.Assign):
        if len(statement.targets) != 1 or not isinstance(statement.targets[0], ast.Name):
            raise MathExpressionError(
                "Only single-name assignments are supported (name = expression)"
            )
        name = validate_assignment_name(statement.targets[0].id, reserved_names=reserved_names)
        return MathStatement(target=name, expression=statement.value)
    if isinstance(statement, ast.AugAssign) and isinstance(statement.target, ast.Name):
        name = validate_assignment_name(statement.target.id, reserved_names=reserved_names)
        current_value = ast.Name(id=name, ctx=ast.Load())
        updated_value = ast.BinOp(left=current_value, op=statement.op, right=statement.value)
        return MathStatement(target=name, expression=updated_value)
    raise MathExpressionError(
        "Unsupported statement: only calculations and assignments (name = expression) are allowed"
    )
