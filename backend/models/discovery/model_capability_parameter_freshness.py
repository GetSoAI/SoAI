"""SoAI - Model capability discovery parameter freshness [backend/models/discovery/model_capability_parameter_freshness.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exceptions import StateError
from core.models.capability_inspection import model_capability_inspection_fingerprint
from core.models.model_info_fields import coerce_plugin_name
from core.types.json import JSONDict

if TYPE_CHECKING:
    from models.discovery.dependencies import ModelDiscoveryUpdateDependencies

__all__ = ("exclude_stale_model_capability_updates",)


async def exclude_stale_model_capability_updates(
    deps: ModelDiscoveryUpdateDependencies,
    models_to_upsert: list[JSONDict],
) -> list[JSONDict]:
    parameter_fingerprints: dict[str, str] = {}
    universal_ids: list[str] = []
    for model in models_to_upsert:
        universal_id = model.get("universal_id")
        inspection = model.get("capability_inspection")
        fingerprint = (
            inspection.get("discovery_parameters_fingerprint")
            if isinstance(inspection, dict)
            else None
        )
        if isinstance(universal_id, str) and isinstance(fingerprint, str):
            universal_ids.append(universal_id)
            parameter_fingerprints[universal_id] = fingerprint
    if not universal_ids:
        return models_to_upsert
    current_parameters = await deps.database_models.get_model_custom_parameters_batch(universal_ids)
    stale_universal_ids = {
        universal_id
        for universal_id, expected_fingerprint in parameter_fingerprints.items()
        if model_capability_inspection_fingerprint(current_parameters.get(universal_id, {}))
        != expected_fingerprint
    }
    stale_plugins: set[str] = set()
    for model in models_to_upsert:
        if model.get("universal_id") not in stale_universal_ids:
            continue
        plugin_name = coerce_plugin_name(model)
        if plugin_name is None:
            raise StateError("A stale model capability profile has no provider identity.")
        stale_plugins.add(plugin_name)
    if stale_plugins:
        deps.request_discovery_retry(sorted(stale_plugins))
    return [
        model for model in models_to_upsert if model.get("universal_id") not in stale_universal_ids
    ]
