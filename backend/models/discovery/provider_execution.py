"""SoAI - Discovery provider execution and failure handling [backend/models/discovery/provider_execution.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Literal

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup, wait_for_task_completion
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.exceptions import InsufficientDiskSpaceError, SoAITimeoutError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.logging.protocols import TraceLogger
from core.logging.trace import get_logger
from core.models.capability_inspection import (
    model_requires_capability_backfill,
    plugin_capability_inspection_identity,
)
from core.models.discovery_declaration import read_plugin_model_discovery_declaration
from core.models.provider_backing import is_provider_backed_model
from core.plugins.catalog_capabilities import plugin_record_supports_model_discovery
from core.plugins.protocols import PluginManagerProtocol
from core.state.protocols import StateAggregatorProtocol
from core.state.provider_backed_availability import (
    PROVIDER_BACKED_IGNORED_PLUGIN_STATES,
)
from core.state.state_names import (
    ORCH_STATE_DISABLED,
    ORCH_STATE_QUARANTINED,
    PLUGIN_STATE_BACKEND_NOT_INSTALLED,
)
from core.state.state_transition_sets import PLUGIN_DISCOVERY_SKIP_STATES
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC
from core.types.json import JSONDict, is_str_list
from core.validation.boolean_coercion import coerce_bool_with_recovery
from core.validation.booleans import parse_bool_flag_or_none, parse_bool_flag_with_default
from models.discovery.configuration import load_discovery_configuration, resolve_model_storage_roots
from models.discovery.provider_bounded_execution import (
    DiscoveryAdmission,
    PluginCheckFailure,
    PluginCheckSuccess,
    PluginCheckUnchanged,
)

__all__ = (
    "DiscoveryProviderContext",
    "discovery_check_failure",
    "release_discovery_plugin",
    "run_plugin_precheck",
)

LOGGER_NAME = "SoAI.models.discovery.provider_execution"
OPERATION_MODEL_DISCOVERY_RUN_DISCOVERY_PROVIDERS_CHECK_PLUGIN = (
    "model_discovery.run_discovery_providers.check_plugin"
)
OPERATION_MODEL_DISCOVERY_PLUGIN_PERSISTENCE = "model_discovery.plugin_persistence"


OPERATION_MODEL_DISCOVERY_RELEASE_DISCOVERY_PLUGIN = "models.discovery.release_plugin"


SKIP_STATES = PLUGIN_DISCOVERY_SKIP_STATES

if TYPE_CHECKING:
    type PluginPrecheckResult = (
        PluginCheckSuccess
        | PluginCheckFailure
        | PluginCheckUnchanged
        | Exception
        | Literal[DiscoveryAdmission.DOWNLOAD_PENDING]
        | None
    )


@dataclass(frozen=True, slots=True)
class DiscoveryProviderContext:
    plugin_manager: PluginManagerProtocol
    state_aggregator: StateAggregatorProtocol
    download_discovery_logged: set[str]
    disabled_discovery_logged: set[str]
    reuse_existing_models_for_unloaded_plugins: bool
    existing_models: dict[str, dict[str, JSONDict]] = field(
        default_factory=dict[str, dict[str, JSONDict]]
    )


def discovery_check_failure(plugin_name: str, exception: Exception) -> PluginCheckFailure:
    error = coerce_to_soai_error(
        exception, operation=OPERATION_MODEL_DISCOVERY_RUN_DISCOVERY_PROVIDERS_CHECK_PLUGIN
    )
    return PluginCheckFailure(
        plugin_name,
        error,
        retryable=error.is_transient or isinstance(exception, OSError | InsufficientDiskSpaceError),
    )


async def release_discovery_plugin(
    plugin_check: PluginCheckSuccess,
) -> None:
    try:
        await uncancel_then_cleanup(
            plugin_check.catalog_use.aclose(),
            retain_resources_until_complete=True,
        )
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        coerced = coerce_to_soai_error(
            exception,
            operation=OPERATION_MODEL_DISCOVERY_RELEASE_DISCOVERY_PLUGIN,
        )
        log_exception(
            get_logger(LOGGER_NAME),
            coerced,
            message="Failed to release short-lived discovery plugin instance.",
            operation=OPERATION_MODEL_DISCOVERY_RELEASE_DISCOVERY_PLUGIN,
            details={"plugin_name": plugin_check.plugin_name},
            level="warning",
        )


async def _get_discovery_plugin_instance(
    plugin_manager: PluginManagerProtocol,
    plugin_name: str,
    logger: TraceLogger,
    *,
    plugin_record: JSONDict | None = None,
    declaration: JSONDict | None = None,
    require_provider_support: bool = False,
) -> PluginCheckSuccess | PluginCheckFailure | None:
    if plugin_record is None:
        plugin_record = await plugin_manager.dependencies.databases.plugins.get_plugin_by_name(
            plugin_name
        )
        if plugin_record is not None:
            declaration = read_plugin_model_discovery_declaration(plugin_record)
    inspection_identity = (
        plugin_capability_inspection_identity(plugin_record) if plugin_record is not None else None
    )
    provider_support = (
        parse_bool_flag_or_none(plugin_record.get("supports_external_providers"))
        if plugin_record is not None
        else None
    )
    if (
        plugin_record is None
        or not plugin_record_supports_model_discovery(plugin_record)
        or (require_provider_support and provider_support is False)
    ) and await plugin_manager.get_plugin_instance(plugin_name) is None:
        logger.debug(
            "Skipping plugin '%s' without an eligible catalog for this discovery pass.", plugin_name
        )
        return None
    catalog_use = AsyncExitStack()
    plugin_instance = await catalog_use.enter_async_context(
        plugin_manager.borrow_model_catalog_plugin(plugin_name, already_serialized=True)
    )
    transferred = False
    try:
        fingerprint: str | None = None
        storage_roots: tuple[str, ...] | None = None
        if declaration is not None and declaration["incremental"] is True:
            async with plugin_manager.dependencies.infrastructure.config_manager.plugin_config_mutation_scope(
                plugin_name, operation="models.discovery.capture_configuration"
            ):
                configuration, fingerprint = await load_discovery_configuration(
                    plugin_manager, plugin_name
                )
                if declaration.get("layouts"):
                    storage_roots = resolve_model_storage_roots(
                        plugin_manager, plugin_name, configuration, declaration
                    )
                if plugin_instance.SUPPORTS_CONFIGURATION:
                    await plugin_instance.refresh_runtime_configuration()
        result = PluginCheckSuccess(
            plugin_name=plugin_name,
            instance=plugin_instance,
            catalog_use=catalog_use,
            inspection_identity=inspection_identity,
            discovery_declaration=declaration,
            configuration_fingerprint=fingerprint,
            configured_storage_roots=storage_roots,
            supports_provider_catalog=provider_support is True,
        )
        transferred = True
        return result
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        return discovery_check_failure(plugin_name, exception)
    finally:
        if not transferred:
            await uncancel_then_cleanup(catalog_use.aclose(), retain_resources_until_complete=True)


async def run_plugin_precheck(
    plugin_name: str,
    context: DiscoveryProviderContext,
) -> PluginPrecheckResult:
    logger = get_logger(LOGGER_NAME)
    plugin_manager = context.plugin_manager
    try:
        if await plugin_manager.is_model_download_in_progress(plugin_name):
            await plugin_manager.mark_discovery_pending_after_download(plugin_name)
            if plugin_name not in context.download_discovery_logged:
                logger.debug(
                    "Skipping discovery for '%s' during active model download.",
                    plugin_name,
                )
                context.download_discovery_logged.add(plugin_name)
            return DiscoveryAdmission.DOWNLOAD_PENDING
        context.download_discovery_logged.discard(plugin_name)
        plugin_state = await context.state_aggregator.get_plugin_status(plugin_name)
        if plugin_state == ORCH_STATE_DISABLED:
            if plugin_name not in context.disabled_discovery_logged:
                logger.debug("Skipping discovery for disabled plugin '%s'.", plugin_name)
                context.disabled_discovery_logged.add(plugin_name)
            return None
        context.disabled_discovery_logged.discard(plugin_name)
        if (
            plugin_state == ORCH_STATE_QUARANTINED
            and await plugin_manager.is_clone_integrity_quarantined(plugin_name)
        ):
            return None
        if context.reuse_existing_models_for_unloaded_plugins:
            plugin_instance = await plugin_manager.get_plugin_instance(plugin_name)
            if plugin_instance is None:
                plugin_record = (
                    await plugin_manager.dependencies.databases.plugins.get_plugin_by_name(
                        plugin_name,
                    )
                )
                if plugin_record is None or not plugin_record_supports_model_discovery(
                    plugin_record,
                ):
                    return None
                persistent = coerce_bool_with_recovery(
                    plugin_record,
                    "persistent",
                    logger=logger,
                    operation=OPERATION_MODEL_DISCOVERY_PLUGIN_PERSISTENCE,
                    default=False,
                )
                identity = plugin_capability_inspection_identity(plugin_record)
                declaration = read_plugin_model_discovery_declaration(plugin_record)
                formats = declaration.get("capability_inspection_formats") if declaration else None
                inspection_formats = frozenset(formats) if is_str_list(formats) else None
                providers = []
                if not persistent and parse_bool_flag_with_default(
                    plugin_record.get("supports_external_providers"), default=False
                ):
                    providers = await plugin_manager.dependencies.databases.plugins.list_providers_for_plugin(
                        plugin_name
                    )
                if (
                    persistent
                    or providers
                    or any(
                        is_provider_backed_model(model)
                        or bool(model.get("remote_host") and model.get("remote_model"))
                        or model_requires_capability_backfill(model, identity, inspection_formats)
                        for model in context.existing_models.get(plugin_name, {}).values()
                    )
                ):
                    return await _get_discovery_plugin_instance(
                        plugin_manager,
                        plugin_name,
                        logger,
                        plugin_record=plugin_record,
                        declaration=declaration,
                    )
                return PluginCheckUnchanged(plugin_name=plugin_name)
        if plugin_state in SKIP_STATES:
            if plugin_state not in PROVIDER_BACKED_IGNORED_PLUGIN_STATES:
                return None
            plugin_success = await _get_discovery_plugin_instance(
                plugin_manager,
                plugin_name,
                logger,
                require_provider_support=True,
            )
            if not isinstance(plugin_success, PluginCheckSuccess):
                return plugin_success
            if plugin_success.instance.SUPPORTS_EXTERNAL_PROVIDERS:
                return replace(
                    plugin_success,
                    provider_catalog_only=plugin_state == PLUGIN_STATE_BACKEND_NOT_INSTALLED,
                    configured_storage_roots=(
                        None
                        if plugin_state == PLUGIN_STATE_BACKEND_NOT_INSTALLED
                        else plugin_success.configured_storage_roots
                    ),
                )
            await uncancel_then_cleanup(
                plugin_success.catalog_use.aclose(), retain_resources_until_complete=True
            )
            return None
        return await _get_discovery_plugin_instance(
            plugin_manager,
            plugin_name,
            logger,
        )
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        failure = discovery_check_failure(plugin_name, exception)
        return failure if failure.retryable else failure.error


async def run_bounded_plugin_precheck(
    plugin_name: str,
    context: DiscoveryProviderContext,
    permits: asyncio.Semaphore,
) -> PluginPrecheckResult:
    started = asyncio.Event()

    async def check() -> PluginPrecheckResult:
        async with permits:
            started.set()
            return await run_plugin_precheck(plugin_name, context)

    task = create_ephemeral_task(check(), name=f"model-discovery-precheck-{plugin_name}")
    transferred = False

    async def cleanup() -> None:
        if not task.done():
            task.cancel()
        await wait_for_task_completion(task, retain_resources_until_complete=True)
        if not task.cancelled():
            result = task.result()
            if isinstance(result, PluginCheckSuccess):
                await result.catalog_use.aclose()

    try:
        await started.wait()
        done, _pending = await asyncio.wait({task}, timeout=INTERACTIVE_TIMEOUT_SEC)
        if done:
            result = await task
            transferred = True
            return result
        cleanup_task = create_ephemeral_task(
            cleanup(), name=f"model-discovery-precheck-cleanup-{plugin_name}", log_exceptions=False
        )
        transferred = True
        message = "Plugin initialization did not complete. Check its status and retry discovery."
        error = SoAITimeoutError(message)
        error.public_message = message
        return PluginCheckFailure(plugin_name, error, cleanup_task, retryable=True)
    finally:
        if not transferred:
            await uncancel_then_cleanup(cleanup(), retain_resources_until_complete=True)
