"""SoAI - Shared system restart-required signal emitter [backend/app/system_restart_requester.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

from core.di.validation import require_dependencies
from core.errors.exception_logging import log_exception
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.events.protocols import EventBusProtocol
from core.events.types_system import SystemRestartRequiredEvent
from core.logging.protocols import LoggerProtocol
from core.state.protocols import RestartStateManagerProtocol

__all__ = (
    "SystemRestartRequester",
    "SystemRestartRequesterDependencies",
)

OPERATION_SYSTEM_RESTART_REQUESTER_PUBLISH = "app.system_restart_requester.publish_restart_required"


@dataclass(frozen=True, slots=True)
class SystemRestartRequesterDependencies:
    restart_state_manager: RestartStateManagerProtocol
    event_bus: EventBusProtocol
    system_restart_required_event: type[SystemRestartRequiredEvent]
    logger: LoggerProtocol

    def __post_init__(self) -> None:
        require_dependencies(
            owner="SystemRestartRequesterDependencies",
            event_bus=self.event_bus,
            logger=self.logger,
            restart_state_manager=self.restart_state_manager,
            system_restart_required_event=self.system_restart_required_event,
        )


class SystemRestartRequester:
    __slots__ = ("_deps",)

    def __init__(self, deps: SystemRestartRequesterDependencies) -> None:
        self._deps = deps

    async def require_restart(
        self, reason: str, source: str = "unknown", *, host_reboot: bool = False
    ) -> None:
        normalized_reason = (reason or "Restart required").strip()
        normalized_source = (source or "unknown").strip()
        restart_state_manager = self._deps.restart_state_manager
        await restart_state_manager.require_restart(
            normalized_reason, normalized_source, host_reboot=host_reboot
        )
        await self._publish(normalized_reason, normalized_source)

    async def set_backend_reboot_required(self, required: bool) -> None:
        if await self._deps.restart_state_manager.set_backend_reboot_required(required):
            await self._publish("Backend installation", "plugins")

    async def _publish(self, normalized_reason: str, normalized_source: str) -> None:
        restart_state_manager = self._deps.restart_state_manager
        target = restart_state_manager.effective_target()
        connection_transition = restart_state_manager.get_connection_transition()
        try:
            await self._deps.event_bus.publish(
                self._deps.system_restart_required_event(
                    reason=normalized_reason,
                    required=target is not None,
                    effective_target=target,
                    changed_path=normalized_source,
                    connection_transition=(
                        None
                        if connection_transition is None
                        else connection_transition.to_public_payload()
                    ),
                ),
            )
        except RECOVERABLE_EXCEPTIONS as exception:
            log_exception(
                self._deps.logger,
                exception,
                message="Failed to publish SystemRestartRequiredEvent",
                operation=OPERATION_SYSTEM_RESTART_REQUESTER_PUBLISH,
                details={"source": normalized_source},
            )
