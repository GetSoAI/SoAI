"""SoAI - Metadata inventory and native model directory invalidation [backend/models/discovery/inventory.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from watchfiles import awatch

from core.concurrency.bounded_blocking import (
    BoundedBlockingPool,
    admit_bounded_blocking_call,
    shutdown_bounded_pool_executor,
)
from core.concurrency.cancellation_cleanup import uncancel_then_cleanup, wait_for_task_completion
from core.concurrency.deadlines import deadline_after
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.concurrency.task_groups import cancel_and_await
from core.di.validation import require_dependencies
from core.errors.exception_logging import log_exception
from core.errors.exceptions import SoAIError
from core.files.path_policy import is_path_inside_directory
from core.logging.trace import get_logger
from core.models.discovery_declaration import read_plugin_model_discovery_declaration
from core.plugins.protocols import PluginManagerProtocol
from core.tasks.periodic import run_periodic_task, wait_for_periodic_tick
from core.timing.constants import BACKGROUND_TIMEOUT_SEC, LOCAL_IO_TIMEOUT_SEC
from core.timing.retry_backoff import compute_exponential_backoff_seconds
from core.validation.booleans import parse_bool_flag_with_default
from models.discovery.configuration import load_discovery_configuration, resolve_model_storage_roots
from models.discovery.inventory_filesystem import (
    ModelRootInventory,
    event_paths,
    existing_roots,
)
from models.discovery.requests import ModelDiscoveryRequests

if TYPE_CHECKING:
    from core.tasks.protocols import TaskFinalizerTrackerProtocol

__all__ = ("ModelDiscoveryInventory", "ModelDiscoveryInventoryDependencies")

LOGGER_NAME = "SoAI.models.discovery.inventory"
OPERATION_MODEL_INVENTORY = "models.discovery.inventory"
OPERATION_MODEL_DIRECTORY_WATCH = "models.discovery.watch"


@dataclass(frozen=True, slots=True)
class ModelDiscoveryInventoryDependencies:
    manager: PluginManagerProtocol
    requests: ModelDiscoveryRequests
    pool: BoundedBlockingPool
    shutdown_event: asyncio.Event
    installed_plugins: Callable[[], set[str]]
    finalizer_tracker: TaskFinalizerTrackerProtocol

    def __post_init__(self) -> None:
        require_dependencies(
            owner="ModelDiscoveryInventoryDependencies",
            manager=self.manager,
            requests=self.requests,
            pool=self.pool,
            shutdown_event=self.shutdown_event,
            installed_plugins=self.installed_plugins,
            finalizer_tracker=self.finalizer_tracker,
        )


class ModelDiscoveryInventory:
    def __init__(self, deps: ModelDiscoveryInventoryDependencies) -> None:
        self._deps = deps
        self._roots: dict[str, tuple[str, ...]] = {}
        self._configurations: dict[str, str] = {}
        self._observations: dict[tuple[str, str], tuple[str, ModelRootInventory]] = {}
        self._pending_io: set[tuple[str, str]] = set()
        self._late_observations: dict[
            tuple[str, str], tuple[ModelRootInventory, asyncio.Future[tuple[bool, set[str]]]]
        ] = {}
        self._failed_plugins: set[str] = set()
        self._poll_plugins: set[str] = set()
        self._roots_changed = asyncio.Event()

    @property
    def poll_plugins(self) -> set[str]:
        return set(self._poll_plugins)

    async def _configuration(self, plugin: str) -> tuple[tuple[str, ...], str] | None:
        manager = self._deps.manager
        record = await manager.dependencies.databases.plugins.get_plugin_by_name(plugin)
        declaration = (
            read_plugin_model_discovery_declaration(record) if record is not None else None
        )
        has_layouts = declaration is not None and bool(declaration["layouts"])
        if not has_layouts or (
            record is not None
            and parse_bool_flag_with_default(
                record.get("supports_external_providers"), default=False
            )
        ):
            self._poll_plugins.add(plugin)
        else:
            self._poll_plugins.discard(plugin)
        if declaration is None or not declaration["layouts"]:
            return None
        async with manager.dependencies.infrastructure.config_manager.plugin_config_mutation_scope(
            plugin, operation="models.discovery.inventory_configuration"
        ):
            configuration, identity = await load_discovery_configuration(manager, plugin)
        return resolve_model_storage_roots(manager, plugin, configuration, declaration), identity

    async def _observe(self, plugin: str, root: str, identity: str) -> tuple[bool, set[str]] | None:
        key = (plugin, root)
        state = self._observations.get(key)
        if state is None or state[0] != identity:
            state = (identity, ModelRootInventory(root))
            self._observations[key] = state
        inventory = state[1]
        pending = self._late_observations.pop(key, None)
        if pending is not None and pending[0] is inventory:
            return pending[1].result()

        def retain(completion: asyncio.Future[tuple[bool, set[str]]]) -> None:
            if self._observations.get(key) is state:
                self._late_observations[key] = (inventory, completion)

        return await self._inspect(key, inventory.scan, retain=retain)

    async def _inspect[Result](
        self,
        key: tuple[str, str],
        inspect: Callable[[], Result],
        *,
        retain: Callable[[asyncio.Future[Result]], None] | None = None,
    ) -> Result | None:
        if key in self._pending_io:
            return None
        completion = await admit_bounded_blocking_call(
            self._deps.pool, inspect, deadline=deadline_after(LOCAL_IO_TIMEOUT_SEC)
        )
        try:
            await asyncio.wait({completion}, timeout=LOCAL_IO_TIMEOUT_SEC)
            if completion.done():
                return completion.result()
            if retain is None:
                raise TimeoutError("Model directory metadata inspection timed out.")
            return None
        except asyncio.CancelledError:
            if retain is not None and completion.done() and not completion.cancelled():
                completion.exception()
                retain(completion)
            raise
        finally:
            if not completion.done():
                self._pending_io.add(key)

                async def settle() -> None:
                    try:
                        await wait_for_task_completion(
                            completion, retain_resources_until_complete=True
                        )
                        if not completion.cancelled():
                            if retain is None:
                                completion.result()
                            else:
                                completion.exception()
                                retain(completion)
                    finally:
                        self._pending_io.discard(key)

                self._deps.finalizer_tracker.track_finalizer(
                    create_ephemeral_task(settle(), name=f"model-inventory-cleanup-{key[0]}")
                )

    async def refresh(self) -> None:
        installed = self._deps.installed_plugins()
        previous_roots = dict(self._roots)
        self._poll_plugins.intersection_update(installed)
        self._failed_plugins.intersection_update(installed)
        for plugin in sorted(installed):
            try:
                async with asyncio.timeout(LOCAL_IO_TIMEOUT_SEC):
                    configuration = await self._configuration(plugin)
                if configuration is None:
                    self._roots.pop(plugin, None)
                    self._failed_plugins.discard(plugin)
                    continue
                roots, identity = configuration
                self._roots[plugin] = roots
                previous_identity = self._configurations.get(plugin)
                self._configurations[plugin] = identity
                if previous_identity is not None and previous_identity != identity:
                    prior_roots = previous_roots.get(plugin, ())
                    keys = [(plugin, root) for root in roots]
                    if roots == prior_roots and all(
                        key in self._observations
                        and key not in self._pending_io
                        and key not in self._late_observations
                        for key in keys
                    ):
                        for key in keys:
                            self._observations[key] = (identity, self._observations[key][1])
                        self._deps.requests.request_initial_scan(plugin)
                    else:
                        self._deps.requests.invalidate(plugin, set(roots).union(prior_roots))
                for root in roots:
                    observation = await self._observe(plugin, root, identity)
                    if observation is None:
                        continue
                    initial, changed = observation
                    if root in changed:
                        self._roots_changed.set()
                    if initial:
                        self._deps.requests.request_initial_scan(plugin)
                    elif changed:
                        self._deps.requests.invalidate(plugin, changed)
                self._failed_plugins.discard(plugin)
            except (OSError, SoAIError) as exception:
                if plugin not in self._failed_plugins:
                    log_exception(
                        get_logger(LOGGER_NAME),
                        exception,
                        message="Model directory monitoring is degraded; discovery will retry.",
                        operation=OPERATION_MODEL_INVENTORY,
                        details={"plugin_name": plugin},
                        level="warning",
                    )
                    self._failed_plugins.add(plugin)
        self._roots = {
            plugin: roots for plugin, roots in self._roots.items() if plugin in installed
        }
        self._configurations = {
            plugin: value for plugin, value in self._configurations.items() if plugin in installed
        }
        self._observations = {
            key: value
            for key, value in self._observations.items()
            if key[0] in self._roots and key[1] in self._roots[key[0]]
        }
        for key in tuple(self._late_observations):
            if key[1] not in self._roots.get(key[0], ()):
                self._late_observations.pop(key)
        if self._roots != previous_roots:
            self._roots_changed.set()
        self._deps.requests.queue_inventory_retries(installed, self._failed_plugins)

    async def _watch(self) -> None:
        failures = 0
        while not self._deps.shutdown_event.is_set():
            self._roots_changed.clear()
            roots = tuple(sorted({root for values in self._roots.values() for root in values}))
            stop = self._roots_changed
            try:
                bindings = await self._inspect(("watch", "roots"), partial(existing_roots, roots))
                if bindings is None or not bindings[0]:
                    await wait_for_periodic_tick(
                        stop_event=self._deps.shutdown_event, interval_seconds=60, wake_event=stop
                    )
                    continue
                existing, aliases = bindings
                stable_at = deadline_after(BACKGROUND_TIMEOUT_SEC)
                async for changes in awatch(
                    *existing,
                    watch_filter=None,
                    stop_event=stop,
                    debounce=250,
                    step=50,
                    yield_on_timeout=True,
                    rust_timeout=1000,
                ):
                    if self._deps.shutdown_event.is_set():
                        return
                    if failures and stable_at.expired():
                        failures = 0
                    if not changes:
                        continue
                    paths = await self._inspect(
                        ("watch", "files"), partial(event_paths, changes, aliases)
                    )
                    if not paths:
                        continue
                    for plugin, plugin_roots in self._roots.items():
                        relevant = {
                            path
                            for path in paths
                            if any(is_path_inside_directory(root, path) for root in plugin_roots)
                        }
                        if relevant:
                            self._deps.requests.invalidate(plugin, relevant)
                    if paths.intersection(roots):
                        stop.set()
            except (OSError, RuntimeError) as exception:
                if failures == 0:
                    log_exception(
                        get_logger(LOGGER_NAME),
                        exception,
                        message="Native model directory monitoring is unavailable; metadata polling remains active.",
                        operation=OPERATION_MODEL_DIRECTORY_WATCH,
                        level="warning",
                    )
                delay = compute_exponential_backoff_seconds(
                    failures,
                    base_seconds=LOCAL_IO_TIMEOUT_SEC,
                    maximum_seconds=BACKGROUND_TIMEOUT_SEC,
                    jitter_ratio=0.2,
                )
                failures += 1
                await wait_for_periodic_tick(
                    stop_event=self._deps.shutdown_event, interval_seconds=delay, wake_event=stop
                )

    async def run(self) -> None:
        watcher = create_ephemeral_task(self._watch(), name="model-directory-watch")
        try:
            await run_periodic_task(
                self._deps.shutdown_event,
                60,
                self.refresh,
                logger=get_logger(LOGGER_NAME),
                task_name="model-inventory",
                run_immediately=True,
            )
        finally:
            self._roots_changed.set()
            await uncancel_then_cleanup(
                cancel_and_await((watcher,), task_label="model directory watcher")
            )
            shutdown_bounded_pool_executor(self._deps.pool)
