"""SoAI - Coalesced discovery requests and versioned filesystem invalidations [backend/models/discovery/requests.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.files.path_policy import iter_path_ancestors
from core.models.discovery_snapshot import ModelDiscoverySnapshot
from core.timing.monotonic import monotonic_ms
from core.timing.retry_backoff import compute_exponential_backoff_milliseconds
from core.types.json import JSONDict

if TYPE_CHECKING:
    from models.discovery.provider_bounded_execution import PluginDiscoveryResult

__all__ = (
    "ModelDiscoveryInventoryChange",
    "ModelDiscoveryRequest",
    "ModelDiscoveryRequests",
    "group_invalidated_paths",
)


@dataclass(frozen=True, slots=True)
class ModelDiscoveryInventoryChange:
    plugin: str
    path: str | None
    revision: int


@dataclass(frozen=True, slots=True)
class ModelDiscoveryRequest:
    plugins: tuple[str, ...] | None
    reuse_existing_models: bool


class ModelDiscoveryRequests:
    def __init__(self) -> None:
        self.wake_event = asyncio.Event()
        self._pending: ModelDiscoveryRequest | None = None
        self._revision = 0
        self._inventory_changes: dict[str, dict[str | None, int]] = {}
        self._inventory_retries: dict[str, tuple[int, int]] = {}
        self._deferred_scopes: set[str] = set()
        self._pending_capability_plugins: set[str] = set()

    @property
    def pending(self) -> bool:
        return self._pending is not None

    @property
    def pending_inventory_plugins(self) -> set[str]:
        return set(self._inventory_changes)

    def observe_discovery_result(self, plugin: str, result: PluginDiscoveryResult) -> None:
        models = result.models if isinstance(result, ModelDiscoverySnapshot) else result
        if not isinstance(models, dict):
            return
        pending = any(_inspection_is_pending(model) for model in models.values())
        if pending:
            self._pending_capability_plugins.add(plugin)
        else:
            self._pending_capability_plugins.discard(plugin)

    def queue_background_poll(self, poll_plugins: set[str], installed_plugins: set[str]) -> None:
        self._pending_capability_plugins.intersection_update(installed_plugins)
        plugins = (poll_plugins | self._pending_capability_plugins) - self._deferred_scopes
        if plugins:
            self.request(list(plugins), reuse_existing_models=True)

    def request(self, plugins: list[str] | None, *, reuse_existing_models: bool) -> None:
        incoming = tuple(sorted(set(plugins))) if plugins else None
        previous = self._pending
        if previous is not None:
            incoming = (
                tuple(sorted(set(incoming).union(previous.plugins)))
                if incoming is not None and previous.plugins is not None
                else None
            )
            reuse_existing_models = reuse_existing_models and previous.reuse_existing_models
        self._pending = ModelDiscoveryRequest(incoming, reuse_existing_models)
        self.wake_event.set()

    def take(self) -> ModelDiscoveryRequest | None:
        request = self._pending
        self._pending = None
        self.wake_event.clear()
        return request

    def request_initial_scan(self, plugin: str) -> None:
        self._record_inventory_change(plugin, None)
        self.request([plugin], reuse_existing_models=False)

    def request_model_configuration_refresh(self, plugin: str) -> None:
        self.request([plugin], reuse_existing_models=False)

    def invalidate(self, plugin: str, paths: set[str]) -> None:
        for path in sorted(paths):
            self._record_inventory_change(plugin, os.path.normcase(os.path.abspath(path)))
        self.request([plugin], reuse_existing_models=False)

    def _record_inventory_change(self, plugin: str, path: str | None) -> None:
        self._inventory_retries.pop(plugin, None)
        self._revision += 1
        if plugin not in self._inventory_changes:
            self._inventory_changes[plugin] = {}
        self._inventory_changes[plugin][path] = self._revision

    def observe_scope_retry(self, plugin: str, *, retry: bool) -> None:
        if retry:
            self._deferred_scopes.add(plugin)
        elif plugin in self._deferred_scopes:
            self._deferred_scopes.discard(plugin)
            if plugin not in self._inventory_changes:
                self._inventory_retries.pop(plugin, None)

    def queue_inventory_retries(
        self, installed_plugins: set[str], failed_plugins: set[str]
    ) -> None:
        self._deferred_scopes.intersection_update(installed_plugins)
        pending = (
            self.pending_inventory_plugins | failed_plugins | self._deferred_scopes
        ).intersection(installed_plugins)
        for plugin in set(self._inventory_retries).difference(pending):
            self._inventory_retries.pop(plugin)
        eligible = pending
        if self._pending is not None and not self._pending.reuse_existing_models:
            if self._pending.plugins is None:
                return
            eligible = pending.difference(self._pending.plugins)
        now = monotonic_ms()
        due: list[str] = []
        for plugin in eligible:
            attempts, retry_at = self._inventory_retries.get(plugin, (0, now))
            if retry_at > now:
                continue
            due.append(plugin)
            delay = compute_exponential_backoff_milliseconds(
                attempts,
                base_milliseconds=60_000,
                maximum_milliseconds=900_000,
                jitter_milliseconds=10_000,
            )
            self._inventory_retries[plugin] = (attempts + 1, now + delay)
        if due:
            self.request(due, reuse_existing_models=False)

    def capture(self, plugins: set[str]) -> tuple[ModelDiscoveryInventoryChange, ...]:
        return tuple(
            ModelDiscoveryInventoryChange(plugin, path, revision)
            for plugin, paths in self._inventory_changes.items()
            if plugin in plugins
            for path, revision in paths.items()
        )

    def acknowledge(
        self,
        observed: tuple[ModelDiscoveryInventoryChange, ...],
        completed_plugins: set[str],
        artifacts: Mapping[tuple[str, str], bool] | None = None,
    ) -> None:
        if not observed:
            return
        outcomes = {
            (plugin, os.path.normcase(os.path.abspath(path))): ready
            for (plugin, path), ready in (artifacts or {}).items()
            if plugin not in completed_plugins
        }
        failed_subtrees = {
            (plugin, parent)
            for (plugin, path), ready in outcomes.items()
            if not ready
            for parent in iter_path_ancestors(path)
        }
        for item in observed:
            current = self._inventory_changes.get(item.plugin)
            if current is None or current.get(item.path) != item.revision:
                continue
            if item.plugin not in completed_plugins:
                if item.path is None or (item.plugin, item.path) in failed_subtrees:
                    continue
                coverage = [
                    outcomes.get((item.plugin, parent)) for parent in iter_path_ancestors(item.path)
                ]
                if True not in coverage or False in coverage:
                    continue
            current.pop(item.path)
            if not current:
                self._inventory_changes.pop(item.plugin)
                self._inventory_retries.pop(item.plugin, None)


def group_invalidated_paths(
    inventory_changes: tuple[ModelDiscoveryInventoryChange, ...],
) -> dict[str, tuple[str, ...]]:
    paths: dict[str, list[str]] = {}
    for item in inventory_changes:
        if item.path is not None:
            if item.plugin not in paths:
                paths[item.plugin] = []
            paths[item.plugin].append(item.path)
    return {plugin: tuple(members) for plugin, members in paths.items()}


def _inspection_is_pending(model: JSONDict) -> bool:
    inspection = model.get("capability_inspection")
    return isinstance(inspection, dict) and inspection.get("outcome") == "pending"
