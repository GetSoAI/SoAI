"""SoAI - Backup failure notification helpers [backend/app/backup/backup_failure_notifications.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exception_logging import log_exception
from core.errors.exceptions import InsufficientDiskSpaceError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.notifications.source_alerts import build_backup_overdue_alert
from core.notifications.system_admin_alerts import (
    DEFAULT_ADMIN_ALERT_COOLDOWN_SECONDS,
    create_backup_failure_admin_alert,
    create_low_disk_space_admin_alert,
)
from core.timing.epoch import epoch_ms

if TYPE_CHECKING:
    from app.backup.internal_protocols import BackupRuntimeDependenciesProtocol
    from core.logging.protocols import LoggerProtocol

__all__ = (
    "BACKUP_CREATION_ALERT_LABEL",
    "SCHEDULED_BACKUP_ALERT_LABEL",
    "notify_backup_failure_noncritical",
    "notify_backup_low_disk_noncritical",
    "notify_backup_overdue_noncritical",
)

BACKUP_CREATION_ALERT_LABEL = "Backup creation"
SCHEDULED_BACKUP_ALERT_LABEL = "Scheduled backup"
SCHEDULED_BACKUP_ALERT_COOLDOWN_SECONDS = 86_400
MINIMUM_OVERDUE_MS = 172_800_000
OPERATION_BACKUP_FAILURE_NOTIFICATION = "app.backup.failure_notifications.backup_failure"
OPERATION_LOW_DISK_NOTIFICATION = "app.backup.failure_notifications.low_disk"
OPERATION_OVERDUE_NOTIFICATION = "app.backup.failure_notifications.overdue"


def _alert_cooldown_seconds(operation_label: str) -> int:
    return (
        SCHEDULED_BACKUP_ALERT_COOLDOWN_SECONDS
        if operation_label == SCHEDULED_BACKUP_ALERT_LABEL
        else DEFAULT_ADMIN_ALERT_COOLDOWN_SECONDS
    )


async def notify_backup_failure_noncritical(
    *,
    runtime_dependencies: BackupRuntimeDependenciesProtocol,
    operation_label: str,
    task_id: str | None = None,
    log: LoggerProtocol,
) -> None:
    try:
        await create_backup_failure_admin_alert(
            runtime_dependencies.database_notifications,
            operation_label=operation_label,
            cooldown_seconds=_alert_cooldown_seconds(operation_label),
        )
    except RECOVERABLE_EXCEPTIONS as exception:
        log_exception(
            log,
            exception,
            message="Failed to create backup failure notification.",
            operation=OPERATION_BACKUP_FAILURE_NOTIFICATION,
            details=(
                {"operation_label": operation_label, "task_id": task_id}
                if task_id is not None
                else {"operation_label": operation_label}
            ),
            level="warning",
        )


async def notify_backup_low_disk_noncritical(
    *,
    runtime_dependencies: BackupRuntimeDependenciesProtocol,
    exception: InsufficientDiskSpaceError,
    operation_label: str,
    task_id: str,
    log: LoggerProtocol,
) -> None:
    try:
        await create_low_disk_space_admin_alert(
            runtime_dependencies.database_notifications,
            exception=exception,
            operation_label=operation_label,
            cooldown_seconds=_alert_cooldown_seconds(operation_label),
        )
    except RECOVERABLE_EXCEPTIONS as notify_exception:
        log_exception(
            log,
            notify_exception,
            message="Failed to create low disk space notification.",
            operation=OPERATION_LOW_DISK_NOTIFICATION,
            details={"task_id": task_id, "operation_label": operation_label},
            level="warning",
        )


async def notify_backup_overdue_noncritical(
    *,
    runtime_dependencies: BackupRuntimeDependenciesProtocol,
    last_success_at_ms: int | None,
    interval_ms: int,
    log: LoggerProtocol,
) -> None:
    if last_success_at_ms is None or epoch_ms() - last_success_at_ms <= max(
        2 * interval_ms, MINIMUM_OVERDUE_MS
    ):
        return
    try:
        await runtime_dependencies.database_notifications.create_source_alert_if_due(
            build_backup_overdue_alert(last_success_at_ms)
        )
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        log_exception(
            log,
            exception,
            message="Failed to create overdue backup notification.",
            operation=OPERATION_OVERDUE_NOTIFICATION,
            level="warning",
        )
