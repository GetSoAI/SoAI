"""SoAI - WebSocket stream subscription field validation [backend/features/api/routes/system/events/websocket_subscription_validation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.logging.handlers.retained_history import MAX_LOG_HISTORY_REQUEST
from core.types.json import JSONDict
from core.validation.integers import is_strict_int
from features.api.routes.system.events.internal_protocols import WebSocketEventTypes
from features.api.routes.system.events.websocket_errors import enqueue_websocket_error
from features.api.routes.system.events.websocket_log_stream.subscription import (
    read_log_subscription_error_identity,
)
from features.api.runtime.container.enqueue_warning_tracker import EnqueueWarningTracker
from features.api.streaming.websocket import WebsocketConnection

__all__ = (
    "require_history_limit",
    "require_source_name",
)


async def require_source_name(
    data: JSONDict,
    *,
    enqueue_warning_tracker: EnqueueWarningTracker,
    connection: WebsocketConnection,
    trace_id: str | None,
    action: str,
) -> str | None:
    source_name = data.get("source_name")
    if isinstance(source_name, str) and source_name.strip():
        return source_name
    await enqueue_websocket_error(
        enqueue_warning_tracker,
        connection.queue,
        trace_id,
        WebSocketEventTypes.INVALID_REQUEST,
        f"{action} requires a non-empty source_name.",
        code="invalid_request_error",
    )
    return None


async def require_history_limit(
    data: JSONDict,
    *,
    enqueue_warning_tracker: EnqueueWarningTracker,
    connection: WebsocketConnection,
    trace_id: str | None,
) -> int | None:
    value = data.get("history_limit")
    if "history_limit" not in data:
        return None
    if is_strict_int(value) and 1 <= int(value) <= MAX_LOG_HISTORY_REQUEST:
        return int(value)
    identity = read_log_subscription_error_identity(data)
    await enqueue_websocket_error(
        enqueue_warning_tracker,
        connection.queue,
        trace_id,
        (
            WebSocketEventTypes.LOG_STREAM_ERROR
            if "subscription_id" in identity
            else WebSocketEventTypes.INVALID_REQUEST
        ),
        f"subscribe_log_stream history_limit must be an integer between 1 and {MAX_LOG_HISTORY_REQUEST}.",
        code="invalid_request_error",
        details=identity if "subscription_id" in identity else None,
    )
    return None
