"""SoAI - Parent-side plugin worker lifecycle controller [backend/plugins/worker/controller.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from functools import partial
from sys import exception

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.errors.exception_logging import log_exception
from core.errors.exceptions import ProcessError, StateError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.files.locking import async_guarded_file_lock
from core.logging.trace import get_logger
from core.plugins.protocols_instance import PluginInstanceProtocol
from core.runtime.backend_process_tracking import cleanup_backend_process_identities
from core.runtime.protocols import RuntimeFlagsViewProtocol
from core.studio.runtime_ownership import ImageRuntimeOwnership
from core.types.json import JSONDict
from plugins.load_cleanup import preserve_plugin_load_failure
from plugins.package_leases import remove_plugin_package_lease
from plugins.package_paths import get_plugin_package_cache_lock_target
from plugins.protocols_internal.runtime.internal_protocols import (
    PluginManagerRuntimeProtocol,
)
from plugins.worker.exit_watcher import PluginWorkerExitWatcher
from plugins.worker.host_router import PluginWorkerHostRouter
from plugins.worker.image_runtime_retirement import (
    capture_image_backend_identities,
    confirm_image_backend_retained,
    stop_image_backend,
)
from plugins.worker.ipc_server_factory import build_plugin_worker_ipc_server
from plugins.worker.load_execution import load_plugin_worker
from plugins.worker.load_result import PluginWorkerLoadResult
from plugins.worker.runtime_registry import (
    PluginWorkerAcquisition,
    PluginWorkerRuntime,
    PluginWorkerRuntimeRegistry,
    PluginWorkerRuntimeRegistryDependencies,
)
from plugins.worker.runtime_retirement import (
    retire_failed_worker_runtime,
)

__all__ = (
    "PluginWorkerController",
    "PluginWorkerRuntime",
)

LOGGER_NAME = "SoAI.plugins.worker.controller"
OPERATION_WORKER_UPDATE_RUNTIME_FLAGS = "plugins.worker.controller.update_runtime_flags"
PLUGIN_WORKER_FAILURE_EXCEPTIONS: tuple[type[Exception], ...] = (
    *RECOVERABLE_EXCEPTIONS,
    ProcessError,
)


class PluginWorkerController:
    def __init__(self, manager: PluginManagerRuntimeProtocol) -> None:
        self._manager = manager
        self._registry = PluginWorkerRuntimeRegistry(
            PluginWorkerRuntimeRegistryDependencies(
                runtime_lock=asyncio.Lock(),
                workers={},
                worker_id_to_plugin_name={},
                pending_worker_resources={},
                next_worker_id=1,
            ),
        )
        self._host_router = PluginWorkerHostRouter(
            manager,
            resolve_plugin_name_for_worker=self._registry.resolve_plugin_name_for_worker,
        )
        self._server = build_plugin_worker_ipc_server(
            encoding_pool=manager.dependencies.infrastructure.ipc_encoding_pool,
            config=manager.dependencies.core.config,
            host_request_handler=self._host_router.handle_request,
        )
        self._exit_watcher = PluginWorkerExitWatcher(
            manager=self._manager,
            registry=self._registry,
            server=self._server,
            release_worker_reservations=self._host_router.release_worker_reservations,
        )

    async def start(self) -> None:
        await self._server.start()

    async def shutdown(self) -> None:
        plugin_names = await self._registry.snapshot_plugin_names_for_shutdown()
        stop_operations = [self.stop_plugin(plugin_name) for plugin_name in plugin_names]
        outcomes = await uncancel_then_cleanup(
            asyncio.gather(*stop_operations, return_exceptions=True)
        )
        for outcome in outcomes:
            if isinstance(outcome, BaseException):
                raise outcome
        await self._exit_watcher.cancel_all()
        await self._server.shutdown()

    async def stop_plugin(
        self,
        plugin_name: str,
        *,
        expected_instance: PluginInstanceProtocol | None = None,
        expected_worker_id: int | None = None,
    ) -> None:
        tasks = await self._registry.begin_stop(
            plugin_name,
            expected_instance=expected_instance,
            expected_worker_id=expected_worker_id,
            stop_operation=self._stop_runtime,
            finalizer_tracker=self._manager.dependencies.infrastructure.lifecycle.finalizer_tracker,
            cancellation_binder=self._manager.dependencies.infrastructure.lifecycle.cancellation_binder,
        )
        outcomes = await uncancel_then_cleanup(asyncio.gather(*tasks, return_exceptions=True))
        for outcome in outcomes:
            if isinstance(outcome, BaseException):
                raise outcome

    async def acquire_image_runtime_ownership(
        self,
        plugin_name: str,
        *,
        expected_instance: PluginInstanceProtocol,
        expected_worker_generation: int,
    ) -> ImageRuntimeOwnership:
        async with self._manager.dependencies.infrastructure.lifecycle.plugin_lock_scope(
            plugin_name
        ):
            await self._registry.require_image_runtime(
                plugin_name,
                expected_instance=expected_instance,
                expected_worker_generation=expected_worker_generation,
            )
            identities = await capture_image_backend_identities(
                expected_instance, self._manager.dependencies.databases.plugins
            )
            runtime = await self._registry.require_image_runtime(
                plugin_name,
                expected_instance=expected_instance,
                expected_worker_generation=expected_worker_generation,
            )
            runtime.image_backend_identities = identities
            if runtime.image_native_stopped is None:
                runtime.image_native_stopped = asyncio.Event()
        return ImageRuntimeOwnership(
            runtime.worker_id,
            partial(
                retire_failed_worker_runtime,
                manager=self._manager,
                worker_controller=self,
                runtime=runtime,
            ),
            runtime.image_native_stopped,
            runtime.proxy.validate_image_request_size,
            partial(self._confirm_image_runtime_retained, plugin_name, runtime),
        )

    async def _confirm_image_runtime_retained(
        self, plugin_name: str, runtime: PluginWorkerRuntime
    ) -> bool:
        try:
            await self._registry.require_image_runtime(
                plugin_name,
                expected_instance=runtime.proxy,
                expected_worker_generation=runtime.worker_id,
            )
        except StateError:
            return False
        return await confirm_image_backend_retained(runtime.proxy, runtime.image_backend_identities)

    async def _stop_runtime(
        self, plugin_name: str, runtime: PluginWorkerRuntime | PluginWorkerAcquisition
    ) -> None:
        stopped = False
        try:
            if (
                isinstance(runtime, PluginWorkerAcquisition)
                and runtime.acquisition_task is not None
            ):
                self._registry.record_cleanup_stage(runtime.worker_id, "acquisition_cancellation")
                if not runtime.acquisition_task.done():
                    runtime.acquisition_task.cancel()
                await uncancel_then_cleanup(
                    asyncio.gather(runtime.acquisition_task, return_exceptions=True)
                )
            if (
                isinstance(runtime, PluginWorkerRuntime)
                and runtime.image_native_stopped is not None
                and not runtime.image_backend_stopped
                and runtime.worker.process is not None
                and runtime.worker.process.returncode is None
            ):
                self._registry.record_cleanup_stage(runtime.worker_id, "image_backend_stop")
                runtime.image_backend_stopped = await stop_image_backend(runtime.proxy)
            self._registry.record_cleanup_stage(runtime.worker_id, "worker_termination")
            await runtime.worker.terminate(operation="plugins.worker.stop_plugin")
            self._registry.record_cleanup_stage(runtime.worker_id, "ipc_disconnection")
            await self._server.disconnect_worker(runtime.worker_id)
            await self._server.forget_worker_secret(runtime.worker_id)
            if not runtime.native_stopped.is_set():
                self._registry.record_cleanup_stage(runtime.worker_id, "exit_watcher_cancellation")
                await self._exit_watcher.cancel(runtime.worker_id)
                runtime.native_stopped.set()
            if (
                isinstance(runtime, PluginWorkerRuntime)
                and runtime.image_native_stopped is not None
            ):
                if not runtime.image_backend_stopped and runtime.image_backend_identities:
                    self._registry.record_cleanup_stage(runtime.worker_id, "image_backend_stop")
                    cleanup = await cleanup_backend_process_identities(
                        runtime.image_backend_identities,
                        plugin_name=plugin_name,
                        logger=get_logger(LOGGER_NAME),
                    )
                    runtime.image_backend_stopped = cleanup.succeeded
                    runtime.image_backend_identities = cleanup.failed
                if not runtime.image_backend_stopped:
                    raise ProcessError("Qualified image backend termination is unresolved.")
                runtime.image_native_stopped.set()
            self._host_router.release_worker_reservations(runtime.worker_id)
            self._registry.record_cleanup_stage(runtime.worker_id, "package_lease_removal")
            try:
                if runtime.package_lease_path is not None:
                    remove_plugin_package_lease(runtime.package_lease_path)
            except OSError as lease_exception:
                raise StateError(
                    "Plugin worker terminated but its package cache lease could not be removed.",
                    operation="plugins.worker.stop_plugin.remove_package_lease",
                    details={
                        "plugin_name": plugin_name,
                        "worker_id": runtime.worker_id,
                        "lease_path": runtime.package_lease_path,
                    },
                ) from lease_exception
            await self._registry.finalize_stop(plugin_name, runtime)
            stopped = True
        finally:
            if not stopped:
                await uncancel_then_cleanup(
                    self._registry.retain_worker_resource(plugin_name=plugin_name, runtime=runtime)
                )

    def describe_worker_ownership(self, plugin_name: str) -> JSONDict:
        return self._registry.describe_worker_ownership(plugin_name)

    async def delete_plugin_environment(self, plugin_name: str) -> None:
        await self.stop_plugin(plugin_name)
        await self._manager.dependencies.infrastructure.environment_manager.delete_environment(
            plugin_name
        )

    async def update_runtime_flags(self, runtime_flags: RuntimeFlagsViewProtocol) -> None:
        runtimes = await self._registry.snapshot_loaded_runtimes()
        first_exception: Exception | None = None
        for runtime in runtimes:
            try:
                await runtime.proxy.update_runtime_flags(runtime_flags)
            except PLUGIN_WORKER_FAILURE_EXCEPTIONS as policy_exception:
                if first_exception is None:
                    first_exception = policy_exception
                log_exception(
                    get_logger(LOGGER_NAME),
                    policy_exception,
                    message="Failed to update plugin worker runtime flags.",
                    operation=OPERATION_WORKER_UPDATE_RUNTIME_FLAGS,
                    details={
                        "plugin_name": runtime.proxy.plugin_name,
                        "worker_id": runtime.worker_id,
                    },
                    level="warning",
                )
                await retire_failed_worker_runtime(
                    manager=self._manager,
                    worker_controller=self,
                    runtime=runtime,
                    primary_exception=policy_exception,
                )
        if first_exception is not None:
            raise first_exception

    async def load_plugin(
        self,
        *,
        plugin_name: str,
        plugin_package_root: str,
        plugin_entrypoint_path: str,
        plugin_file_hash: str,
        package_dependencies: list[str],
        plugin_config: JSONDict,
    ) -> PluginWorkerLoadResult:
        cache_lock_target = get_plugin_package_cache_lock_target(
            self._manager.paths.temp_directory,
            plugin_name,
        )
        cache_lock_path = self._manager.dependencies.infrastructure.config_manager.get_lock_path(
            cache_lock_target
        )
        load_result: PluginWorkerLoadResult | None = None
        transferred = False
        try:
            async with async_guarded_file_lock(cache_lock_path, timeout=120):
                await self.stop_plugin(plugin_name)
                load_result = await load_plugin_worker(
                    manager=self._manager,
                    registry=self._registry,
                    server=self._server,
                    host_router=self._host_router,
                    exit_watcher=self._exit_watcher,
                    plugin_name=plugin_name,
                    plugin_package_root=plugin_package_root,
                    plugin_entrypoint_path=plugin_entrypoint_path,
                    plugin_file_hash=plugin_file_hash,
                    package_dependencies=package_dependencies,
                    plugin_config=plugin_config,
                )
            transferred = True
            return load_result
        finally:
            primary_exception = exception()
            if load_result is not None and not transferred:
                try:
                    await uncancel_then_cleanup(
                        self.stop_plugin(plugin_name, expected_instance=load_result.instance)
                    )
                finally:
                    preserve_plugin_load_failure(primary_exception, exception())
