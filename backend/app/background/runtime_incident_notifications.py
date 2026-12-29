"""SoAI - GPU startup and MCP connectivity notification service [backend/app/background/runtime_incident_notifications.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.di.validation import require_dependencies
from core.errors.exception_logging import log_exception
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.events.protocols import EventBusProtocol
from core.events.types_mcp import (
    MCPServerConnectedEvent,
    MCPServerDisconnectedEvent,
    MCPServerReconnectionExhaustedEvent,
    MCPServerRemovedEvent,
)
from core.events.types_system import GPUStartupWarningEvent
from core.logging.trace import get_logger
from core.notifications.protocols_database import DatabaseNotificationsProtocol
from core.notifications.source_alerts import (
    SourceAlert,
    build_gpu_startup_disabled_alert,
    build_mcp_servers_unreachable_alert,
)
from core.runtime.soai_identifiers import create_system_id
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.tasks.progress import await_background_task_shutdown
from core.timing.constants import BACKGROUND_TIMEOUT_SEC

if TYPE_CHECKING:
    from core.events.types_base import Event
    from core.tasks.protocols import (
        TaskCancellationBinderProtocol,
        TaskFinalizerTrackerProtocol,
    )

__all__ = (
    "RuntimeIncidentNotificationService",
    "RuntimeIncidentNotificationServiceDependencies",
)

LOGGER_NAME = "SoAI.app.background.runtime_incident_notifications"
OPERATION = "app.background.runtime_incident_notifications"
SUBSCRIBED_EVENTS: tuple[type[Event], ...] = (
    GPUStartupWarningEvent,
    MCPServerReconnectionExhaustedEvent,
    MCPServerConnectedEvent,
    MCPServerDisconnectedEvent,
    MCPServerRemovedEvent,
)


@dataclass(frozen=True, slots=True)
class RuntimeIncidentNotificationServiceDependencies:
    event_bus: EventBusProtocol
    database_notifications: DatabaseNotificationsProtocol
    cancellation_binder: TaskCancellationBinderProtocol
    finalizer_tracker: TaskFinalizerTrackerProtocol

    def __post_init__(self) -> None:
        require_dependencies(
            owner="RuntimeIncidentNotificationServiceDependencies",
            event_bus=self.event_bus,
            database_notifications=self.database_notifications,
            cancellation_binder=self.cancellation_binder,
            finalizer_tracker=self.finalizer_tracker,
        )


class RuntimeIncidentNotificationService:
    def __init__(self, deps: RuntimeIncidentNotificationServiceDependencies) -> None:
        self._deps = deps
        self._logger = get_logger(LOGGER_NAME)
        self._subscribed = False
        self._unreachable_servers: dict[str, str] = {}
        self._collection_task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        if self._subscribed:
            return
        for event_type in SUBSCRIBED_EVENTS:
            self._deps.event_bus.subscribe(event_type, self._handle_event)
        self._subscribed = True

    async def shutdown(self) -> None:
        if not self._subscribed:
            return
        self._subscribed = False
        for event_type in SUBSCRIBED_EVENTS:
            self._deps.event_bus.unsubscribe(event_type, self._handle_event)
        self._unreachable_servers.clear()
        task, self._collection_task = self._collection_task, None
        await await_background_task_shutdown(
            task,
            logger=self._logger,
            operation=f"{OPERATION}.shutdown",
            message="Runtime incident notification shutdown failed (non-critical).",
        )

    async def _handle_event(self, event: Event) -> None:
        if isinstance(event, GPUStartupWarningEvent):
            await self._deliver(build_gpu_startup_disabled_alert(event.event_id))
        elif isinstance(event, MCPServerReconnectionExhaustedEvent):
            self._unreachable_servers[event.server_id] = event.server_name
            self._collect_unreachable_servers()
        elif isinstance(
            event, MCPServerConnectedEvent | MCPServerDisconnectedEvent | MCPServerRemovedEvent
        ):
            self._unreachable_servers.pop(event.server_id, None)

    def _collect_unreachable_servers(self) -> None:
        if not self._subscribed or self._collection_task is not None:
            return
        self._collection_task = spawn_tracked_task(
            self._deliver_unreachable_servers(),
            name="mcp-unreachable-notification",
            logger=self._logger,
            cancellation_binder=self._deps.cancellation_binder,
            cancellation_id=create_system_id(
                subsystem="runtime_incident_notifications",
                owner="mcp_unreachable",
                include_random_suffix=False,
            ),
            owner="runtime_incident_notifications",
            finalizer_tracker=self._deps.finalizer_tracker,
        )

    async def _deliver_unreachable_servers(self) -> None:
        try:
            while self._unreachable_servers:
                await asyncio.sleep(BACKGROUND_TIMEOUT_SEC)
                servers, self._unreachable_servers = self._unreachable_servers, {}
                if servers:
                    await self._deliver(build_mcp_servers_unreachable_alert(servers))
        finally:
            self._collection_task = None

    async def _deliver(self, alert: SourceAlert) -> None:
        try:
            await self._deps.database_notifications.create_source_alert_if_due(alert)
        except HANDLED_RUNTIME_EXCEPTIONS as exception:
            log_exception(
                self._logger,
                exception,
                message="Failed to create runtime incident notification.",
                operation=OPERATION,
                details={"source": alert.source},
                level="warning",
            )
