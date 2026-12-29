"""SoAI - Artifact and provider reconciliation evidence [backend/models/discovery/reconciliation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from dataclasses import replace
from enum import StrEnum
from typing import TYPE_CHECKING

from core.models.discovery_snapshot import ModelDiscoverySnapshot
from core.models.local_catalog import superseded_path_record
from core.models.provider_backing import get_model_provider_id

if TYPE_CHECKING:
    from core.models.discovery_report import ModelDiscoveryReport
    from core.types.json import JSONDict
    from models.discovery.provider_bounded_execution import PluginDiscoveryResult

__all__ = (
    "ModelDiscoveryReconciliation",
    "model_slot_occupant",
    "discovery_deactivations",
    "occupied_model_ids",
    "scope_provider_inventory",
    "settle_provider_commits",
)


def discovery_deactivations(
    data: dict[str, PluginDiscoveryResult],
    candidates: dict[str, JSONDict],
    catalog: dict[str, dict[str, JSONDict]],
    upserts: list[JSONDict] | None = None,
) -> set[str]:
    identifiers = {
        identifier
        for result in data.values()
        if isinstance(result, ModelDiscoverySnapshot)
        for identifier in result.invalid_universal_ids
    }
    accepted = {str(record["universal_id"]) for record in upserts or ()}
    for universal_id, candidate in candidates.items():
        plugin = candidate.get("plugin_name")
        if not isinstance(plugin, str):
            continue
        snapshot = data.get(plugin)
        if not isinstance(snapshot, ModelDiscoverySnapshot) or not snapshot.retained_model_ids:
            continue
        previous = catalog.get(plugin, {})
        if upserts is not None and universal_id not in accepted:
            stored = previous.get(str(candidate.get("model_id")))
            if (
                stored is None
                or stored.get("universal_id") != universal_id
                or stored.get("status") != "active"
            ):
                continue
        prior = superseded_path_record(candidate, previous)
        if (
            prior is not None
            and prior[0] in snapshot.retained_model_ids
            and prior[1] not in candidates
        ):
            identifiers.add(prior[1])
    return identifiers


def model_slot_occupant(candidate: JSONDict, catalog: dict[str, dict[str, JSONDict]]) -> str | None:
    plugin, model_id = candidate.get("plugin_name"), candidate.get("model_id")
    if not isinstance(plugin, str) or not isinstance(model_id, str):
        return None
    previous = catalog.get(plugin, {}).get(model_id)
    if previous is None or get_model_provider_id(previous) != get_model_provider_id(candidate):
        return None
    identifier = previous.get("universal_id")
    return (
        identifier
        if isinstance(identifier, str) and identifier != candidate.get("universal_id")
        else None
    )


def occupied_model_ids(
    candidates: dict[str, JSONDict], catalog: dict[str, dict[str, JSONDict]]
) -> set[str]:
    return {
        occupant
        for candidate in candidates.values()
        if (occupant := model_slot_occupant(candidate, catalog)) is not None
    }


def scope_provider_inventory(
    data: dict[str, PluginDiscoveryResult], catalog: dict[str, dict[str, JSONDict]]
) -> tuple[tuple[str, tuple[str, ...]] | None, dict[str, dict[str, JSONDict]]]:
    if len(data) != 1:
        return None, catalog
    plugin_name, result = next(iter(data.items()))
    if not isinstance(result, ModelDiscoverySnapshot) or not result.is_partial_provider_inventory:
        return None, catalog
    fingerprints = result.provider_configuration_fingerprints
    return (plugin_name, tuple(sorted(fingerprints))), {
        plugin_name: {
            identifier: model
            for identifier, model in catalog.get(plugin_name, {}).items()
            if get_model_provider_id(model) in fingerprints
        }
    }


def settle_provider_commits(
    inventories: dict[str, ModelDiscoverySnapshot],
    superseded_ids: tuple[str, ...],
    reconciliation: ModelDiscoveryReconciliation | None,
) -> list[str]:
    superseded = set(superseded_ids)
    retry_plugins: list[str] = []
    for plugin, snapshot in inventories.items():
        fingerprints = snapshot.provider_configuration_fingerprints
        rejected = {key: fingerprints[key] for key in fingerprints.keys() & superseded}
        if rejected:
            retry_plugins.append(plugin)
            if reconciliation is not None:
                reconciliation.supersede(plugin, rejected)
        if snapshot.inventory_complete and reconciliation is not None:
            reconciliation.committed(plugin, fingerprints)
    return retry_plugins


class ArtifactDisposition(StrEnum):
    READY = "ready"
    INVALID = "invalid"
    RETRY = "retry"


class ModelDiscoveryReconciliation:
    def __init__(self) -> None:
        self._artifacts: dict[tuple[str, str], ArtifactDisposition] = {}
        self._providers: dict[str, str] = {}
        self._unavailable_providers: dict[str, str] = {}
        self._superseded_providers: dict[str, dict[str, str]] = {}

    @property
    def rejected_plugins(self) -> set[str]:
        return {
            plugin
            for (plugin, _path), disposition in self._artifacts.items()
            if disposition is not ArtifactDisposition.READY
        }

    @property
    def retryable_plugins(self) -> set[str]:
        return {
            plugin
            for (plugin, _path), disposition in self._artifacts.items()
            if disposition is ArtifactDisposition.RETRY
        }

    @property
    def reconciled_providers(self) -> dict[str, str]:
        return {
            provider: fingerprint
            for provider, fingerprint in self._providers.items()
            if self._unavailable_providers.get(provider) != fingerprint
        }

    def inventory_outcomes(self, completed_scopes: set[str]) -> dict[tuple[str, str], bool]:
        return {
            (plugin, path): disposition is not ArtifactDisposition.RETRY
            for (plugin, path), disposition in self._artifacts.items()
            if plugin in completed_scopes and os.path.isabs(path)
        }

    def observe(self, plugin: str, report: ModelDiscoveryReport) -> None:
        if report.type not in {"rejected", "ready"}:
            return
        ready = report.type == "ready" and report.reason is None
        self._artifacts[plugin, report.artifact_path] = (
            ArtifactDisposition.READY
            if ready
            else (
                ArtifactDisposition.INVALID
                if report.rejection_is_stable
                else ArtifactDisposition.RETRY
            )
        )
        providers = report.provider_configuration_fingerprints
        if ready:
            for provider in providers:
                self._unavailable_providers.pop(provider, None)
        else:
            self._unavailable_providers.update(providers)

    def classify_report(
        self, plugin: str, report: ModelDiscoveryReport, *, deferred: bool
    ) -> ModelDiscoveryReport:
        if deferred or self.report_is_superseded(plugin, report):
            report = replace(report, reason="catalog_changed")
        self.observe(plugin, report)
        return report

    def supersede(self, plugin: str, fingerprints: dict[str, str]) -> None:
        if plugin not in self._superseded_providers:
            self._superseded_providers[plugin] = {}
        self._superseded_providers[plugin].update(fingerprints)
        for provider in fingerprints:
            self._providers.pop(provider, None)

    def has_superseded_providers(self, plugin: str) -> bool:
        return bool(self._superseded_providers.get(plugin))

    def inventory_outcome(self, plugin: str, inventory: PluginDiscoveryResult) -> str:
        if isinstance(inventory, ModelDiscoverySnapshot) and not inventory.inventory_complete:
            return "partial"
        return "partial" if self.has_superseded_providers(plugin) else "completed"

    def report_is_superseded(self, plugin: str, report: ModelDiscoveryReport) -> bool:
        superseded = self._superseded_providers.get(plugin, {})
        return any(
            superseded.get(provider) == fingerprint
            for provider, fingerprint in report.provider_configuration_fingerprints.items()
        )

    def committed(self, plugin: str, fingerprints: dict[str, str]) -> None:
        superseded = self._superseded_providers.get(plugin, {})
        self._providers.update(
            (provider, fingerprint)
            for provider, fingerprint in fingerprints.items()
            if superseded.get(provider) != fingerprint
        )
