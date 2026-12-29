"""SoAI - Reconcile backend installations after host startup [backend/plugins/manager/startup_install_recovery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio

from core.concurrency.shutdown_waits import wait_for_shutdown_or_schedule_change
from core.errors.exception_logging import log_exception
from core.errors.exceptions import StateError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.plugins.backend_install_reboot import INSTALL_RECOVERY_REQUIRED, BackendInstallReboot
from core.system.host_boot import read_host_boot
from core.timing.retry_backoff import compute_exponential_backoff_seconds
from plugins.lifecycle_advisory_lock import plugin_lifecycle_advisory_lock
from plugins.manager.backend_update_identity import capture_backend_update_identity
from plugins.manager.load_serialization import serialized_plugin_load_scope
from plugins.manager.windows_guest import (
    GuestPlatformPendingError,
    verify_windows_guest_platform,
)
from plugins.protocols_internal.runtime.internal_protocols import PluginManagerRuntimeProtocol

__all__ = ("recover_suspended_backend_installs",)

OPERATION = "plugins.manager.startup_install_recovery"
_MAX_PREREQUISITE_CHECKS = 3


async def _recover_install(
    manager: PluginManagerRuntimeProtocol, task_id: str, checkpoint: BackendInstallReboot
) -> None:
    infrastructure = manager.dependencies.infrastructure
    database = infrastructure.task_registry.database_tasks
    plugin_name = checkpoint.identity.plugin_name
    async with (
        plugin_lifecycle_advisory_lock(manager, plugin_name),
        serialized_plugin_load_scope(manager, plugin_name),
        infrastructure.config_manager.plugin_config_mutation_scope(
            plugin_name, operation=OPERATION
        ),
    ):
        identity = await capture_backend_update_identity(
            manager, plugin_name, require_loaded_hash=False
        )
        if checkpoint.identity != identity:
            raise StateError("Suspended installation package or configuration changed.")
        if checkpoint.guest_variant is not None:
            await verify_windows_guest_platform(plugin_name)
        if infrastructure.lifecycle.shutdown_event.is_set():
            return
        released = await database.wake_backend_install(task_id, checkpoint)
    if released:
        await infrastructure.task_registry.get(task_id, force_refresh=True)
        manager.logger.info(
            "Backend installation released after host reboot (task_id=%s).", task_id
        )


async def recover_suspended_backend_installs(manager: PluginManagerRuntimeProtocol) -> None:
    infrastructure = manager.dependencies.infrastructure
    database = infrastructure.task_registry.database_tasks
    after_task_id = ""
    while candidates := await database.query_suspended_backend_installs(after_task_id):
        for task_id, plugin_name, claim_fence in candidates:
            if infrastructure.lifecycle.shutdown_event.is_set():
                return
            checkpoint = None
            try:
                for attempt in range(_MAX_PREREQUISITE_CHECKS):
                    try:
                        checkpoint = await database.get_suspended_backend_install(
                            task_id, claim_fence=claim_fence, plugin_name=plugin_name
                        )
                        if checkpoint is None:
                            raise StateError(
                                "Suspended installation ownership could not be verified."
                            )
                        if checkpoint.host_boot == await asyncio.to_thread(read_host_boot):
                            break
                        await _recover_install(manager, task_id, checkpoint)
                        break
                    except GuestPlatformPendingError:
                        if attempt + 1 == _MAX_PREREQUISITE_CHECKS:
                            raise
                        delay = compute_exponential_backoff_seconds(
                            attempt, base_seconds=2.0, maximum_seconds=5.0, jitter_ratio=0.1
                        )
                        if (
                            await wait_for_shutdown_or_schedule_change(
                                infrastructure.lifecycle.shutdown_event, None, delay
                            )
                            == "shutdown"
                        ):
                            return
            except HANDLED_RUNTIME_EXCEPTIONS as exception:
                log_exception(
                    manager.logger,
                    exception,
                    message=INSTALL_RECOVERY_REQUIRED,
                    operation=OPERATION,
                    details={"task_id": task_id},
                    level="warning",
                )
                if checkpoint is not None and not infrastructure.lifecycle.shutdown_event.is_set():
                    try:
                        if await database.mark_backend_install_recovery_required(
                            task_id, checkpoint
                        ):
                            await infrastructure.task_registry.get(task_id, force_refresh=True)
                    except HANDLED_RUNTIME_EXCEPTIONS as update_error:
                        log_exception(
                            manager.logger,
                            update_error,
                            message="Backend installation recovery status could not be updated.",
                            operation=OPERATION,
                            details={"task_id": task_id},
                            level="warning",
                        )
        after_task_id = candidates[-1][0]
