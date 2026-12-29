"""SoAI - Model removal identification and database processing [backend/models/discovery/removal_processing.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import StateError
from core.files.path_policy import is_path_inside_directory
from core.logging.trace import get_logger
from core.metrics.protocols import MetricsManagerProtocol
from core.models.artifact_observation import model_discovery_artifact_id
from core.models.discovery_snapshot import ModelDiscoverySnapshot
from core.models.protocols_database import DatabaseModelsProtocol
from core.models.provider_backing import is_provider_backed_model
from models.discovery.provider_bounded_execution import ProviderCatalogDiscovery
from models.discovery.storage_authority import (
    configured_storage_root,
    corroborated_legacy_roots,
    scanned_storage_owns_model,
    storage_root_was_removed,
)

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from models.discovery.provider_bounded_execution import PluginDiscoveryResult

__all__ = (
    "identify_and_log_removed_models",
    "process_model_removals_in_db",
)

LOGGER_NAME = "SoAI.models.discovery.removal_processing"


def _can_remove_model(
    snapshot: ModelDiscoverySnapshot,
    record: JSONDict,
    configured: set[str],
    configured_ids: set[str],
    legacy_roots: set[str],
) -> bool:
    if not snapshot.inventory_complete and not snapshot.scanned_roots:
        return False
    if is_provider_backed_model(record):
        return (
            snapshot.inventory_complete
            and record.get("provider_id") in snapshot.provider_configuration_fingerprints
        )
    roots = snapshot.storage_root_fingerprints
    if roots is not None:
        if (
            roots
            and snapshot.configured_storage_roots is not None
            and storage_root_was_removed(configured, configured_ids, record)
        ):
            return True
        root = configured_storage_root(record, configured)
        return root is not None and scanned_storage_owns_model(roots, root, record, legacy_roots)
    if snapshot.inventory_complete:
        return True
    path = record.get("path") or record.get("file_path")
    return isinstance(path, str) and any(
        is_path_inside_directory(root, path) for root in snapshot.scanned_roots
    )


def identify_and_log_removed_models(
    discovered_data: dict[str, PluginDiscoveryResult],
    existing_models_by_plugin: dict[str, dict[str, JSONDict]],
    all_discovered_universal_ids_by_plugin: dict[str, set[str]],
    startup_discovery_complete: bool,
) -> list[str]:
    if not startup_discovery_complete or not all_discovered_universal_ids_by_plugin:
        return []
    removed_universal_ids: list[str] = []
    for plugin_name, discovery_result in discovered_data.items():
        provider_catalog_only = isinstance(discovery_result, ProviderCatalogDiscovery) or (
            isinstance(discovery_result, ModelDiscoverySnapshot)
            and discovery_result.provider_catalog_only
        )
        models = (
            discovery_result.models
            if isinstance(discovery_result, ProviderCatalogDiscovery | ModelDiscoverySnapshot)
            else discovery_result
        )
        if not isinstance(models, dict) or (
            not models
            and not isinstance(discovery_result, ProviderCatalogDiscovery | ModelDiscoverySnapshot)
        ):
            continue
        snapshot = (
            discovery_result if isinstance(discovery_result, ModelDiscoverySnapshot) else None
        )
        configured: set[str] = (
            set(snapshot.configured_storage_roots or snapshot.storage_root_fingerprints or ())
            if snapshot is not None
            else set()
        )
        configured_ids = {model_discovery_artifact_id(root) for root in configured}
        previous = existing_models_by_plugin.get(plugin_name, {})
        legacy_roots: set[str] = (
            corroborated_legacy_roots(
                snapshot.models, previous, snapshot.storage_root_fingerprints, configured
            )
            if snapshot is not None and snapshot.storage_root_fingerprints
            else set()
        )
        removed_universal_ids.extend(
            {
                universal_id
                for model_record in previous.values()
                if isinstance((universal_id := model_record.get("universal_id")), str)
                and (not provider_catalog_only or is_provider_backed_model(model_record))
                and (
                    snapshot is None
                    or _can_remove_model(
                        snapshot, model_record, configured, configured_ids, legacy_roots
                    )
                )
            }
            - all_discovered_universal_ids_by_plugin.get(plugin_name, set()),
        )
    return removed_universal_ids


async def process_model_removals_in_db(
    removed_universal_ids: list[str],
    database_models: DatabaseModelsProtocol,
    metrics: MetricsManagerProtocol,
) -> None:
    logger = get_logger(LOGGER_NAME)
    ordered_universal_ids = sorted(set(removed_universal_ids))
    logger.debug(
        "Removing %s stale model records from the database.",
        len(ordered_universal_ids),
    )
    metrics.increment_counter(
        "model_manager",
        "models_removed",
        value=len(ordered_universal_ids),
    )
    if not ordered_universal_ids:
        return
    deleted_count = await database_models.delete_models_by_ids(ordered_universal_ids)
    if deleted_count != len(ordered_universal_ids):
        remaining_models = await database_models.get_models_info(ordered_universal_ids)
        if not remaining_models:
            return
        raise StateError(
            "Failed to delete all stale models from database.",
            operation="models.discovery.process_model_removals_in_db",
            details={
                "requested_count": len(ordered_universal_ids),
                "deleted_count": deleted_count,
                "remaining_universal_ids": sorted(remaining_models),
            },
        )
