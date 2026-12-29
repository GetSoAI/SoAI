"""SoAI - Plugin package download command handler [backend/plugins/actions/plugin_package_download.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.errors.exception_logging import log_exception
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.events.types_plugins import DownloadPluginPackageCommand
from core.network.urls import redact_url_for_logging
from plugins.action_response import PluginActionResponse
from plugins.actions.progress import (
    create_task_progress_sender,
    send_completion_with_task_for_plugin_manager,
)
from plugins.context_ids import resolve_task_id_from_context
from plugins.protocols_internal.runtime.internal_protocols import (
    PluginManagerRuntimeProtocol,
)
from plugins.state.download_failures import project_plugin_download_failure

__all__ = ("process_plugin_package_download_async",)

OPERATION_PLUGIN_PACKAGE_DOWNLOAD = "plugin_actions.plugin_package_download"


def _is_cancelled_status(status_code: int, error_type: str | None) -> bool:
    if status_code == 499:
        return True
    return isinstance(error_type, str) and error_type.strip().lower() == "cancelled"


async def _send_download_failure(
    manager: PluginManagerRuntimeProtocol,
    command: DownloadPluginPackageCommand,
    task_id: str | None,
    *,
    message: str,
    error_code: int,
    cancelled: bool = False,
    error_type: str = "plugin_download_failed",
) -> None:
    if error_type not in {
        "offline_mode",
        "insufficient_disk_space",
        "file_access_denied",
        "file_operation_failed",
        "file_in_use",
    } and not error_type.startswith("plugin_download_"):
        error_type = f"plugin_download_{error_type}"
    public_error = project_plugin_download_failure(error_type, trace_id=task_id)
    await send_completion_with_task_for_plugin_manager(
        manager,
        command.reply_channel,
        task_id,
        success=False,
        cancelled=cancelled,
        message=public_error.message if not cancelled else message,
        error_code=error_code,
        error_message=public_error.message,
        error_type=error_type,
        public_error=public_error if not cancelled else None,
    )


async def _send_download_response(
    manager: PluginManagerRuntimeProtocol,
    command: DownloadPluginPackageCommand,
    task_id: str | None,
    response: PluginActionResponse,
) -> None:
    if response.success:
        payload = dict(response.payload or {})
        payload["status"] = "completed"
        await send_completion_with_task_for_plugin_manager(
            manager,
            command.reply_channel,
            task_id,
            success=True,
            message=str(payload.get("message") or "Plugin download completed."),
            result=payload,
        )
        try:
            manager.start_initial_reconciliation()
        except HANDLED_RUNTIME_EXCEPTIONS as exception:
            log_exception(
                manager.logger,
                exception,
                message="Downloaded plugin is awaiting reconciliation.",
                operation=OPERATION_PLUGIN_PACKAGE_DOWNLOAD,
                details={"task_id": task_id},
                level="warning",
            )
        return
    await _send_download_failure(
        manager,
        command,
        task_id,
        cancelled=_is_cancelled_status(response.status_code, response.error_type),
        message=response.error_message or "Plugin download failed.",
        error_code=response.status_code,
        error_type=(
            f"plugin_download_{response.extra["download_failure_type"]}"
            if response.extra and isinstance(response.extra.get("download_failure_type"), str)
            else response.error_type or "plugin_download_failed"
        ),
    )


async def process_plugin_package_download_async(
    manager: PluginManagerRuntimeProtocol,
    command: DownloadPluginPackageCommand,
) -> None:
    task_id = resolve_task_id_from_context(command.context)
    registry = manager.dependencies.infrastructure.task_registry
    progress = create_task_progress_sender(
        command.reply_channel,
        task_id,
        registry,
        manager.dependencies.infrastructure.task_helpers.send_task_progress_event,
    )
    try:
        http_client = manager.http_client
        if http_client is None:
            await _send_download_failure(
                manager,
                command,
                task_id,
                message="Plugin downloads are unavailable. Check server diagnostics and retry.",
                error_code=503,
            )
            return
        response = await manager.state.download.download_agent.download_package(
            manager,
            command.url,
            command.context,
            http_client,
            progress=progress,
        )
        if not response.success:
            await _send_download_response(manager, command, task_id, response)
            return
    except asyncio.CancelledError:
        await uncancel_then_cleanup(
            _send_download_failure(
                manager,
                command,
                task_id,
                message="Plugin download was cancelled.",
                error_code=499,
                cancelled=True,
            )
        )
        raise
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        log_exception(
            manager.logger,
            exception,
            message="Plugin package download failed.",
            operation=OPERATION_PLUGIN_PACKAGE_DOWNLOAD,
            details={"url": redact_url_for_logging(command.url), "task_id": task_id},
        )
        await _send_download_failure(
            manager,
            command,
            task_id,
            message="The plugin download could not finish. Check Tasks and server diagnostics before retrying.",
            error_code=500,
        )
        return
    await uncancel_then_cleanup(
        _send_download_response(manager, command, task_id, response),
        retain_resources_until_complete=True,
        propagate_cancellation=True,
    )
