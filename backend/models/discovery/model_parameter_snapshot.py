"""SoAI - Model parameter snapshots for provider discovery [backend/models/discovery/model_parameter_snapshot.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.types.json import JSONDict
from core.types.json_value import copy_json_dict

if TYPE_CHECKING:
    from models.discovery.dependencies import ModelDiscoveryServiceDependencies

__all__ = ("read_discovery_model_snapshot",)


async def read_discovery_model_snapshot(
    deps: ModelDiscoveryServiceDependencies,
    plugin_name: str | None = None,
) -> dict[str, dict[str, JSONDict]]:
    existing_models = await deps.database_models.get_all_models_by_plugin(plugin_name)
    universal_ids = sorted(
        {
            universal_id
            for models in existing_models.values()
            for model in models.values()
            if isinstance(universal_id := model.get("universal_id"), str)
        }
    )
    model_parameters = (
        await deps.database_models.get_model_custom_parameters_batch(universal_ids)
        if universal_ids
        else {}
    )
    snapshots: dict[str, dict[str, JSONDict]] = {}
    for discovered_plugin_name, models in existing_models.items():
        plugin_snapshots: dict[str, JSONDict] = {}
        for model_id, model in models.items():
            snapshot = dict(model)
            universal_id = model.get("universal_id")
            if isinstance(universal_id, str):
                snapshot["soai_model_parameters"] = copy_json_dict(
                    model_parameters.get(universal_id, {})
                )
            plugin_snapshots[model_id] = snapshot
        snapshots[discovered_plugin_name] = plugin_snapshots
    return snapshots
