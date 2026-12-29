"""SoAI - Verified local artifact admission and storage reconciliation [backend/models/discovery/artifact_reconciliation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable, Collection
from dataclasses import replace
from typing import TYPE_CHECKING

from core.concurrency.bounded_blocking import (
    BoundedBlockingPool,
    BoundedBlockingTimeoutBase,
    run_bounded_blocking_call,
)
from core.errors.exceptions import StateError
from core.models.artifact_observation import model_discovery_artifact_id, model_record_artifact_id
from core.models.discovery_snapshot import ModelDiscoverySnapshot
from core.models.local_catalog import STORAGE_FINGERPRINT, superseded_path_record
from core.models.provider_backing import is_provider_backed_model
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from models.discovery.record_preparation import index_model_candidates, prepare_model_upserts
from models.discovery.storage_authority import (
    configured_storage_root,
    guard_scanned_model_storage,
    normalize_storage_witnesses,
    stamp_storage_model,
)

if TYPE_CHECKING:
    from core.models.discovery_report import ModelDiscoveryReport
    from core.plugins.protocols_lifecycle import PluginDiscoveryOperationProtocol
    from core.types.json import JSONDict
    from models.discovery.provider_bounded_execution import PluginDiscoveryResult

    type ExistingModelsByPlugin = dict[str, dict[str, JSONDict]]
    type DiscoveryCatalogReader = Callable[[str | None], Awaitable[ExistingModelsByPlugin]]
    type DiscoveryCatalogReconcile = Callable[
        [dict[str, PluginDiscoveryResult], ExistingModelsByPlugin], Awaitable[None]
    ]

__all__ = (
    "ModelDiscoveryArtifactReconciliation",
    "local_model_artifact_id",
)


def _observe_storage_roots(roots: Collection[str]) -> dict[str, str]:
    return {
        root: fingerprint
        for root in roots
        if (fingerprint := ModelDiscoverySnapshot.scanned_storage_fingerprint(root)) is not None
    }


class ModelDiscoveryArtifactReconciliation:
    def __init__(
        self,
        plugin_name: str,
        catalog: ExistingModelsByPlugin,
        configured_storage_roots: tuple[str, ...] | None,
        storage_probe_pool: BoundedBlockingPool | None,
    ) -> None:
        self._plugin = plugin_name
        self._catalog = catalog
        self._storage_probe_pool = storage_probe_pool
        self._roots = (
            set(configured_storage_roots) if configured_storage_roots is not None else None
        )
        self._initial_storage: dict[str, str] = {}
        self._active_artifacts: dict[str, list[str]] | None = None
        self._reconciled_local = False

    async def begin(self) -> None:
        if self._roots:
            self._initial_storage = await self._probe(self._roots)

    async def _probe(self, roots: Collection[str]) -> dict[str, str]:
        if not roots:
            return {}
        if self._storage_probe_pool is None:
            raise StateError("Model discovery storage requires a bounded probe pool.")
        return await run_bounded_blocking_call(
            self._storage_probe_pool,
            _observe_storage_roots,
            roots,
            total_timeout_sec=LOCAL_IO_TIMEOUT_SEC,
        )

    async def reconcile_report(
        self,
        report: ModelDiscoveryReport,
        operation: PluginDiscoveryOperationProtocol,
        reconcile: DiscoveryCatalogReconcile,
    ) -> ModelDiscoveryReport:
        existing = self._catalog
        snapshot = report.snapshot
        if report.rejection_is_stable and os.path.isabs(report.artifact_path):
            if self._active_artifacts is None:
                self._active_artifacts = index_active_local_artifacts(
                    existing.get(self._plugin, {})
                )
            artifact_id = model_discovery_artifact_id(report.artifact_path)
            invalid_ids = tuple(self._active_artifacts.get(artifact_id, ()))
            if invalid_ids:
                snapshot = ModelDiscoverySnapshot(
                    {}, {}, inventory_complete=False, invalid_universal_ids=invalid_ids
                )
        if snapshot is None or not (
            snapshot.models
            or snapshot.invalid_universal_ids
            or snapshot.provider_configuration_fingerprints
        ):
            return report

        if snapshot.is_partial_local_inventory and not snapshot.invalid_universal_ids:
            plugin_records = existing.get(self._plugin, {})
            existing = {
                self._plugin: {
                    model_id: plugin_records[model_id]
                    for model_id in snapshot.models
                    if model_id in plugin_records
                }
            }
            preview = index_model_candidates({self._plugin: snapshot}, existing)
            if not prepare_model_upserts(preview, existing)["models_to_upsert"]:
                return report
        guarded_local = self._roots is not None and any(
            not is_provider_backed_model(model) for model in snapshot.models.values()
        )
        async with operation.reconciliation_scope() as admitted:
            if admitted:
                if guarded_local:
                    snapshot = await self._verify_ready_storage(snapshot)
                    if snapshot is None:
                        return replace(report, reason="storage_unavailable")
                    if any(
                        superseded_path_record(candidate, self._catalog.get(self._plugin, {}))
                        for candidate in snapshot.models.values()
                    ):
                        return report
                await reconcile({self._plugin: snapshot}, existing)
                self._reconciled_local = self._reconciled_local or guarded_local
        return report

    async def _verify_ready_storage(
        self, snapshot: ModelDiscoverySnapshot
    ) -> ModelDiscoverySnapshot | None:
        configured = self._roots
        if configured is None:
            return snapshot
        record_roots = {
            model_id: configured_storage_root(record, configured)
            for model_id, record in snapshot.models.items()
            if not is_provider_backed_model(record)
        }
        roots = {root for root in record_roots.values() if root is not None}
        try:
            current = await self._probe(roots)
        except BoundedBlockingTimeoutBase:
            return None
        models = dict(snapshot.models)
        for model_id, root in record_roots.items():
            fingerprint = current.get(root) if root is not None else None
            if (
                root is None
                or fingerprint is None
                or self._initial_storage.get(root) != fingerprint
            ):
                return None
            models[model_id] = stamp_storage_model(
                snapshot.models[model_id],
                root,
                fingerprint,
                self._catalog.get(self._plugin, {}).get(model_id),
            )
        return replace(snapshot, models=models)

    async def reconcile_lost_storage(
        self,
        read_catalog: DiscoveryCatalogReader,
        operation: PluginDiscoveryOperationProtocol,
        reconcile: DiscoveryCatalogReconcile,
    ) -> None:
        if not self._reconciled_local:
            return
        mounted = await self._probe(self._initial_storage.keys())
        lost = {
            fingerprint
            for root, fingerprint in self._initial_storage.items()
            if mounted.get(root) != fingerprint
        }
        if not lost:
            return
        catalog = await read_catalog(self._plugin)
        invalid_ids = tuple(
            identifier
            for record in catalog.get(self._plugin, {}).values()
            if isinstance((fingerprint := record.get(STORAGE_FINGERPRINT)), str)
            and fingerprint in lost
            and isinstance((identifier := record.get("universal_id")), str)
        )
        if invalid_ids:
            async with operation.reconciliation_scope() as admitted:
                if admitted:
                    await reconcile(
                        {
                            self._plugin: ModelDiscoverySnapshot(
                                {}, {}, inventory_complete=False, invalid_universal_ids=invalid_ids
                            )
                        },
                        catalog,
                    )

    async def settle_inventory(
        self,
        result: ModelDiscoverySnapshot,
        read_catalog: DiscoveryCatalogReader,
    ) -> tuple[ModelDiscoverySnapshot, ExistingModelsByPlugin]:
        catalog = self._catalog
        if self._reconciled_local:
            current = await read_catalog(self._plugin)
            catalog = {**catalog, self._plugin: current.get(self._plugin, {})}
        if self._roots is not None:
            current_storage = await self._probe(self._roots)
            scanned = (
                normalize_storage_witnesses(result.storage_root_fingerprints)
                if result.storage_root_fingerprints is not None
                else self._initial_storage if result.inventory_complete else {}
            )
            verified = {
                root: fingerprint
                for root, fingerprint in scanned.items()
                if self._initial_storage.get(root) == fingerprint == current_storage.get(root)
            }
            result = replace(
                result,
                configured_storage_roots=tuple(sorted(self._roots)),
                storage_root_fingerprints=verified,
                inventory_complete=result.inventory_complete and set(verified) == self._roots,
            )
        return (
            guard_scanned_model_storage(
                result,
                catalog.get(self._plugin, {}),
                baseline=self._catalog.get(self._plugin, {}),
            ),
            catalog,
        )


def local_model_artifact_id(record: JSONDict) -> str | None:
    return None if is_provider_backed_model(record) else model_record_artifact_id(record)


def index_active_local_artifacts(records: dict[str, JSONDict]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for record in records.values():
        artifact_id = local_model_artifact_id(record)
        identifier = record.get("universal_id")
        if (
            artifact_id is not None
            and isinstance(identifier, str)
            and record.get("status", "active") == "active"
        ):
            if artifact_id not in result:
                result[artifact_id] = []
            result[artifact_id].append(identifier)
    return result
