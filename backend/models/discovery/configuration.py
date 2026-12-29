"""SoAI - Discovery configuration snapshots and admission identities [backend/models/discovery/configuration.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os

from core.errors.exceptions import DurableDeliveryDeferredError, ValidationError
from core.models.capability_inspection import model_capability_inspection_fingerprint
from core.plugins.protocols import PluginManagerProtocol
from core.plugins.runtime_services import PluginPathResolver
from core.serialization.json import normalize_for_json
from core.serialization.sha256_hexdigest import require_canonical_sha256_hexdigest
from core.types.json import JSONDict
from core.validation.record_fields import require_json_object

__all__ = (
    "capture_provider_configuration_identities",
    "load_discovery_configuration",
    "resolve_model_storage_roots",
    "verify_legacy_provider_configuration_identities",
)


def resolve_model_storage_roots(
    manager: PluginManagerProtocol, plugin: str, configuration: JSONDict, declaration: JSONDict
) -> tuple[str, ...]:
    resolver = PluginPathResolver(
        plugin, manager.dependencies.core.config, manager.dependencies.core.files, configuration
    )
    roots: set[str] = set()
    layouts = declaration["layouts"]
    if not isinstance(layouts, list):
        raise ValidationError("Model discovery layouts are invalid.")
    for layout in layouts:
        if not isinstance(layout, dict):
            raise ValidationError("Model discovery layout is invalid.")
        key = layout["roots_key"]
        if key is None or isinstance(key, str) and configuration.get(key) is None:
            roots.add(resolver.models_directory())
        elif isinstance(key, str):
            values = configuration.get(key)
            if isinstance(values, str):
                values = [values]
            if not isinstance(values, list) or any(not isinstance(value, str) for value in values):
                raise ValidationError("Model discovery roots must be paths.")
            for value in values:
                if isinstance(value, str) and value.strip():
                    roots.add(resolver.resolve(value.strip()))
    return tuple(sorted(os.path.normcase(os.path.abspath(root)) for root in roots))


async def capture_provider_configuration_identities(
    manager: PluginManagerProtocol, plugin_name: str
) -> dict[str, str]:
    providers = await manager.dependencies.databases.plugins.list_providers_for_plugin(plugin_name)
    identities: dict[str, str] = {}
    for provider in providers:
        fingerprint = provider.get("configuration_fingerprint")
        if fingerprint is None:
            raise ValidationError("Provider discovery configuration identity is unavailable.")
        identities[provider["id"]] = require_canonical_sha256_hexdigest(
            fingerprint, label="Provider discovery configuration identity"
        )
    return identities


async def verify_legacy_provider_configuration_identities(
    manager: PluginManagerProtocol,
    plugin_name: str,
    identities: dict[str, str],
) -> dict[str, str]:
    if identities:
        current = await capture_provider_configuration_identities(manager, plugin_name)
        if any(current.get(provider) != identity for provider, identity in identities.items()):
            raise DurableDeliveryDeferredError(
                "Provider configuration changed while discovery was inspecting its catalog."
            )
    return identities


async def load_discovery_configuration(
    manager: PluginManagerProtocol, plugin_name: str
) -> tuple[JSONDict, str]:
    raw = await manager.dependencies.infrastructure.config_manager.load_config(
        plugin_name, force_reload=True
    )
    configuration = (
        require_json_object(
            normalize_for_json(raw),
            label="Plugin discovery configuration",
            build_error=ValidationError,
            invalid_message="Plugin discovery configuration must be a JSON object.",
        )
        if raw is not None
        else {}
    )
    fingerprint = model_capability_inspection_fingerprint(
        {
            "configuration": configuration,
            "models_root": manager.dependencies.core.config.require_str(
                "MODELS.MANAGER.PATHS.MODELS"
            ),
        }
    )
    return configuration, fingerprint
