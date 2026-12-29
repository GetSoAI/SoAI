"""SoAI - MCP tool call persisted-row scope [backend/mcp/tools/tool_call_row_scope.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import StateError
from core.logging.trace import get_logger
from core.state.errors import (
    DatabaseQueueSaturatedError,
    DatabaseTimeoutError,
    DatabaseUnavailableError,
)
from core.timing.constants import RESPONSIVE_TIMEOUT_SEC
from core.tool_calls.live_update_identity import ToolCallLiveUpdateIdentity
from core.tool_calls.live_update_publishing import publish_tool_call_live_update
from core.tool_calls.status_values import TOOL_CALL_STATUS_RUNNING
from core.tool_calls.visibility import should_persist_visible_tool_call_rows

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from mcp.tools.internal_protocols import MCPUtilityToolsProtocol

__all__ = ("active_tool_call_lacks_persisted_row", "publish_running_tool_result")


LOGGER_NAME = "SoAI.mcp.tools.tool_call_row_scope"
PROGRESS_OPERATION = "mcp.tools.progress"


def active_tool_call_lacks_persisted_row(utility_tools: MCPUtilityToolsProtocol) -> bool:
    request_context = utility_tools.active_request_context.get(None)
    if request_context is None:
        return False
    return not should_persist_visible_tool_call_rows(request_context)


async def publish_running_tool_result(
    utility_tools: MCPUtilityToolsProtocol,
    tool_name: str,
    result: JSONDict,
    *,
    timeout: float = RESPONSIVE_TIMEOUT_SEC,
) -> bool:
    try:
        async with asyncio.timeout(timeout):
            await _publish_running_result(utility_tools, tool_name, result)
        return True
    except (
        TimeoutError,
        DatabaseQueueSaturatedError,
        DatabaseTimeoutError,
        DatabaseUnavailableError,
    ) as exception:
        log_handled_exception(
            get_logger(LOGGER_NAME),
            exception,
            message=f"Progress for {tool_name} could not be published.",
            operation=PROGRESS_OPERATION,
            level="warning",
        )
        return False


async def _publish_running_result(
    utility_tools: MCPUtilityToolsProtocol, tool_name: str, result: JSONDict
) -> None:
    identity = utility_tools.active_tool_call_context.get(None)
    request = utility_tools.active_request_context.get(None)
    if identity is None or request is None:
        raise StateError("Tool progress requires an active tool call.")
    row = await utility_tools.database_tool_calls.get_tool_call_by_storage_id(
        identity.storage_call_id
    )
    if row is None or row.get("status") != TOOL_CALL_STATUS_RUNNING:
        return
    row_identity = (
        row.get("tool_name"),
        row.get("conv_id"),
        row.get("call_id"),
        row.get("assistant_at_ms"),
        row.get("assistant_turn_at_ms"),
        row.get("model_variant_index"),
    )
    if identity.tool_name != tool_name or row_identity != (
        identity.tool_name,
        identity.conv_id,
        identity.call_id,
        identity.assistant_at_ms,
        identity.assistant_turn_at_ms,
        identity.model_variant_index,
    ):
        raise StateError("Tool progress does not match the active tool call.")
    await publish_tool_call_live_update(
        event_bus=utility_tools.event_bus,
        database_tool_calls=utility_tools.database_tool_calls,
        identity=ToolCallLiveUpdateIdentity(
            identity.user_id,
            identity.conv_id,
            request.trace_id,
            identity.assistant_at_ms,
            identity.assistant_turn_at_ms,
            identity.model_variant_index,
        ),
        call_id=identity.call_id,
        event_type="tool_call_updated",
        tool_payload={**row, "result": result},
        status=TOOL_CALL_STATUS_RUNNING,
        duration_ms=None,
        started_at_ms=None,
        tool_result=result,
        expected_running_storage_id=identity.storage_call_id,
    )
