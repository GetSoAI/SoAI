"""SoAI - Symbolic math evaluation in an owned child process [backend/core/math/symbolic_worker.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import sys
from functools import partial
from typing import TYPE_CHECKING

from core.errors.exceptions import ProcessError, ValidationError
from core.math.ast_evaluator import describe_function_failure
from core.math.errors import MathExpressionError
from core.math.expression_limits import (
    MAX_NESTING_DEPTH,
    MAX_STATEMENT_NODES,
    SYMBOLIC_MEMORY_LIMIT_BYTES,
)
from core.math.expression_parsing import parse_math_program
from core.math.expression_variables import coerce_variables_map
from core.math.function_catalog import build_math_function_specs
from core.math.program_evaluation import run_math_program
from core.math.result_projection import project_program_results
from core.math.symbolic_conversion import (
    build_symbolic_constants,
    convert_node,
)
from core.math.symbolic_functions import build_symbolic_functions
from core.math.symbolic_process import (
    SYMBOLIC_MEMORY_EXIT_CODE,
    SYMBOLIC_MEMORY_MESSAGE,
    SYMBOLIC_MEMORY_SETUP_EXIT_CODE,
)
from core.math.symbolic_projection import project_symbolic_value
from core.math.symbolic_requests import read_symbolic_worker_variables
from core.math.symbolic_syntax import exact_rational, validate_symbolic_structure
from core.math.symbolic_text import display_symbolic_description, symbolic_display_names
from core.math.symbolic_values import SYMBOLIC_FAILURES, SymbolicEvaluationContext
from core.runtime.process_exit_deadline import ProcessExitDeadline
from core.serialization.json import serialize_json_compact_stable_strict
from core.serialization.json_parsing import parse_json_dict
from core.system.resource_limits import limit_current_process_memory
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from core.validation.strict_numbers import require_finite_float_strict

if TYPE_CHECKING:

    from core.math.expression_parsing import MathStatement
    from core.math.symbolic_values import (
        DomainRestriction,
        SymbolicPrecisionEvidence,
        SymbolicValue,
    )
    from core.types.json import JSONDict, JSONValue

    type StatementRestrictions = list[
        tuple[tuple[DomainRestriction, ...], SymbolicPrecisionEvidence]
    ]

__all__ = (
    "build_symbolic_response",
    "evaluate_symbolic_expression",
    "main",
)


def evaluate_symbolic_expression(
    expression: str,
    *,
    variables: JSONValue | None,
) -> JSONDict:
    constants = build_symbolic_constants()
    scope: dict[str, SymbolicValue] = {
        name: exact_rational(value)
        for name, value in coerce_variables_map(
            variables, reserved_names=constants, preserve_decimal_tokens=True
        ).items()
    }
    program = parse_math_program(
        expression,
        reserved_names=constants,
        max_nodes=MAX_STATEMENT_NODES,
    )
    context = SymbolicEvaluationContext(
        variables=scope,
        functions=build_symbolic_functions(),
        constants=constants,
        specs=build_math_function_specs(),
        max_depth=MAX_NESTING_DEPTH,
        source=program.source,
    )
    recorded: StatementRestrictions = []
    names = symbolic_display_names(program.statements).union(scope)
    try:
        evaluation = run_math_program(
            program.statements,
            scope=scope,
            evaluate_statement=partial(
                _evaluate_symbolic_statement, context=context, recorded=recorded
            ),
        )
    except MathExpressionError as exception:
        message = display_symbolic_description(exception.message, names)
        if message == exception.message:
            raise
        raise MathExpressionError(message) from exception

    def project(value: SymbolicValue, name: str | None, index: int) -> JSONDict:
        restrictions, precision = recorded[index - 1]
        try:
            return project_symbolic_value(
                value, name, restrictions, precision=precision, display_names=names
            )
        except SYMBOLIC_FAILURES as exception:
            raise MathExpressionError(
                "The result could not be written out; simplify it or approximate it with N(...)"
            ) from exception

    return project_program_results(evaluation, project)


def build_symbolic_response(expression: str, variables: JSONValue | None) -> JSONDict:
    try:
        projection = evaluate_symbolic_expression(expression, variables=variables)
    except MathExpressionError as exception:
        return {"status": "error", "message": exception.message}
    except MemoryError:
        return {"status": "error", "message": SYMBOLIC_MEMORY_MESSAGE}
    except RecursionError:
        return {
            "status": "error",
            "message": "Expression is too deeply nested or too complex for symbolic evaluation",
        }
    return {"status": "ok", **projection}


def main() -> None:
    try:
        _serve_request()
    except MemoryError:
        os._exit(SYMBOLIC_MEMORY_EXIT_CODE)


def _serve_request() -> None:
    try:
        limit_current_process_memory(
            SYMBOLIC_MEMORY_LIMIT_BYTES, exceeded_exit_code=SYMBOLIC_MEMORY_EXIT_CODE
        )
    except ProcessError:
        os._exit(SYMBOLIC_MEMORY_SETUP_EXIT_CODE)
    request = parse_json_dict(
        sys.stdin.buffer.read(),
        field="symbolic evaluation request",
        reject_duplicate_keys=True,
    )
    expression = request.get("expression")
    if not isinstance(expression, str):
        raise ValidationError("Symbolic evaluation request requires an expression string.")
    timeout_sec = require_finite_float_strict(
        request.get("timeout_sec"),
        error_message="Symbolic evaluation request requires a finite timeout.",
    )
    with ProcessExitDeadline() as exit_deadline:
        exit_deadline.begin_shutdown(timeout_sec + LOCAL_IO_TIMEOUT_SEC)
        response = build_symbolic_response(expression, read_symbolic_worker_variables(request))
        sys.stdout.buffer.write(serialize_json_compact_stable_strict(response).encode("utf-8"))
        sys.stdout.buffer.flush()


def _evaluate_symbolic_statement(
    statement: MathStatement,
    *,
    context: SymbolicEvaluationContext,
    recorded: StatementRestrictions,
) -> SymbolicValue:
    context.restrictions.clear()
    context.converted.clear()
    try:
        validate_symbolic_structure(statement.expression, context, depth=1)
        value = convert_node(statement.expression, context, depth=1)
    except SYMBOLIC_FAILURES as exception:
        raise MathExpressionError(
            f"Symbolic evaluation failed: {describe_function_failure(exception)}"
        ) from exception
    restrictions = tuple(context.restrictions)
    precision = context.converted[statement.expression].precision
    recorded.append((restrictions, precision))
    if statement.target is not None:
        context.named_restrictions[statement.target] = restrictions
        context.named_precisions[statement.target] = precision
    return value


if __name__ == "__main__":
    main()
