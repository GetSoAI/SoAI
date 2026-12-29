"""SoAI - Plugin worker runtime retirement [backend/plugins/worker/runtime_retirement.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from contextlib import nullcontext

from core.concurrency.cancellation import TaskCancelledError
from core.errors.exception_logging import log_exception
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.logging.trace import get_logger
from core.state.state_names import ORCH_STATE_STOPPED, ORCH_STATE_STOPPING
from plugins.protocols_internal.runtime.internal_protocols import (
    PluginManagerRuntimeProtocol,
    PluginWorkerControllerProtocol,
)
from plugins.state.transition_publication import transition_plugin_state_and_wait
from plugins.worker.controller_faults import mark_worker_crashed
from plugins.worker.runtime_registry import (
    PluginWorkerRuntime,
)

__all__ = ("retire_failed_worker_runtime",)

LOGGER_NAME = "SoAI.plugins.worker.runtime_retirement"
OPERATION_MARK_POLICY_FAILED_WORKER = "plugins.worker.runtime_retirement.mark_failed_worker"


async def retire_failed_worker_runtime(
    primary_exception: Exception,
    *,
    manager: PluginManagerRuntimeProtocol,
    worker_controller: PluginWorkerControllerProtocol,
    runtime: PluginWorkerRuntime,
) -> None:
    plugin_name = runtime.proxy.plugin_name
    process = runtime.worker.process
    expected_cancellation = isinstance(primary_exception, TaskCancelledError)
    lock_scope = (
        manager.dependencies.infrastructure.lifecycle.plugin_lock_scope(plugin_name)
        if expected_cancellation
        else nullcontext()
    )
    async with lock_scope:
        outcomes = await asyncio.gather(
            worker_controller.stop_plugin(plugin_name, expected_instance=runtime.proxy),
            return_exceptions=True,
        )
        cleanup_exception = outcomes[0]
        if isinstance(cleanup_exception, BaseException) and not isinstance(
            cleanup_exception, Exception
        ):
            raise cleanup_exception
        async with manager.state.locks.load_lock:
            catalog = manager.state.catalog
            is_current = catalog.loaded_plugin_instances.get(plugin_name) is runtime.proxy
            if isinstance(cleanup_exception, Exception) and (
                is_current or runtime.image_native_stopped is None
            ):
                primary_exception.add_note(
                    f"Failed worker cleanup also failed: {cleanup_exception}"
                )
            if not is_current:
                return
            catalog.loaded_plugin_instances.pop(plugin_name)
            catalog.loaded_plugin_surfaces.pop(plugin_name, None)
        if expected_cancellation and cleanup_exception is None:
            await transition_plugin_state_and_wait(
                manager, plugin_name, ORCH_STATE_STOPPING, "Cancelled image runtime stopped."
            )
            await transition_plugin_state_and_wait(
                manager, plugin_name, ORCH_STATE_STOPPED, "Cancelled image runtime settled."
            )
            return
        returncode = process.returncode if process is not None else None
        try:
            await mark_worker_crashed(
                manager,
                plugin_name=plugin_name,
                returncode=returncode,
                expected_instance=runtime.proxy,
            )
        except RECOVERABLE_EXCEPTIONS as exception:
            log_exception(
                get_logger(LOGGER_NAME),
                exception,
                message="Failed to mark retired plugin worker unavailable.",
                operation=OPERATION_MARK_POLICY_FAILED_WORKER,
                details={"worker_id": runtime.worker_id, "plugin_name": plugin_name},
                level="error",
            )
            return
