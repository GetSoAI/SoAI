"""SoAI - Marking plugins incompatible and propagating incompatibility [backend/plugins/loader/incompatibility.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exception_logging import log_exception
from core.errors.exceptions import StateError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.logging.trace import get_logger
from core.plugins.errors import PluginIncompatibleError
from core.state.compatibility import CompatibilityInfo, IncompatibilityReason
from core.state.state_names import PLUGIN_STATE_INCOMPATIBLE, PLUGIN_STATE_NOT_DETECTED
from plugins.identity import normalize_plugin_display_name
from plugins.loader.record_data import build_plugin_record_data
from plugins.manager.alias_map import update_alias_map
from plugins.manager.instances import clear_loaded_plugin_state
from plugins.protocols_internal.runtime.internal_protocols import (
    PluginManagerRuntimeProtocol,
)
from plugins.state.compatibility import build_compatibility_info
from plugins.state.publication_wait import wait_for_plugin_state_publication
from plugins.state.transition_logging import log_skipped_same_state_transition

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from core.plugins.protocols_instance import PluginInstanceProtocol
    from core.state.state_names import PluginRuntimeStateName
    from core.types.json import JSONDict
    from plugins.package_audit import PluginPackageAudit

__all__ = (
    "handle_incompatible_plugin",
    "handle_plugin_compatibility_failure",
    "handle_unreadable_plugin",
    "propagate_incompatibility_to_dependents",
)

LOGGER_NAME = "SoAI.plugins.loader.incompatibility"
OPERATION = "plugin_loader.handle_incompatible_plugin"
OPERATION_PLUGIN_MANIFEST_EXTRACTION = "plugins.loader.incompatibility.extract_plugin_manifest"


async def handle_incompatible_plugin(
    manager: PluginManagerRuntimeProtocol,
    error: PluginIncompatibleError,
    *,
    plugin_data_override: JSONDict | None = None,
    package_audit: PluginPackageAudit | None = None,
) -> None:
    plugin_name = error.plugin_name
    if plugin_data_override is None:
        raise StateError(
            f"Cannot persist incompatibility for '{plugin_name}' without plugin metadata."
        )
    expected_instance = manager.state.catalog.loaded_plugin_instances.get(plugin_name)
    plugin_data = await build_plugin_record_data(
        manager,
        plugin_name,
        plugin_data_override=plugin_data_override,
        package_audit=package_audit,
    )

    async def persist() -> None:
        await manager.dependencies.databases.plugins.add_or_update_plugin(
            plugin_data,
            state=PLUGIN_STATE_INCOMPATIBLE,
            incompatibility=error.compatibility,
            override=error.compatibility.is_overridden,
        )

    await _publish_incompatibility(
        manager,
        error,
        expected_instance,
        persist,
        normalize_plugin_display_name(plugin_name, plugin_data),
    )


async def handle_unreadable_plugin(
    manager: PluginManagerRuntimeProtocol, error: PluginIncompatibleError
) -> None:
    plugin_name = error.plugin_name
    plugins = manager.dependencies.databases.plugins
    if await plugins.get_plugin_state(plugin_name) is None:
        get_logger(LOGGER_NAME).warning(
            "Plugin file '%s' is unusable: %s", plugin_name, error.compatibility.message
        )
        return

    async def persist() -> None:
        await plugins.set_incompatibility(plugin_name, error.compatibility)

    await _publish_incompatibility(
        manager,
        error,
        manager.state.catalog.loaded_plugin_instances.get(plugin_name),
        persist,
        None,
    )


async def _publish_incompatibility(
    manager: PluginManagerRuntimeProtocol,
    error: PluginIncompatibleError,
    expected_instance: PluginInstanceProtocol | None,
    persist: Callable[[], Awaitable[None]],
    display_name: str | None,
) -> None:
    logger = get_logger(LOGGER_NAME)
    plugin_name = error.plugin_name
    message = error.compatibility.message or "Plugin marked as incompatible."
    async with manager.state.locks.load_lock:
        if manager.state.catalog.loaded_plugin_instances.get(plugin_name) is not expected_instance:
            return
        await persist()
    if expected_instance is not None:
        await clear_loaded_plugin_state(manager, plugin_name, expected_instance=expected_instance)
    receipt = None
    async with manager.state.locks.load_lock:
        if plugin_name in manager.state.catalog.loaded_plugin_instances:
            return
        if display_name is not None:
            async with manager.state.validation.display_name_cache_lock:
                manager.state.validation.display_name_cache[plugin_name] = display_name
        previous_state: PluginRuntimeStateName = PLUGIN_STATE_NOT_DETECTED
        if manager.dependencies.infrastructure.state_aggregator is not None:
            try:
                previous_state = (
                    await manager.dependencies.infrastructure.state_aggregator.get_plugin_status(
                        plugin_name,
                    )
                )
            except RECOVERABLE_EXCEPTIONS as exception:
                log_exception(
                    logger,
                    exception,
                    message="Failed to retrieve previous state for plugin",
                    operation=OPERATION,
                    details={"plugin_name": plugin_name},
                    level="warning",
                )
            await manager.dependencies.infrastructure.state_aggregator.clear_purged_status(
                plugin_name
            )
        if previous_state != PLUGIN_STATE_INCOMPATIBLE:
            try:
                receipt = await manager.transition_plugin_manager_state(
                    plugin_name,
                    PLUGIN_STATE_INCOMPATIBLE,
                    message,
                )
            except RECOVERABLE_EXCEPTIONS as exception:
                log_exception(
                    logger,
                    exception,
                    message="Failed to publish installation state change for incompatible plugin",
                    operation=OPERATION,
                    details={"plugin_name": plugin_name},
                    level="warning",
                )
        else:
            log_skipped_same_state_transition(
                logger,
                plugin_name,
                previous_state,
                PLUGIN_STATE_INCOMPATIBLE,
            )
    if receipt is not None:
        try:
            await wait_for_plugin_state_publication(receipt)
        except RECOVERABLE_EXCEPTIONS as exception:
            log_exception(
                logger,
                exception,
                message="Failed to publish installation state change for incompatible plugin",
                operation=OPERATION,
                details={"plugin_name": plugin_name},
                level="warning",
            )
    await update_alias_map(manager)
    logger.warning("Plugin '%s' is incompatible: %s", plugin_name, message)


async def handle_plugin_compatibility_failure(
    manager: PluginManagerRuntimeProtocol,
    plugin_name: str,
    compatibility: CompatibilityInfo,
    *,
    plugin_class_name: str | None,
    plugin_data_override: JSONDict,
    package_audit: PluginPackageAudit | None = None,
) -> None:
    await handle_incompatible_plugin(
        manager,
        PluginIncompatibleError(
            plugin_name,
            compatibility,
            plugin_class_name=plugin_class_name,
        ),
        plugin_data_override=plugin_data_override,
        package_audit=package_audit,
    )


async def propagate_incompatibility_to_dependents(
    manager: PluginManagerRuntimeProtocol,
    initially_incompatible_plugins: set[str],
    class_names_by_plugin: dict[str, str | None],
    declared_dependencies_by_plugin: dict[str, list[str]],
) -> set[str]:
    all_incompatible_plugins = set(initially_incompatible_plugins)
    plugins_to_propagate = set(initially_incompatible_plugins)

    while plugins_to_propagate:
        newly_incompatible: set[str] = set()
        for (
            plugin_name,
            declared_dependencies,
        ) in declared_dependencies_by_plugin.items():
            if plugin_name in all_incompatible_plugins:
                continue
            incompatible_dependencies = [
                dependency_name
                for dependency_name in declared_dependencies
                if dependency_name in plugins_to_propagate
            ]
            if incompatible_dependencies:
                newly_incompatible.add(plugin_name)
                compatibility = build_compatibility_info(
                    IncompatibilityReason.DEPENDENCY_MISSING,
                    f"Depends on incompatible plugin(s): {', '.join(sorted(incompatible_dependencies))}.",
                    {
                        "missing_dependencies": sorted(incompatible_dependencies),
                        "declared_dependencies": sorted(declared_dependencies),
                    },
                    False,
                )
                await handle_plugin_compatibility_failure(
                    manager,
                    plugin_name,
                    compatibility,
                    plugin_class_name=class_names_by_plugin.get(plugin_name),
                    plugin_data_override=await build_plugin_record_data(
                        manager,
                        plugin_name,
                        operation=OPERATION_PLUGIN_MANIFEST_EXTRACTION,
                        error_message=(
                            "Cannot persist incompatibility for plugin: manifest could not be read "
                            "(non-critical)."
                        ),
                    ),
                )
        all_incompatible_plugins.update(newly_incompatible)
        plugins_to_propagate = newly_incompatible

    return all_incompatible_plugins
