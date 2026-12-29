"""SoAI - Latest-only scheduling of WebSocket chat token counts [backend/features/api/routes/system/events/websocket_chat_token_count/scheduling.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from features.api.routes.system.events.websocket_chat_token_count.handler import (
    handle_chat_token_count,
)
from features.api.routes.system.events.websocket_request_tasks import spawn_request_task

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from features.api.routes.system.events.websocket_event_context import (
        WebsocketEventRuntimeContext,
    )

__all__ = ("schedule_chat_token_count",)

TOKEN_COUNT_TASK_KEY = "chat_token_count"


def schedule_chat_token_count(
    data: JSONDict,
    *,
    runtime_context: WebsocketEventRuntimeContext,
) -> None:
    superseded = runtime_context.connection.request_tasks.get(TOKEN_COUNT_TASK_KEY)
    if superseded is not None:
        superseded.cancel()
    spawn_request_task(
        handle_chat_token_count(
            data,
            request=runtime_context.request,
            api_context=runtime_context.api_context,
            connection=runtime_context.connection,
            enqueue_warning_tracker=runtime_context.enqueue_warning_tracker,
            trace_id=runtime_context.trace_id,
        ),
        runtime_context=runtime_context,
        task_key=TOKEN_COUNT_TASK_KEY,
        name="ws-chat-token-count",
        subsystem="ws_chat_token_count",
    )
