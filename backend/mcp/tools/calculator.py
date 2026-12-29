"""SoAI - MCP calculator tool implementation [backend/mcp/tools/calculator.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from core.concurrency.bounded_blocking import run_bounded_blocking_call
from core.concurrency.cancellation import CancellationToken
from core.concurrency.context import create_system_cancellation_id
from core.concurrency.deadlines import deadline_after
from core.errors.exceptions import ServiceUnavailableError, SoAITimeoutError
from core.errors.payload import ErrorPublicPayload
from core.errors.public_projection import apply_public_error_payload
from core.math.errors import MathExpressionError
from core.math.expression_evaluator import evaluate_math_expression
from core.math.expression_variables import snapshot_math_variables
from core.math.function_catalog import MATH_MODE_NUMERIC, MATH_MODE_SYMBOLIC, MATH_MODES
from core.math.result_projection import project_math_evaluation, project_math_value
from core.state.access import AccessAction
from core.timing.constants import CONTROL_TIMEOUT_SEC
from mcp.tools.access_control import require_tool_action
from mcp.tools.argument_fields import (
    reject_unexpected_parameters,
    require_non_empty_string,
    require_string_choice,
)
from mcp.tools.error import MCPToolError, get_arg, tool_error_from_soai_error
from mcp.tools.internal_protocols import MCPUtilityToolsProtocol

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.types.json import JSONDict, JSONValue

__all__ = ("tool_calculator",)

_ALLOWED_KEYS: frozenset[str] = frozenset({"expression", "variables", "mode"})
_EXPRESSION_MESSAGE = "Parameter 'expression' must be a non-empty string"


async def tool_calculator(utility_tools: MCPUtilityToolsProtocol, arguments: JSONDict) -> JSONDict:
    await require_tool_action(utility_tools, action=AccessAction.MCP_USE, tool_name="calculator")
    reject_unexpected_parameters(arguments, _ALLOWED_KEYS)
    expression = require_non_empty_string(
        get_arg(arguments, "expression"),
        key="expression",
        type_message=_EXPRESSION_MESSAGE,
        empty_message=_EXPRESSION_MESSAGE,
    )
    mode_value = arguments.get("mode")
    mode = (
        MATH_MODE_NUMERIC
        if mode_value is None
        else require_string_choice(mode_value, key="mode", choices=MATH_MODES)
    )
    variables = arguments.get("variables")
    try:
        if mode == MATH_MODE_SYMBOLIC:
            projection = await utility_tools.symbolic_math_runner.evaluate(expression, variables)
        else:
            variables = snapshot_math_variables(variables)

            def require_open() -> None:
                if utility_tools.numeric_math_closed:
                    failure = ServiceUnavailableError(
                        "Numeric evaluation is unavailable because it is shutting down."
                    )
                    apply_public_error_payload(
                        failure,
                        ErrorPublicPayload(
                            code=failure.code,
                            message=failure.message,
                            http_status=failure.http_status,
                        ),
                    )
                    raise tool_error_from_soai_error(failure)

            cancellation = CancellationToken(
                create_system_cancellation_id("mcp.calculator.numeric")
            )
            try:
                projection = await run_bounded_blocking_call(
                    utility_tools.numeric_math_pool,
                    _calculate_numeric,
                    expression,
                    variables,
                    deadline_after(CONTROL_TIMEOUT_SEC),
                    cancellation,
                    check_admission=require_open,
                    total_timeout_sec=CONTROL_TIMEOUT_SEC,
                )
            except TimeoutError as exception:
                cancellation.cancel("Numeric calculation deadline expired.")
                failure = SoAITimeoutError(
                    f"Numeric evaluation exceeded the {CONTROL_TIMEOUT_SEC:g}-second limit; simplify the expression or retry when other calculations finish",
                )
                apply_public_error_payload(
                    failure,
                    ErrorPublicPayload(
                        code=failure.code,
                        message=failure.message,
                        http_status=failure.http_status,
                    ),
                )
                raise tool_error_from_soai_error(failure) from exception
            except asyncio.CancelledError:
                cancellation.cancel("Numeric calculation cancelled.")
                raise
    except MathExpressionError as exception:
        raise MCPToolError(-32602, exception.message) from exception
    return {"expression": expression, **projection}


def _calculate_numeric(
    expression: str,
    variables: JSONValue | None,
    deadline: MonotonicDeadline,
    cancellation_token: CancellationTokenProtocol,
) -> JSONDict:
    evaluation = evaluate_math_expression(
        expression, variables=variables, deadline=deadline, cancellation_token=cancellation_token
    )
    return project_math_evaluation(evaluation, project_value=project_math_value)
