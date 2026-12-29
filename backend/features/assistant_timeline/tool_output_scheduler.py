"""SoAI - Trailing tool output flush scheduling [backend/features/assistant_timeline/tool_output_scheduler.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.terminal.shell_output_policy import SHELL_OUTPUT_FLUSH_INTERVAL_MS
from core.timing.monotonic import monotonic_ms
from features.assistant_timeline.publish import ensure_chat_stream_publish_lock
from features.assistant_timeline.tool_events_flushing import (
    flush_pending_tool_output_deltas_for_call_id_locked,
)

if TYPE_CHECKING:
    from core.conversations.protocols_database_message_streaming import (
        DatabaseStreamingMessagesProtocol,
    )
    from core.events.protocols import EventBusProtocol
    from core.tool_calls.protocols import DatabaseToolCallsProtocol
    from features.assistant_timeline.models import AssistantTimelineRuntime

__all__ = ("schedule_pending_tool_output_flush",)


def _pending_calls(runtime: AssistantTimelineRuntime) -> set[str]:
    pending = set(runtime.pending_shell_output_ranges)
    return (pending & runtime.emitted_tool_call_started_ids) - runtime.completed_tool_call_ids


def schedule_pending_tool_output_flush(
    *,
    runtime: AssistantTimelineRuntime,
    event_bus: EventBusProtocol,
    database_messages: DatabaseStreamingMessagesProtocol,
    database_tool_calls: DatabaseToolCallsProtocol,
) -> None:
    current = runtime.tool_output_flush_task
    if current is not None and not current.done() or not _pending_calls(runtime):
        return

    async def flush_pending() -> None:
        try:
            while True:
                async with ensure_chat_stream_publish_lock(runtime):
                    calls = _pending_calls(runtime)
                    if not calls:
                        return
                    now = monotonic_ms()
                    remaining = min(
                        max(
                            0,
                            runtime.tool_output_delta_last_flush_monotonic_ms_by_call_id.get(
                                call_id, 0
                            )
                            + SHELL_OUTPUT_FLUSH_INTERVAL_MS
                            - now,
                        )
                        for call_id in calls
                    )
                if remaining:
                    await asyncio.sleep(remaining / 1000)
                async with ensure_chat_stream_publish_lock(runtime):
                    now = monotonic_ms()
                    for call_id in _pending_calls(runtime):
                        last = runtime.tool_output_delta_last_flush_monotonic_ms_by_call_id.get(
                            call_id, 0
                        )
                        if now - last < SHELL_OUTPUT_FLUSH_INTERVAL_MS:
                            continue
                        await flush_pending_tool_output_deltas_for_call_id_locked(
                            event_bus=event_bus,
                            runtime=runtime,
                            database_messages=database_messages,
                            database_tool_calls=database_tool_calls,
                            call_id=call_id,
                        )
        finally:
            if runtime.tool_output_flush_task is asyncio.current_task():
                runtime.tool_output_flush_task = None

    runtime.tool_output_flush_task = create_ephemeral_task(
        flush_pending(),
        name=f"tool-output-flush-{runtime.conv_id}",
    )
