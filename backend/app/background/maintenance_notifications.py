"""SoAI - Certificate and software update notification service [backend/app/background/maintenance_notifications.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.config.protocols import ConfigProtocol
from core.di.validation import require_dependencies
from core.errors.exception_logging import log_handled_exception
from core.errors.http_recoverable import HTTP_RECOVERABLE_EXCEPTIONS
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.logging.trace import get_logger
from core.notifications.protocols_database import DatabaseNotificationsProtocol
from core.notifications.source_alerts import build_soai_update_alert, build_tls_certificate_alert
from core.plugins.protocols_database import DatabasePluginsProtocol
from core.runtime.network_policy import is_offline_mode_enabled
from core.runtime.protocols import RuntimeFlagsViewProtocol, RuntimeStateStoreProtocol
from core.runtime.soai_identifiers import create_system_id
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.tasks.progress import await_background_task_shutdown
from core.timing.durations import days_to_ms
from core.timing.epoch import epoch_ms
from core.timing.retry_backoff import compute_exponential_backoff_seconds
from core.validation.integers import is_non_negative_strict_int
from core.validation.requirements import require_str
from features.api.middleware.tls import read_configured_certificate_expiry

if TYPE_CHECKING:
    from core.tasks.protocols import (
        TaskCancellationBinderProtocol,
        TaskFinalizerTrackerProtocol,
    )
    from core.types.json import JSONDict

__all__ = (
    "MaintenanceNotificationService",
    "MaintenanceNotificationServiceDependencies",
)

LOGGER_NAME = "SoAI.app.background.maintenance_notifications"
OPERATION = "app.background.maintenance_notifications"
FIRST_CHECK_SECONDS = 600
CHECK_INTERVAL_SECONDS = 86_400
SCHEDULE_JITTER_RATIO = 0.1
UPDATE_CHECK_INTERVAL_DAYS = 7
LAST_UPDATE_CHECK_SETTING_KEY = "software_update.last_automatic_check_at_ms"
CERTIFICATE_THRESHOLD_DAYS = (1, 7, 30)


@dataclass(frozen=True, slots=True)
class MaintenanceNotificationServiceDependencies:
    config: ConfigProtocol
    runtime_state: RuntimeStateStoreProtocol
    runtime_flags: RuntimeFlagsViewProtocol
    database_notifications: DatabaseNotificationsProtocol
    database_plugins: DatabasePluginsProtocol
    check_for_app_update: Callable[[], Awaitable[JSONDict]]
    cancellation_binder: TaskCancellationBinderProtocol
    finalizer_tracker: TaskFinalizerTrackerProtocol

    def __post_init__(self) -> None:
        require_dependencies(
            owner="MaintenanceNotificationServiceDependencies",
            config=self.config,
            runtime_state=self.runtime_state,
            runtime_flags=self.runtime_flags,
            database_notifications=self.database_notifications,
            database_plugins=self.database_plugins,
            check_for_app_update=self.check_for_app_update,
            cancellation_binder=self.cancellation_binder,
            finalizer_tracker=self.finalizer_tracker,
        )


class MaintenanceNotificationService:
    def __init__(self, deps: MaintenanceNotificationServiceDependencies) -> None:
        self._deps = deps
        self._logger = get_logger(LOGGER_NAME)
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._task = spawn_tracked_task(
            self._run(),
            name="maintenance-notifications",
            logger=self._logger,
            cancellation_binder=self._deps.cancellation_binder,
            cancellation_id=create_system_id(
                subsystem="maintenance_notifications",
                owner="daily_checks",
                include_random_suffix=False,
            ),
            owner="maintenance_notifications",
            finalizer_tracker=self._deps.finalizer_tracker,
        )

    async def shutdown(self) -> None:
        task, self._task = self._task, None
        await await_background_task_shutdown(
            task,
            logger=self._logger,
            operation=f"{OPERATION}.shutdown",
            message="Maintenance notification shutdown failed (non-critical).",
        )

    async def _run(self) -> None:
        await self._deps.runtime_state.startup_ready_event.wait()
        interval_seconds = FIRST_CHECK_SECONDS
        while True:
            delay_seconds = compute_exponential_backoff_seconds(
                0,
                base_seconds=interval_seconds,
                maximum_seconds=interval_seconds * (1 + SCHEDULE_JITTER_RATIO),
                jitter_ratio=SCHEDULE_JITTER_RATIO,
            )
            try:
                async with asyncio.timeout(delay_seconds):
                    await self._deps.runtime_state.shutdown_event.wait()
                return
            except TimeoutError:
                interval_seconds = CHECK_INTERVAL_SECONDS
            if self._deps.runtime_state.repair_plane:
                continue
            for check in (self._check_certificate, self._check_software_update):
                try:
                    await check()
                except (*HANDLED_RUNTIME_EXCEPTIONS, *HTTP_RECOVERABLE_EXCEPTIONS) as exception:
                    log_handled_exception(
                        self._logger,
                        exception,
                        message="Maintenance notification check failed; it will run again tomorrow.",
                        operation=OPERATION,
                        level="warning",
                    )

    async def _check_certificate(self) -> None:
        certificate = await asyncio.to_thread(read_configured_certificate_expiry, self._deps.config)
        if certificate is None:
            return
        remaining_ms = certificate.expires_at_ms - epoch_ms()
        threshold_days = next(
            (days for days in CERTIFICATE_THRESHOLD_DAYS if remaining_ms <= days_to_ms(days)), None
        )
        if threshold_days is not None:
            await self._deps.database_notifications.create_source_alert_if_due(
                build_tls_certificate_alert(
                    fingerprint=certificate.fingerprint,
                    expires_at_ms=certificate.expires_at_ms,
                    threshold_days=threshold_days,
                )
            )

    async def _check_software_update(self) -> None:
        if not self._deps.config.get_bool("SYSTEM.UPDATER.AUTO_CHECK") or is_offline_mode_enabled(
            self._deps.runtime_flags
        ):
            return
        checked_at_ms = epoch_ms()
        last_checked_at_ms = await self._deps.database_plugins.get_system_setting(
            LAST_UPDATE_CHECK_SETTING_KEY
        )
        if is_non_negative_strict_int(last_checked_at_ms) and (
            0 <= checked_at_ms - last_checked_at_ms < days_to_ms(UPDATE_CHECK_INTERVAL_DAYS)
        ):
            return
        status = await self._deps.check_for_app_update()
        if "latest_version" not in status:
            return
        if status.get("update_available") is True:
            await self._deps.database_notifications.create_source_alert_if_due(
                build_soai_update_alert(
                    require_str(status.get("latest_version"), field="latest_version")
                )
            )
        await self._deps.database_plugins.set_system_setting(
            LAST_UPDATE_CHECK_SETTING_KEY, checked_at_ms
        )
