"""SoAI - Model discovery service scanning plugins for available models [backend/models/discovery/service.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import current_task_has_pending_cancellation
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.logging.trace import get_logger
from core.models.discovery_report import ModelDiscoveryReport
from core.runtime.startup_status import StartupPhaseResult, StartupPhaseStatus
from core.tasks.periodic import run_periodic_task
from core.timing.constants import (
    INTERACTIVE_TIMEOUT_SEC,
    LONG_IDLE_TIMEOUT_SEC,
    RESPONSIVE_TIMEOUT_SEC,
)
from core.timing.monotonic import monotonic_ms
from models.discovery.database_update import update_discovered_models_in_db
from models.discovery.dependencies import ModelDiscoveryServiceDependencies
from models.discovery.discovery_pass import DiscoveryPassContext, run_discovery_pass
from models.discovery.invalid_virtual_cleanup import cleanup_invalid_virtual_models
from models.discovery.model_parameter_snapshot import read_discovery_model_snapshot
from models.discovery.provider_bounded_execution import DiscoveryAdmission
from models.discovery.provider_execution import DiscoveryProviderContext
from models.discovery.requests import group_invalidated_paths
from models.discovery.run import ModelDiscoveryRun
from models.discovery.startup_phase import resolve_plugin_reconciliation_startup_blocker
from models.mutation_notifications import ModelCatalogChangeBatch

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from models.discovery.provider_bounded_execution import PluginDiscoveryResult

__all__ = ("ModelDiscoveryService",)

LOGGER_NAME = "SoAI.models.discovery.service"
OPERATION_MODEL_RUN_STARTUP_DISCOVERY = "models.discovery.service.model_run_startup_discovery"


class ModelDiscoveryService:
    def __init__(self, deps: ModelDiscoveryServiceDependencies) -> None:
        self._deps = deps
        self._update_lock = asyncio.Lock()
        self._discovery_lock = asyncio.Lock()
        self.startup_discovery_complete_event = asyncio.Event()
        self._startup_discovery_result = StartupPhaseResult(StartupPhaseStatus.PENDING)
        self._startup_reconciliation_authoritative = False
        self._last_model_upsert_fingerprint: str | None = None
        self._disabled_discovery_logged: set[str] = set()
        self._download_discovery_logged: set[str] = set()
        self._new_run = partial(
            ModelDiscoveryRun,
            deps.task_registry,
            finalizer_tracker=deps.plugin_manager.lifecycle.finalizer_tracker,
        )
        self._update_deps = deps.catalog_update_dependencies()

    @property
    def discovery_snapshot(self) -> JSONDict:
        return self._deps.progress.snapshot()

    @property
    def startup_discovery_result(self) -> StartupPhaseResult:
        return self._startup_discovery_result

    async def model_discover_all(
        self,
        plugins_to_scan: list[str] | None = None,
        *,
        reuse_existing_models_for_unloaded_plugins: bool = False,
        wait_for_completion: bool = False,
        task_id: str | None = None,
    ) -> dict[str, str]:
        if task_id is not None:
            run = self._new_run(task_id)
            async with run.execution(admission_lock=self._discovery_lock) as admitted:
                if not admitted:
                    return {}
                if self._deps.shutdown_event.is_set():
                    raise asyncio.CancelledError()
                return await self._run_discovery_once(
                    plugins_to_scan,
                    reuse_existing_models_for_unloaded_plugins=False,
                    run=run,
                )
        if self._discovery_lock.locked() and not wait_for_completion:
            if not self._deps.shutdown_event.is_set():
                self._deps.requests.request(
                    plugins_to_scan,
                    reuse_existing_models=reuse_existing_models_for_unloaded_plugins,
                )
            return {}
        while not self._deps.shutdown_event.is_set():
            async with self._discovery_lock:
                completed = await self._run_discovery_once(
                    plugins_to_scan,
                    reuse_existing_models_for_unloaded_plugins=reuse_existing_models_for_unloaded_plugins,
                )
            pending = None if wait_for_completion else self._deps.requests.take()
            if pending is None:
                return completed
            plugins_to_scan = list(pending.plugins) if pending.plugins is not None else None
            reuse_existing_models_for_unloaded_plugins = pending.reuse_existing_models
        return {}

    async def _run_discovery_once(
        self,
        plugins_to_scan: list[str] | None,
        *,
        reuse_existing_models_for_unloaded_plugins: bool,
        available_plugins_only: bool = False,
        run: ModelDiscoveryRun | None = None,
    ) -> dict[str, str]:
        try:
            self._deps.metrics.increment_counter("model_manager", "discoveries_run")
            start_time_ms = monotonic_ms()
            scan_plugins = (
                set(plugins_to_scan) if plugins_to_scan else self._deps.installed_plugin_names_ref()
            )
            existing_models = await read_discovery_model_snapshot(self._deps)
            active_run = run or self._new_run()
            inventory_changes = self._deps.requests.capture(scan_plugins)
            progress = self._deps.progress
            catalog_changes = ModelCatalogChangeBatch(self._deps.mutation_effects)
            async with (
                active_run.execution(),
                progress.execution(
                    existing_models, lambda: active_run.cancelled_by_control
                ) as generation,
                catalog_changes.execution(),
            ):
                if not await active_run.inspect(
                    run_discovery_pass(
                        scan_plugins,
                        DiscoveryPassContext(
                            ownership=self._deps.plugin_manager.lifecycle.discovery_ownership,
                            lock_timeout_seconds=(
                                RESPONSIVE_TIMEOUT_SEC
                                if available_plugins_only
                                else INTERACTIVE_TIMEOUT_SEC
                            ),
                            provider=DiscoveryProviderContext(
                                plugin_manager=self._deps.plugin_manager,
                                state_aggregator=self._deps.state_aggregator,
                                existing_models=existing_models,
                                download_discovery_logged=self._download_discovery_logged,
                                disabled_discovery_logged=self._disabled_discovery_logged,
                                reuse_existing_models_for_unloaded_plugins=(
                                    reuse_existing_models_for_unloaded_plugins
                                ),
                            ),
                            load_existing_models=partial(read_discovery_model_snapshot, self._deps),
                            storage_probe_pool=self._deps.storage_probe_pool,
                            reconcile=partial(
                                self.model_update_in_db,
                                run=active_run,
                                catalog_changes=catalog_changes,
                            ),
                            report=partial(self._report, generation, active_run),
                            prechecked=active_run.prechecked,
                            invalidated_paths=group_invalidated_paths(inventory_changes),
                            settled=partial(
                                self._settled,
                                generation,
                                active_run,
                                background=available_plugins_only,
                            ),
                            cleanup_settled=partial(
                                self._deps.progress.settle_scope, generation, status="rejected"
                            ),
                            provider_timeout_seconds=(
                                self._deps.config.get_float(
                                    "MODELS.MANAGER.PERFORMANCE.STARTUP_DISCOVERY_TIMEOUT_SEC"
                                )
                                if not self.startup_discovery_complete_event.is_set()
                                else LONG_IDLE_TIMEOUT_SEC
                            ),
                            finalizer_tracker=self._deps.plugin_manager.lifecycle.finalizer_tracker,
                        ),
                    ),
                    cancellation_binder=self._deps.plugin_manager.lifecycle.cancellation_binder,
                ):
                    return {}
            if inventory_changes:
                self._deps.requests.acknowledge(
                    inventory_changes,
                    active_run.completed_inventory_plugins,
                    active_run.inventory_outcomes,
                )
            duration_ms = float(monotonic_ms() - start_time_ms)
            self._deps.metrics.record_timing(
                "model_manager", "timings", "discovery_duration_ms", duration_ms=duration_ms
            )
            return active_run.reconciliation.reconciled_providers
        finally:
            if self._deps.requests.pending:
                self._deps.requests.wake_event.set()

    async def _settled(
        self,
        generation: int,
        run: ModelDiscoveryRun,
        plugin: str,
        result: PluginDiscoveryResult,
        admission: DiscoveryAdmission,
        *,
        background: bool = False,
    ) -> None:
        run.settled(plugin, result, admission)
        deferred = run.is_deferred(plugin)
        if admission is not DiscoveryAdmission.DEFERRED or background:
            self._deps.requests.observe_scope_retry(
                plugin,
                retry=admission is DiscoveryAdmission.DEFERRED
                or admission is DiscoveryAdmission.ADMITTED
                and deferred,
            )
        if admission is DiscoveryAdmission.ADMITTED and not deferred:
            self._deps.requests.observe_discovery_result(plugin, result)
        await self._deps.progress.settle_admission(
            generation, plugin, result, admission, deferred=deferred
        )

    async def _report(
        self, generation: int, run: ModelDiscoveryRun, plugin: str, report: ModelDiscoveryReport
    ) -> None:
        classified = run.reconciliation.classify_report(
            plugin, report, deferred=run.is_deferred(plugin)
        )
        await self._deps.progress.report(generation, plugin, classified)

    async def model_update_in_db(
        self,
        discovered_data: dict[str, PluginDiscoveryResult],
        existing_models: dict[str, dict[str, JSONDict]],
        *,
        run: ModelDiscoveryRun | None = None,
        catalog_changes: ModelCatalogChangeBatch | None = None,
    ) -> None:
        async with self._update_lock:
            self._last_model_upsert_fingerprint = await update_discovered_models_in_db(
                self._update_deps,
                discovered_data,
                existing_models,
                (
                    self.startup_discovery_complete_event.is_set()
                    or self._startup_reconciliation_authoritative
                ),
                self._last_model_upsert_fingerprint,
                run=run,
                catalog_changes=catalog_changes,
            )

    async def model_cleanup_invalid_virtual(self) -> int:
        return await cleanup_invalid_virtual_models(
            self._deps.database_models,
            self._deps.virtual_model_delete,
        )

    async def model_run_startup_discovery(self) -> None:
        try:
            await self._deps.plugin_manager.wait_for_initial_reconciliation()
            plugin_result = self._deps.plugin_manager.initial_reconciliation_result
            startup_blocker = resolve_plugin_reconciliation_startup_blocker(plugin_result)
            if startup_blocker is not None:
                self._startup_discovery_result = startup_blocker
                return
            await self.model_cleanup_invalid_virtual()
            self._startup_reconciliation_authoritative = True
            try:
                await self.model_discover_all(
                    plugins_to_scan=list(self._deps.installed_plugin_names_ref()),
                    reuse_existing_models_for_unloaded_plugins=True,
                    wait_for_completion=True,
                )
            finally:
                self._startup_reconciliation_authoritative = False
            self._startup_discovery_result = StartupPhaseResult(StartupPhaseStatus.SUCCESS)
        except asyncio.CancelledError:
            status = StartupPhaseStatus.FAILED
            message: str | None = "Initial model discovery was cancelled before shutdown."
            if self._deps.shutdown_event.is_set():
                status = StartupPhaseStatus.CANCELLED_BY_SHUTDOWN
                message = None
            self._startup_discovery_result = StartupPhaseResult(status, message)
            raise
        except HANDLED_RUNTIME_EXCEPTIONS as exception:
            logger = get_logger(LOGGER_NAME)
            coerced = coerce_to_soai_error(
                exception,
                operation=OPERATION_MODEL_RUN_STARTUP_DISCOVERY,
            )
            log_exception(
                logger,
                coerced,
                message="Initial model discovery failed.",
                operation=OPERATION_MODEL_RUN_STARTUP_DISCOVERY,
            )
            self._startup_discovery_result = StartupPhaseResult(
                StartupPhaseStatus.FAILED,
                f"{type(coerced).__name__}: {coerced}",
            )
            raise
        finally:
            self.startup_discovery_complete_event.set()

    async def model_background_refresh_loop(self, refresh_interval_ms: int) -> None:
        await self.startup_discovery_complete_event.wait()
        await asyncio.sleep(RESPONSIVE_TIMEOUT_SEC)

        async def _run_refresh(*, poll_due: bool = True) -> None:
            if poll_due:
                self._deps.requests.queue_background_poll(
                    self._deps.inventory.poll_plugins, self._deps.installed_plugin_names_ref()
                )
            if self._discovery_lock.locked():
                return
            pending = self._deps.requests.take()
            if pending is None:
                return
            async with self._discovery_lock:
                await self._run_discovery_once(
                    list(pending.plugins) if pending.plugins is not None else None,
                    reuse_existing_models_for_unloaded_plugins=pending.reuse_existing_models,
                    available_plugins_only=True,
                )

        async with asyncio.TaskGroup() as tasks:
            inventory_task = tasks.create_task(
                self._deps.inventory.run(), name="model-discovery-inventory"
            )
            await run_periodic_task(
                self._deps.shutdown_event,
                max(0.001, float(refresh_interval_ms) / 1000.0),
                _run_refresh,
                logger=get_logger(LOGGER_NAME),
                task_name="model_refresh_loop",
                wake_event=self._deps.requests.wake_event,
                wake_task=partial(_run_refresh, poll_due=False),
            )
            if current_task_has_pending_cancellation():
                raise asyncio.CancelledError()
            await inventory_task
