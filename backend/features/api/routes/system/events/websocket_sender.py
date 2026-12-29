"""SoAI - WebSocket sender loop for system events channel [backend/features/api/routes/system/events/websocket_sender.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from fastapi import WebSocket

from core.concurrency.queue_race import (
    QueueRaceOutcome,
    race_queue_operation_against_signals,
)
from core.errors.exception_logging import log_exception
from core.errors.exceptions import StateError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.events.types_chat_libraries import StudioPresetLibraryChangedEvent
from core.events.types_tasks import StudioCreationsChangedEvent, TaskCreatedEvent
from core.logging.trace import get_logger
from core.serialization.json import normalize_for_json
from core.system_api.websocket_payloads import build_websocket_event_payload
from core.tasks.metadata_json import serialize_task_payload
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC
from features.api.routes.system.events.internal_protocols import (
    WEBSOCKET_PROTOCOL_VERSION,
    WebSocketEventTypes,
)
from features.api.routes.system.events.people_chat import authorize_delivery
from features.api.routes.system.events.snapshots.error_events import (
    build_snapshot_permission_error,
)
from features.api.routes.system.events.websocket_permission_refresh import (
    refresh_websocket_event_subscriptions,
)
from features.api.routes.system.events.websocket_permission_rules import (
    STUDIO_WEBSOCKET_READ_ACTIONS,
)
from features.api.routes.system.events.websocket_resource_registry import RESOURCE_STUDIO_PRESETS
from features.api.routes.system.events.websocket_session_validation import (
    validate_websocket_session,
)
from features.api.routes.system.events.websocket_transport_lifecycle import (
    WEBSOCKET_TERMINAL_LIFECYCLE_EXCEPTIONS,
)
from features.api.streaming.websocket import websocket_actions_allow

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from features.api.streaming.websocket import WebsocketConnection

__all__ = ("run_websocket_sender",)

LOGGER_NAME = "SoAI.features.api.websocket_sender"
OPERATION = "api_system.websocket.system_events.sender"
_STUDIO_EVENT_TYPES = (
    StudioCreationsChangedEvent.__name__,
    StudioPresetLibraryChangedEvent.__name__,
)


async def run_websocket_sender(
    *,
    websocket: WebSocket,
    connection: WebsocketConnection,
    shutdown_event: asyncio.Event,
    terminal_runtime_id: str | None = None,
) -> None:
    initialization_pending = True
    terminal_error = connection.terminal_error
    while not shutdown_event.is_set():
        retrieved_from_queue = False
        try:
            terminal_payload = terminal_error.payload if terminal_error.requested.is_set() else None
            event_data: JSONDict
            if initialization_pending and terminal_payload is None:
                initialization_pending = False
                event_data = build_websocket_event_payload(
                    WebSocketEventTypes.TERMINAL_RUNTIME,
                    {"runtime_id": terminal_runtime_id},
                )
            else:
                wait_result = await race_queue_operation_against_signals(
                    connection.queue.get(),
                    (shutdown_event, terminal_error.requested),
                    timeout_seconds=INTERACTIVE_TIMEOUT_SEC,
                )
                retrieved_from_queue = wait_result.outcome is QueueRaceOutcome.OPERATION_COMPLETED
                if shutdown_event.is_set():
                    break
                terminal_payload = (
                    terminal_error.payload if terminal_error.requested.is_set() else None
                )
                event_data = (
                    terminal_payload
                    if terminal_payload is not None
                    else (
                        wait_result.value
                        if wait_result.value is not None
                        else build_websocket_event_payload(WebSocketEventTypes.PING)
                    )
                )
            if not await validate_websocket_session(connection, force=False):
                shutdown_event.set()
                break
            studio_snapshot = (
                event_data.get("type") == WebSocketEventTypes.SNAPSHOT_RESPONSE
                and event_data.get("resource") == RESOURCE_STUDIO_PRESETS
            )
            if studio_snapshot or event_data.get("type") in _STUDIO_EVENT_TYPES:
                await refresh_websocket_event_subscriptions(
                    event_bus=connection.api_context.dependencies.event_bus,
                    connection=connection,
                    event_handler=connection.event_handler,
                    force=False,
                )
                if not websocket_actions_allow(
                    connection.granted_actions, STUDIO_WEBSOCKET_READ_ACTIONS
                ):
                    if not studio_snapshot:
                        continue
                    snapshot_id = event_data.get("snapshot_id")
                    if not isinstance(snapshot_id, str) or not snapshot_id:
                        raise StateError("A queued Studio snapshot has no correlation identity.")
                    event_data = build_snapshot_permission_error(
                        RESOURCE_STUDIO_PRESETS, snapshot_id, connection.trace_id
                    )
            if shutdown_event.is_set():
                break
            admitted = await authorize_delivery(connection, event_data)
            if connection.close_code in (4001, 4003):
                shutdown_event.set()
                break
            if admitted is None or shutdown_event.is_set():
                continue
            event_data = admitted
            if "protocol_version" not in event_data:
                event_data["protocol_version"] = WEBSOCKET_PROTOCOL_VERSION
            normalized_payload = normalize_for_json(event_data)
            async with asyncio.timeout(INTERACTIVE_TIMEOUT_SEC):
                if event_data.get("type") == TaskCreatedEvent.__name__ or (
                    event_data.get("type") == WebSocketEventTypes.SNAPSHOT_RESPONSE
                    and event_data.get("resource") in ("tasks.active", "tasks.by_id")
                ):
                    await websocket.send_text(serialize_task_payload(normalized_payload))
                else:
                    await websocket.send_json(normalized_payload)
            if terminal_payload is not None:
                terminal_error.delivered.set()
                shutdown_event.set()
                return
        except RECOVERABLE_EXCEPTIONS as exception:
            log_exception(
                get_logger(LOGGER_NAME),
                exception,
                message="WebSocket sender task error.",
                operation=OPERATION,
                details={"username": connection.user.get("username", "unknown")},
                level="warning",
            )
            shutdown_event.set()
            break
        except WEBSOCKET_TERMINAL_LIFECYCLE_EXCEPTIONS:
            shutdown_event.set()
            return
        finally:
            if retrieved_from_queue:
                try:
                    connection.queue.task_done()
                except ValueError:
                    get_logger(LOGGER_NAME).trace(
                        "task_done called on empty websocket queue (cleanup race).",
                    )
