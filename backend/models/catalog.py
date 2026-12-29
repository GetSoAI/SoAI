"""SoAI - Catalog snapshot for model list building [backend/models/catalog.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.media.built_in_speech_catalog import BUILT_IN_SPEECH_RUNTIME
from core.models.local_catalog import canonical_replacements
from core.models.protocols_database import DatabaseModelsProtocol
from core.orchestrator.routing_config import RoutingConfigHolder, VirtualModelConfig
from core.plugins.protocols import PluginManagerProtocol
from core.plugins.protocols_database import DatabasePluginsProtocol
from core.state.protocols import StateAggregatorProtocol
from core.types.json_value import coerce_json_dict

if TYPE_CHECKING:
    from core.state.protocols import ImmutablePluginStates
    from core.state.state_names import PluginStateName
    from core.types.json import JSONDict

__all__ = (
    "CatalogSnapshot",
    "build_catalog_snapshot",
    "collect_catalog_sources",
)


@dataclass(frozen=True, slots=True)
class CatalogSnapshot:
    plugin_states: ImmutablePluginStates
    state_version: int | None
    database_models: list[JSONDict]
    virtual_models: list[VirtualModelConfig]
    providers_map: dict[str, JSONDict]
    display_name_map: dict[str, str]
    plugin_names: list[str]


async def _canonical_models(
    records: list[JSONDict], database: DatabaseModelsProtocol
) -> list[JSONDict]:
    replacements = canonical_replacements(records)
    if not replacements:
        return records
    hidden = set(replacements.values())
    parameters = await database.get_model_custom_parameters_batch([*replacements, *hidden])
    visible: list[JSONDict] = []
    for record in records:
        identifier = str(record.get("universal_id"))
        if identifier in hidden:
            continue
        previous = replacements.get(identifier)
        if (
            previous
            and parameters.get(previous)
            and parameters[previous] != parameters.get(identifier)
        ):
            visible.append({**record, "conflicting_model_id": previous})
            continue
        visible.append(record)
    return visible


async def collect_catalog_sources(
    database_models: DatabaseModelsProtocol,
    database_plugins: DatabasePluginsProtocol,
    plugin_manager: PluginManagerProtocol,
    routing_config_holder: RoutingConfigHolder,
) -> tuple[
    list[JSONDict],
    list[VirtualModelConfig],
    dict[str, JSONDict],
    dict[str, str],
    list[str],
]:
    models_list, providers = await asyncio.gather(
        database_models.list_model_rows(),
        database_plugins.get_all_external_providers(),
        return_exceptions=False,
    )
    models_list = await _canonical_models(models_list, database_models)
    virtual_models = routing_config_holder.list_virtual_models()
    providers_map: dict[str, JSONDict] = {}
    for provider_entry in providers:
        provider_entry_json = coerce_json_dict(provider_entry)
        if provider_entry_json is None:
            continue
        provider_id = provider_entry_json.get("id")
        provider_name = provider_entry_json.get("name")
        if not isinstance(provider_id, str) or not isinstance(provider_name, str):
            continue
        providers_map[provider_id] = {
            "name": provider_name,
            "api_url": provider_entry_json.get("api_url"),
            "last_status": provider_entry_json.get("last_status"),
            "last_error": provider_entry_json.get("last_error"),
            "last_checked_at_ms": provider_entry_json.get("last_checked_at_ms"),
            "context_window_tokens": provider_entry_json.get("context_window_tokens"),
            "created_at_ms": provider_entry_json.get("created_at_ms"),
        }
    plugin_names: list[str] = sorted(
        list(
            dict.fromkeys(
                plugin_name
                for model_entry in models_list
                if isinstance((plugin_name := model_entry.get("plugin")), str)
            ),
        ),
    )
    display_name_map = (
        await plugin_manager.get_plugin_display_names(plugin_names) if plugin_names else {}
    )
    return (
        models_list,
        virtual_models,
        providers_map,
        display_name_map,
        plugin_names,
    )


async def build_catalog_snapshot(
    *,
    database_models: DatabaseModelsProtocol,
    database_plugins: DatabasePluginsProtocol,
    plugin_manager: PluginManagerProtocol,
    state_aggregator: StateAggregatorProtocol,
    routing_config_holder: RoutingConfigHolder,
    include_state_version: bool,
    speech_runtime_status: PluginStateName,
) -> CatalogSnapshot:
    (
        models_list,
        virtual_models,
        providers_map,
        display_name_map,
        plugin_names,
    ) = await collect_catalog_sources(
        database_models,
        database_plugins,
        plugin_manager,
        routing_config_holder,
    )
    if include_state_version:
        plugin_states, state_version = await state_aggregator.get_all_plugin_states_with_version()
    else:
        plugin_states = await state_aggregator.get_all_plugin_states()
        state_version = None
    if BUILT_IN_SPEECH_RUNTIME in plugin_names:
        plugin_states = {
            **plugin_states,
            BUILT_IN_SPEECH_RUNTIME: {"status": speech_runtime_status},
        }
    return CatalogSnapshot(
        plugin_states=plugin_states,
        state_version=state_version,
        database_models=models_list,
        virtual_models=virtual_models,
        providers_map=providers_map,
        display_name_map=display_name_map,
        plugin_names=plugin_names,
    )
