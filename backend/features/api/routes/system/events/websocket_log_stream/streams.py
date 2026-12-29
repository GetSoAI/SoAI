"""SoAI - WebSocket log streaming with backpressure handling [backend/features/api/routes/system/events/websocket_log_stream/streams.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio

from core.errors.exception_logging import log_exception
from core.errors.exceptions import NotFoundError, ValidationError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.logging.trace import get_logger
from core.state.access import AccessAction
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from features.api.routes.system.events.internal_protocols import WebSocketEventTypes
from features.api.routes.system.events.websocket_cancellation_ids import (
    resolve_connection_cancellation_id_or_create,
)
from features.api.routes.system.events.websocket_errors import enqueue_websocket_error
from features.api.routes.system.events.websocket_log_stream.events import (
    build_log_stream_identity,
    build_log_stream_subscribed_payload,
)
from features.api.routes.system.events.websocket_log_stream.forwarding import forward_log_stream
from features.api.routes.system.events.websocket_log_stream.stop import stop_log_stream
from features.api.routes.system.events.websocket_log_stream.subscription import (
    ScopedLogSubscription,
)
from features.api.runtime.container.enqueue_warning_tracker import EnqueueWarningTracker
from features.api.runtime.event_enqueue import enqueue_event_or_warn
from features.api.runtime.log_source_resolution import resolve_log_source_name
from features.api.streaming.websocket import WebsocketConnection

__all__ = (
    "start_log_stream",
    "stop_log_stream",
)

LOGGER_NAME = "SoAI.features.api.streams"
OPERATION_API_SYSTEM_WEBSOCKET_SYSTEM_EVENTS_LOG_STREAM_SUBSCRIPTION = (
    "api_system.websocket.system_events.log_stream.subscription"
)


async def start_log_stream(
    source_name: str,
    *,
    connection: WebsocketConnection,
    shutdown_event: asyncio.Event,
    enqueue_warning_tracker: EnqueueWarningTracker,
    trace_id: str | None,
    history_limit: int | None = None,
    subscription: ScopedLogSubscription | None = None,
) -> None:
    logger = get_logger(LOGGER_NAME)
    normalized = (source_name or "").strip()
    if not normalized:
        await enqueue_websocket_error(
            enqueue_warning_tracker,
            connection.queue,
            trace_id,
            WebSocketEventTypes.LOG_STREAM_ERROR,
            "source_name is required to subscribe.",
            code="invalid_request_error",
        )
        return
    details = build_log_stream_identity(
        normalized, subscription.subscription_id if subscription else None
    )
    if AccessAction.LOG_ACCESS not in connection.granted_actions:
        await enqueue_websocket_error(
            enqueue_warning_tracker,
            connection.queue,
            trace_id,
            WebSocketEventTypes.LOG_STREAM_ERROR,
            "Insufficient permissions to subscribe to log streams.",
            code="forbidden_error",
            details=details,
        )
        return
    resolved_source_name = resolve_log_source_name(connection.api_context.dependencies, normalized)
    stream_key = subscription.key if subscription else resolved_source_name
    log_manager = connection.api_context.dependencies.log_manager
    if log_manager is None:
        await enqueue_websocket_error(
            enqueue_warning_tracker,
            connection.queue,
            trace_id,
            WebSocketEventTypes.LOG_STREAM_ERROR,
            "Log streaming is unavailable.",
            code="service_unavailable",
            details=details,
        )
        return
    try:
        if subscription is None:
            await asyncio.to_thread(log_manager.get_recent_logs, resolved_source_name, 1)
    except ValidationError as exception:
        not_found_error = NotFoundError(
            "Log source not found.",
            operation="api_system.websocket.system_events.log_stream.subscription",
            details={"source_name": normalized},
            cause=exception,
        )
        log_exception(
            logger,
            not_found_error,
            message="Log source not found during stream subscription",
            operation=OPERATION_API_SYSTEM_WEBSOCKET_SYSTEM_EVENTS_LOG_STREAM_SUBSCRIPTION,
            details={"source_name": resolved_source_name},
            level="warning",
        )
        await enqueue_websocket_error(
            enqueue_warning_tracker,
            connection.queue,
            trace_id,
            WebSocketEventTypes.LOG_STREAM_ERROR,
            not_found_error.message,
            code="not_found_error",
            details=details,
        )
        return
    except RECOVERABLE_EXCEPTIONS as exception:
        log_exception(
            logger,
            exception,
            message="Log stream subscription preflight failed",
            operation=OPERATION_API_SYSTEM_WEBSOCKET_SYSTEM_EVENTS_LOG_STREAM_SUBSCRIPTION,
            details={"source_name": resolved_source_name},
            level="warning",
        )
        await enqueue_websocket_error(
            enqueue_warning_tracker,
            connection.queue,
            trace_id,
            WebSocketEventTypes.LOG_STREAM_ERROR,
            "Log streaming is unavailable.",
            code="service_unavailable",
            details=details,
        )
        return

    if stream_key in connection.log_streams:
        await stop_log_stream(
            resolved_source_name,
            connection=connection,
            enqueue_warning_tracker=enqueue_warning_tracker,
            trace_id=trace_id,
            emit_event=False,
            suppress_closed_event=True,
            subscription=subscription,
            replacing=True,
        )
    cancellation_id = resolve_connection_cancellation_id_or_create(
        connection,
        subsystem="ws_log_stream",
        trace_id=trace_id,
        owner=subscription.subscription_id if subscription else resolved_source_name,
    )

    def finalize_owner(task: asyncio.Task[None]) -> None:
        if connection.log_streams.get(stream_key) is task:
            connection.log_streams.pop(stream_key, None)
            if subscription:
                connection.log_stream_subscription_ids.pop(subscription.key, None)

    forward_task = spawn_tracked_task(
        forward_log_stream(
            logger=logger,
            connection=connection,
            log_manager=log_manager,
            normalized=normalized,
            resolved_source_name=resolved_source_name,
            history_limit=history_limit,
            subscription=subscription,
            trace_id=trace_id,
            shutdown_event=shutdown_event,
            enqueue_warning_tracker=enqueue_warning_tracker,
        ),
        name=f"ws-log-stream-{resolved_source_name}",
        done_callback=finalize_owner,
        logger=logger,
        cancellation_binder=connection.api_context.dependencies.task_cancellation_binder,
        cancellation_id=cancellation_id,
        owner="ws_log_stream",
        finalizer_tracker=connection.api_context.dependencies.task_finalizer_tracker,
    )
    connection.log_streams[stream_key] = forward_task
    if subscription:
        connection.log_stream_subscription_ids[subscription.key] = subscription.subscription_id
    if subscription is not None:
        return
    enqueue_event_or_warn(
        enqueue_warning_tracker,
        connection.queue,
        build_log_stream_subscribed_payload(resolved_source_name),
        "WebSocket log stream subscribed",
    )
