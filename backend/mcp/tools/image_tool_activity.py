"""SoAI - Durable image tool activity publication [backend/mcp/tools/image_tool_activity.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import StateError
from core.tool_calls.live_update_identity import ToolCallLiveUpdateIdentity
from core.tool_calls.live_update_publishing import publish_tool_call_live_update
from core.tool_calls.tool_payloads import build_tool_payload
from mcp.tools.tool_call_row_scope import active_tool_call_lacks_persisted_row

if TYPE_CHECKING:
    from core.runtime.request_context import RequestContext
    from core.types.json import JSONDict
    from mcp.tools.internal_protocols import MCPUtilityToolsProtocol

__all__ = ("publish_image_tool_running",)


async def publish_image_tool_running(
    utility_tools: MCPUtilityToolsProtocol,
    context: RequestContext,
    reference: JSONDict,
    *,
    tool_name: str,
) -> None:
    identity = utility_tools.active_tool_call_context.get(None)
    if identity is None or active_tool_call_lacks_persisted_row(utility_tools):
        return
    task_id = reference["task_id"]
    if not isinstance(task_id, str):
        raise StateError("Image activity requires a task identity.")
    snapshot = await utility_tools.task_registry.get(task_id, force_refresh=True)
    if snapshot is None:
        raise StateError("Accepted image activity has no durable task snapshot.")
    result: JSONDict = {
        "provider": "soai",
        "status": snapshot.status.value,
        "studio_task": reference,
    }
    payload = build_tool_payload(
        call_id=identity.call_id,
        tool_name=tool_name,
        status="running",
        message_index=identity.message_index,
        sequence_index=identity.sequence_index,
        content_index_before=identity.content_index_before,
        thinking_index_before=identity.thinking_index_before,
        collapsed=False,
        assistant_turn_at_ms=identity.assistant_turn_at_ms,
        model_variant_index=identity.model_variant_index,
        turn_id=identity.turn_id,
        iteration_index=identity.iteration_index,
        result=result,
    )
    await publish_tool_call_live_update(
        event_bus=utility_tools.event_bus,
        database_tool_calls=utility_tools.database_tool_calls,
        identity=ToolCallLiveUpdateIdentity(
            identity.user_id,
            identity.conv_id,
            context.trace_id,
            identity.assistant_at_ms,
            identity.assistant_turn_at_ms,
            identity.model_variant_index,
        ),
        call_id=identity.call_id,
        event_type="tool_call_updated",
        tool_payload=payload,
        status="running",
        duration_ms=None,
        started_at_ms=None,
        tool_result=result,
    )
