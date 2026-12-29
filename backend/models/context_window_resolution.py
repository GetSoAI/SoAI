"""SoAI - Context window token resolution for models [backend/models/context_window_resolution.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from core.models.context_window import (
    PARAMETER_SEMANTIC_ROLE_CONTEXT_WINDOW,
    coerce_positive_context_tokens,
)
from core.models.parameter_schema_contract import (
    definition_has_default,
    resolve_semantic_parameter_name,
)
from core.validation.strings import coerce_optional_trimmed_str

if TYPE_CHECKING:
    from core.models.external_provider_record import (
        ExternalProviderInternalRecord,
        ExternalProviderRecord,
    )
    from core.models.protocols import ParameterManagerProtocol
    from core.models.protocols_database import DatabaseModelsProtocol
    from core.types.json import JSONDict

    type PluginContextBinding = tuple[str | None, int | None]

__all__ = (
    "resolve_context_window_for_model",
    "resolve_context_windows_for_models",
)


async def resolve_context_window_for_model(
    *,
    model_data: JSONDict,
    database_models: DatabaseModelsProtocol,
    param_manager: ParameterManagerProtocol,
    provider_record: (
        ExternalProviderRecord | ExternalProviderInternalRecord | JSONDict | None
    ) = None,
    plugin_context_cache: dict[str, PluginContextBinding] | None = None,
    effective_parameters: JSONDict | None = None,
) -> int | None:
    plugin_name = coerce_optional_trimmed_str(model_data.get("plugin"))
    binding = (
        await _resolve_plugin_context_binding(
            plugin_name=plugin_name,
            param_manager=param_manager,
            plugin_context_cache=plugin_context_cache,
        )
        if plugin_name
        else (None, None)
    )
    parameter_name, _ = binding
    if (
        parameter_name
        and effective_parameters is not None
        and parameter_name in effective_parameters
    ):
        return coerce_positive_context_tokens(effective_parameters[parameter_name])

    universal_id = coerce_optional_trimmed_str(model_data.get("universal_id"))
    saved = (
        await database_models.get_model_custom_parameters(universal_id)
        if parameter_name and universal_id and effective_parameters is None
        else {}
    )
    return _resolve_context_tokens(model_data, provider_record, binding, saved)


def _resolve_context_tokens(
    model_data: JSONDict,
    provider_record: ExternalProviderInternalRecord | ExternalProviderRecord | JSONDict | None,
    binding: PluginContextBinding,
    saved_parameters: JSONDict,
) -> int | None:
    parameter_name, default_tokens = binding
    if parameter_name and (
        saved_tokens := coerce_positive_context_tokens(saved_parameters.get(parameter_name))
    ):
        return saved_tokens
    if model_tokens := coerce_positive_context_tokens(model_data.get("context_window_tokens")):
        return model_tokens
    if provider_record is not None and (
        provider_tokens := coerce_positive_context_tokens(
            provider_record.get("context_window_tokens")
        )
    ):
        return provider_tokens
    return default_tokens


async def resolve_context_windows_for_models(
    *,
    model_rows: list[JSONDict],
    provider_map: Mapping[str, JSONDict],
    database_models: DatabaseModelsProtocol,
    param_manager: ParameterManagerProtocol,
) -> dict[str, int]:
    bindings: dict[str, PluginContextBinding] = {}
    candidates: list[tuple[str, JSONDict, PluginContextBinding]] = []
    parameter_ids: dict[str, None] = {}
    for model_data in model_rows:
        universal_id = coerce_optional_trimmed_str(model_data.get("universal_id"))
        if not universal_id:
            continue
        plugin_name = coerce_optional_trimmed_str(model_data.get("plugin"))
        binding = (
            await _resolve_plugin_context_binding(
                plugin_name=plugin_name, param_manager=param_manager, plugin_context_cache=bindings
            )
            if plugin_name
            else (None, None)
        )
        candidates.append((universal_id, model_data, binding))
        if binding[0]:
            parameter_ids[universal_id] = None

    saved = (
        await database_models.get_model_custom_parameters_batch(list(parameter_ids))
        if parameter_ids
        else {}
    )
    resolved: dict[str, int] = {}
    for universal_id, model_data, binding in candidates:
        provider_id = coerce_optional_trimmed_str(model_data.get("provider_id"))
        context_tokens = _resolve_context_tokens(
            model_data,
            provider_map.get(provider_id) if provider_id else None,
            binding,
            saved.get(universal_id, {}),
        )
        if context_tokens is not None:
            resolved[universal_id] = context_tokens
    return resolved


async def _resolve_plugin_context_binding(
    *,
    plugin_name: str,
    param_manager: ParameterManagerProtocol,
    plugin_context_cache: dict[str, PluginContextBinding] | None,
) -> PluginContextBinding:
    if plugin_context_cache is not None and plugin_name in plugin_context_cache:
        return plugin_context_cache[plugin_name]
    raw_schema = await param_manager.get_all_parameters_for_plugin(plugin_name)
    schema: dict[str, JSONDict] = {
        name: definition
        for name, definition in raw_schema.items()
        if isinstance(name, str) and isinstance(definition, dict)
    }
    context_parameter_name = resolve_semantic_parameter_name(
        schema,
        PARAMETER_SEMANTIC_ROLE_CONTEXT_WINDOW,
    )
    context_default: int | None = None
    if context_parameter_name:
        definition = schema.get(context_parameter_name)
        if definition is not None and definition_has_default(definition):
            context_default = coerce_positive_context_tokens(definition.get("default"))
    binding: PluginContextBinding = (context_parameter_name, context_default)
    if plugin_context_cache is not None:
        plugin_context_cache[plugin_name] = binding
    return binding
