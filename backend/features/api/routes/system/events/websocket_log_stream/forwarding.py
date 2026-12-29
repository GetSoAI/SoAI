"""SoAI - Authorized log forwarding and exact subscription finalization [backend/features/api/routes/system/events/websocket_log_stream/forwarding.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.queue_ops import QueueDropTracker
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.exceptions import FeatureDisabledError
from core.errors.public_projection import project_public_error
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.logging.protocols import LoggingManagerProtocol, TraceLogger
from core.state.access import AccessAction
from core.tasks.progress import StreamBackpressureController
from core.types.json_value import filter_json_dict_list
from features.api.routes.system.events.internal_protocols import WebSocketEventTypes
from features.api.routes.system.events.websocket_errors import enqueue_websocket_error
from features.api.routes.system.events.websocket_log_stream.delivery import (
    enqueue_log_batch,
    record_log_drop,
    update_log_queue_metrics,
)
from features.api.routes.system.events.websocket_log_stream.events import (
    build_log_batch_payload,
    build_log_stream_closed_payload,
    build_log_stream_identity,
    build_log_stream_reconfigured_payload,
    build_log_stream_subscribed_payload,
)
from features.api.routes.system.events.websocket_log_stream.subscription import (
    ScopedLogSubscription,
)
from features.api.routes.system.events.websocket_permission_refresh import (
    refresh_websocket_event_subscriptions,
)
from features.api.runtime.container.enqueue_warning_tracker import EnqueueWarningTracker
from features.api.runtime.event_enqueue import enqueue_correlated_event, enqueue_event_or_warn
from features.api.streaming.websocket import WebsocketConnection

__all__ = ("forward_log_stream",)

_LOG_STREAM_DROP_WARNING_INTERVAL_SECONDS = 30.0
_LOG_STREAM_FAILURES: tuple[type[Exception], ...] = (FeatureDisabledError,) + RECOVERABLE_EXCEPTIONS
OPERATION_API_SYSTEM_WEBSOCKET_SYSTEM_EVENTS_LOG_STREAM_FORWARD = (
    "api_system.websocket.system_events.log_stream.forward"
)


async def forward_log_stream(
    *,
    logger: TraceLogger,
    connection: WebsocketConnection,
    log_manager: LoggingManagerProtocol,
    normalized: str,
    resolved_source_name: str,
    history_limit: int | None,
    subscription: ScopedLogSubscription | None,
    trace_id: str | None,
    shutdown_event: asyncio.Event,
    enqueue_warning_tracker: EnqueueWarningTracker,
) -> None:
    log_backpressure_controller = StreamBackpressureController()
    drop_tracker = QueueDropTracker(_LOG_STREAM_DROP_WARNING_INTERVAL_SECONDS)
    timeout = connection.api_context.dependencies.config.get_float(
        "SERVER.HTTP.LOG_STREAM.TIMEOUT_SEC",
    )
    batch_size = connection.api_context.dependencies.config.get_int(
        "SERVER.HTTP.LOG_STREAM.BATCH_SIZE",
    )
    idle_ping = (
        connection.api_context.dependencies.config.get_int("SERVER.HTTP.LOG_STREAM.INTERVAL_MS")
        / 1000.0
    )
    stream_key = subscription.key if subscription else resolved_source_name
    subscription_id = subscription.subscription_id if subscription else None
    details = build_log_stream_identity(resolved_source_name, subscription_id)
    generator = log_manager.stream_log_batches(
        resolved_source_name,
        batch_size=batch_size,
        timeout=timeout,
        shutdown_event=shutdown_event,
        idle_ping_interval=idle_ping,
        min_batch_interval=idle_ping,
        history_limit=history_limit,
        minimum_level=subscription.minimum_level if subscription else None,
        scoped=subscription is not None,
    )
    try:
        async for event in generator:
            if subscription:
                await refresh_websocket_event_subscriptions(
                    event_bus=connection.api_context.dependencies.event_bus,
                    connection=connection,
                    event_handler=connection.event_handler,
                    force=False,
                )
            if AccessAction.LOG_ACCESS not in connection.granted_actions:
                await enqueue_websocket_error(
                    enqueue_warning_tracker,
                    connection.queue,
                    trace_id,
                    WebSocketEventTypes.LOG_STREAM_ERROR,
                    "Log access permission has been withdrawn.",
                    code="forbidden_error",
                    details=details,
                    shutdown_event=shutdown_event,
                )
                return
            if event.get("type") == "subscribed":
                acknowledgement = build_log_stream_subscribed_payload(
                    resolved_source_name, subscription_id
                )
                acknowledgement.update(
                    {key: value for key, value in event.items() if key != "type"}
                )
                if not await enqueue_correlated_event(
                    enqueue_warning_tracker,
                    connection.queue,
                    acknowledgement,
                    shutdown_event,
                    "WebSocket log stream subscribed",
                ):
                    return
                continue
            if event.get("type") == "batch":
                entries_value = event.get("entries", [])
                entries = filter_json_dict_list(entries_value)
                batch_mode_value = event.get("mode", "live")
                batch_mode = batch_mode_value if isinstance(batch_mode_value, str) else "live"
                queue_depth = connection.queue.qsize()
                queue_max = connection.queue.maxsize
                backoff_sec, max_entries = log_backpressure_controller.compute_parameters(
                    queue_depth,
                    queue_max,
                )
                if batch_mode != "history" and entries and max_entries < len(entries):
                    dropped = len(entries) - max_entries
                    entries = entries[-max_entries:]
                    record_log_drop(
                        logger,
                        connection,
                        dropped,
                        queue_depth,
                        queue_max,
                        drop_tracker=drop_tracker,
                    )
                payload = build_log_batch_payload(
                    resolved_source_name, batch_mode, entries, subscription_id
                )
                if subscription:
                    payload.update(
                        {
                            key: value
                            for key, value in event.items()
                            if key not in ("type", "entries", "mode")
                        }
                    )
                if batch_mode == "history":
                    if not await enqueue_correlated_event(
                        enqueue_warning_tracker,
                        connection.queue,
                        payload,
                        shutdown_event,
                        "WebSocket log stream history",
                    ):
                        return
                    update_log_queue_metrics(connection, connection.queue.qsize())
                else:
                    await enqueue_log_batch(
                        logger,
                        connection,
                        payload,
                        len(entries),
                        shutdown_event,
                        drop_tracker=drop_tracker,
                    )
                if backoff_sec > 0:
                    await asyncio.sleep(backoff_sec)
            elif event.get("type") == "reconfigured":
                enqueue_event_or_warn(
                    enqueue_warning_tracker,
                    connection.queue,
                    build_log_stream_reconfigured_payload(normalized, subscription_id),
                    "WebSocket log stream reconfigured",
                )
                return
    except _LOG_STREAM_FAILURES as exception:
        if not isinstance(exception, FeatureDisabledError):
            log_exception(
                logger,
                exception,
                message="WebSocket log stream error",
                operation=OPERATION_API_SYSTEM_WEBSOCKET_SYSTEM_EVENTS_LOG_STREAM_FORWARD,
                details={"source_name": normalized},
            )
        public_error = project_public_error(coerce_to_soai_error(exception), trace_id=trace_id)
        await enqueue_websocket_error(
            enqueue_warning_tracker,
            connection.queue,
            trace_id,
            WebSocketEventTypes.LOG_STREAM_ERROR,
            public_error.message,
            code=str(public_error.code),
            details=details,
            shutdown_event=shutdown_event,
        )
    finally:
        await uncancel_then_cleanup(generator.aclose())
        current = connection.log_streams.get(stream_key)
        if current is asyncio.current_task() or (subscription is None and current is None):
            connection.log_streams.pop(stream_key, None)
            if subscription:
                connection.log_stream_subscription_ids.pop(subscription.key, None)
            if stream_key not in connection.log_stream_replacements:
                enqueue_event_or_warn(
                    enqueue_warning_tracker,
                    connection.queue,
                    build_log_stream_closed_payload(resolved_source_name, subscription_id),
                    "WebSocket log stream closed",
                )
