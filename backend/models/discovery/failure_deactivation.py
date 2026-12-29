"""SoAI - Model deactivation for failed discovery providers [backend/models/discovery/failure_deactivation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.exception_logging import log_exception, log_handled_exception
from core.errors.exceptions import SoAIError
from core.logging.trace import get_logger
from core.metrics.protocols import MetricsManagerProtocol
from core.plugins.protocols import PluginManagerProtocol
from models.discovery.provider_bounded_execution import PluginCheckFailure

if TYPE_CHECKING:
    from core.types.json import JSONDict
    from models.discovery.provider_bounded_execution import PluginDiscoveryResult

__all__ = ("model_ids_for_failed_plugins", "report_discovery_failures")

LOGGER_NAME = "SoAI.models.discovery.failure_deactivation"
OPERATION = "model_discovery.deactivate_models_for_failed_plugins"


def model_ids_for_failed_plugins(
    failed_plugins: set[str], catalog: dict[str, dict[str, JSONDict]]
) -> set[str]:
    return {
        identifier
        for plugin_name in failed_plugins
        for record in catalog.get(plugin_name, {}).values()
        if isinstance((identifier := record.get("universal_id")), str)
    }


def _log_discovery_failure(
    error: Exception,
    *,
    message: str,
    details: JSONDict,
    level: str,
) -> None:
    logger = get_logger(LOGGER_NAME)
    if isinstance(error, SoAIError) and error.is_transient:
        log_handled_exception(
            logger, error, message=message, operation=OPERATION, details=details, level="warning"
        )
        return
    log_exception(logger, error, message=message, operation=OPERATION, details=details, level=level)


async def report_discovery_failures(
    discovered_data: dict[str, PluginDiscoveryResult],
    plugin_manager: PluginManagerProtocol,
    metrics: MetricsManagerProtocol,
) -> None:
    logger = get_logger(LOGGER_NAME)
    for plugin_name, discovery_result in discovered_data.items():
        if isinstance(discovery_result, PluginCheckFailure):
            _log_discovery_failure(
                discovery_result.error,
                message=f"Model discovery for '{plugin_name}' failed. Retaining its admitted catalog.",
                details={
                    "plugin_name": plugin_name,
                    "cleanup_pending": discovery_result.cleanup_task is not None,
                },
                level="warning",
            )
            metrics.increment_counter("model_manager", "discoveries_failed", plugin_name)
            continue
        if isinstance(discovery_result, Exception) or discovery_result is None:
            display_name = await plugin_manager.get_plugin_display_name(plugin_name)
            if isinstance(discovery_result, Exception):
                _log_discovery_failure(
                    discovery_result,
                    message=f"Discovery for '{display_name}' failed. Deactivating associated models.",
                    details={"plugin_name": plugin_name},
                    level="error",
                )
            else:
                logger.warning(
                    "Discovery for '%s' returned None. Deactivating associated models.",
                    display_name,
                )
            metrics.increment_counter("model_manager", "discoveries_failed", plugin_name)
