"""SoAI - Canonical tool output flush publication [backend/features/assistant_timeline/tool_output_delta_publishing.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import StateError
from core.tool_calls.status_values import TOOL_CALL_STATUS_RUNNING
from features.assistant_timeline.tool_live_update_publishing import (
    publish_tool_call_live_update_for_runtime,
)
from features.assistant_timeline.tool_output_delta_drain import (
    acknowledge_tool_output_drain_locked,
    drain_pending_tool_output_deltas_locked,
)
from features.assistant_timeline.tool_payload_state import build_latest_tool_update_payload

if TYPE_CHECKING:
    from core.events.protocols import EventBusProtocol
    from core.tool_calls.protocols import DatabaseToolCallsProtocol
    from features.assistant_timeline.models import AssistantTimelineRuntime

__all__ = ("publish_pending_tool_output_locked",)


async def publish_pending_tool_output_locked(
    *,
    event_bus: EventBusProtocol,
    runtime: AssistantTimelineRuntime,
    database_tool_calls: DatabaseToolCallsProtocol,
    call_id: str,
) -> None:
    result = drain_pending_tool_output_deltas_locked(runtime=runtime, call_id=call_id)
    if result is None or not result.has_output:
        return
    payload = build_latest_tool_update_payload(
        runtime=runtime, call_id=call_id, result=result.tool_result
    )
    if payload is None:
        raise StateError("Tool output update missing canonical tool payload state.")
    await publish_tool_call_live_update_for_runtime(
        event_bus=event_bus,
        database_tool_calls=database_tool_calls,
        runtime=runtime,
        call_id=call_id,
        event_type="tool_call_updated",
        tool_payload=payload,
        status=TOOL_CALL_STATUS_RUNNING,
        duration_ms=None,
        started_at_ms=runtime.tool_call_started_at_ms_by_call_id.get(call_id),
        tool_result=result.tool_result,
    )
    acknowledge_tool_output_drain_locked(runtime, call_id, result)
