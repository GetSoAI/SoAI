"""SoAI - Plugin discovery invocation and report settlement [backend/models/discovery/provider_invocation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable
from dataclasses import replace
from threading import Event, get_ident
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup, wait_for_task_completion
from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exceptions import SoAITimeoutError
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.logging.trace import get_logger
from core.models.artifact_observation import model_discovery_artifact_id
from core.models.discovery_budget import MODEL_DISCOVERY_TIMEOUT_MESSAGE
from core.models.discovery_context import ModelDiscoveryContext
from core.models.discovery_report import ModelDiscoveryReport
from core.models.discovery_snapshot import ModelDiscoverySnapshot
from core.models.execution_declarations import validate_model_execution_declarations
from core.models.provider_backing import get_model_provider_id
from core.plugins.protocols import PluginManagerProtocol
from core.plugins.protocols_lifecycle import PluginDiscoveryOperationProtocol
from core.timing.monotonic import monotonic_ms
from core.types.json import JSONDict
from core.types.json_value import filter_json_mapping
from models.discovery.artifact_reconciliation import local_model_artifact_id
from models.discovery.configuration import (
    capture_provider_configuration_identities,
    verify_legacy_provider_configuration_identities,
)
from models.discovery.provider_bounded_execution import (
    DiscoveryPassCoordination,
    PluginCheckFailure,
    PluginCheckSuccess,
    PluginCheckUnchanged,
    ProviderCatalogDiscovery,
)
from models.discovery.provider_execution import discovery_check_failure, release_discovery_plugin

if TYPE_CHECKING:
    from models.discovery.provider_bounded_execution import PluginDiscoveryResult

    type ProviderScanResult = tuple[
        dict[str, JSONDict] | ModelDiscoverySnapshot | None, dict[str, str] | None
    ] | PluginCheckFailure

__all__ = ("discover_plugin_models",)

LOGGER_NAME = "SoAI.models.discovery.provider_invocation"
OPERATION_MODEL_DISCOVERY_RUN_DISCOVERY_PROVIDERS_DISCOVER_PLUGIN = "models.discovery.invoke_plugin"


async def _call_plugin_provider(
    plugin_check: PluginCheckSuccess,
    coordination: DiscoveryPassCoordination,
    admit: Callable[[], ModelDiscoveryContext | None],
    plugin_manager: PluginManagerProtocol,
) -> ProviderScanResult:
    async with coordination.provider_permits:
        discovery_context = admit()
        started_ms = monotonic_ms()
        identities: dict[str, str] | None = None
        if plugin_check.supports_provider_catalog or plugin_check.provider_catalog_only:
            try:
                identities = await capture_provider_configuration_identities(
                    plugin_manager, plugin_check.plugin_name
                )
            except HANDLED_RUNTIME_EXCEPTIONS as exception:
                return PluginCheckFailure(plugin_check.plugin_name, exception)
        existing_models = coordination.models_for_inspection(
            plugin_check.plugin_name, plugin_check.inspection_identity
        )
        if discovery_context is None:
            response = await plugin_check.instance.discover_models(existing_models=existing_models)
        else:
            response = await plugin_check.instance.discover_models(
                existing_models=existing_models, discovery_context=discovery_context
            )
        models = response.models if isinstance(response, ModelDiscoverySnapshot) else response
        if isinstance(models, dict):
            validate_model_execution_declarations(models)
            _stamp_plugin_inspection_identity(models, plugin_check.inspection_identity)
        fingerprints = None
        if identities is not None and isinstance(response, dict):
            try:
                fingerprints = await verify_legacy_provider_configuration_identities(
                    plugin_manager, plugin_check.plugin_name, identities
                )
            except HANDLED_RUNTIME_EXCEPTIONS as exception:
                return PluginCheckFailure(plugin_check.plugin_name, exception)
        get_logger(LOGGER_NAME).debug(
            "Model discovery provider '%s' completed in %sms.",
            plugin_check.plugin_name,
            monotonic_ms() - started_ms,
        )
        return response, fingerprints


def _stamp_plugin_inspection_identity(models: dict[str, JSONDict], identity: str | None) -> None:
    if identity is None:
        return
    for model in models.values():
        inspection = model.get("capability_inspection")
        if isinstance(inspection, dict):
            model["capability_inspection"] = {**inspection, "plugin_identity": identity}


def _settle_provider_result(
    provider_task: asyncio.Task[ProviderScanResult],
    plugin_name: str,
    operation: PluginDiscoveryOperationProtocol,
    *,
    provider_catalog_only: bool = False,
) -> PluginDiscoveryResult:
    if operation.superseded:
        if not provider_task.cancelled() and provider_task.exception() is not None:
            operation.record_cleanup_failure()
        return PluginCheckUnchanged(plugin_name=plugin_name)
    if provider_task.cancelled():
        raise asyncio.CancelledError()
    provider_exception = provider_task.exception()
    if isinstance(provider_exception, HANDLED_RUNTIME_EXCEPTIONS):
        return coerce_to_soai_error(
            provider_exception,
            operation=OPERATION_MODEL_DISCOVERY_RUN_DISCOVERY_PROVIDERS_DISCOVER_PLUGIN,
        )
    completed = provider_task.result()
    if isinstance(completed, PluginCheckFailure):
        return completed
    response, fingerprints = completed
    if isinstance(response, ModelDiscoverySnapshot):
        return replace(
            response, provider_catalog_only=provider_catalog_only or response.provider_catalog_only
        )
    if not isinstance(response, dict):
        return response
    normalized_models: dict[str, JSONDict] = {}
    for model_id, model_info in response.items():
        if not isinstance(model_id, str) or not isinstance(model_info, dict):
            continue
        provider_id = get_model_provider_id(model_info)
        if fingerprints is not None and provider_id is not None and provider_id not in fingerprints:
            continue
        if not provider_catalog_only or provider_id is not None:
            normalized_models[model_id] = filter_json_mapping(model_info)
    if fingerprints:
        return ModelDiscoverySnapshot(
            normalized_models,
            fingerprints,
            provider_catalog_only=provider_catalog_only,
            inventory_complete=bool(normalized_models),
        )
    if provider_catalog_only and normalized_models:
        return ProviderCatalogDiscovery(normalized_models)
    return normalized_models


async def discover_plugin_models(
    plugin_check: PluginCheckSuccess,
    operation: PluginDiscoveryOperationProtocol,
    coordination: DiscoveryPassCoordination,
    plugin_manager: PluginManagerProtocol,
    *,
    report: Callable[[ModelDiscoveryReport], Awaitable[None]] | None = None,
) -> PluginDiscoveryResult:
    declaration = plugin_check.discovery_declaration
    discovery_context: ModelDiscoveryContext | None = None
    deadline: MonotonicDeadline | None = None
    admitted = asyncio.Event()
    last_sequence = 0
    incomplete_artifact_outcomes: dict[str, str] = {}
    artifact_bindings: dict[str, str] = {}
    rejected_provider_artifacts: dict[str, str] = {}

    async def emit(payload: JSONDict) -> None:
        nonlocal last_sequence
        observation = ModelDiscoveryReport.from_dict(payload)
        if (
            operation.superseded
            or observation.sequence <= last_sequence
            or (discovery_context is not None and discovery_context.cancellation_event.is_set())
        ):
            return
        last_sequence = observation.sequence
        if discovery_context is not None:
            discovery_context.observe(observation)
        if observation.type == "ready":
            incomplete_artifact_outcomes.pop(observation.artifact_path, None)
        elif observation.type in {"candidate", "rejected"}:
            incomplete_artifact_outcomes[observation.artifact_path] = observation.type
        if observation.type == "rejected" and observation.provider_configuration_fingerprints:
            artifact_id = model_discovery_artifact_id(observation.artifact_path)
            rejected_provider_artifacts.update(
                dict.fromkeys(observation.provider_configuration_fingerprints, artifact_id)
            )
        if observation.snapshot is not None:
            validate_model_execution_declarations(observation.snapshot.models)
            artifact_id = model_discovery_artifact_id(observation.artifact_path)
            for model_id, record in observation.snapshot.models.items():
                record["discovery_artifact_id"] = artifact_id
                artifact_bindings[model_id] = artifact_id
            _stamp_plugin_inspection_identity(
                observation.snapshot.models, plugin_check.inspection_identity
            )
        if report is not None:
            await report(observation)

    def admit() -> ModelDiscoveryContext | None:
        nonlocal deadline, discovery_context
        deadline = deadline_after(coordination.provider_timeout_seconds)
        if declaration is not None and declaration.get("incremental") is True:
            discovery_context = ModelDiscoveryContext(
                emit,
                Event(),
                deadline,
                asyncio.get_running_loop(),
                get_ident(),
                invalidated_paths=coordination.invalidated_paths.get(plugin_check.plugin_name, ()),
            )
        admitted.set()
        return discovery_context

    provider_task = create_ephemeral_task(
        _call_plugin_provider(plugin_check, coordination, admit, plugin_manager),
        name=f"model-discovery-provider-{plugin_check.plugin_name}",
    )
    provider_task.add_done_callback(lambda _task: admitted.set())
    if not operation.begin_provider_phase(provider_task.cancel):
        provider_task.cancel()

    async def finish_provider() -> None:
        if discovery_context is not None:
            discovery_context.cancellation_event.set()
        if not provider_task.done():
            provider_task.cancel()
        await wait_for_task_completion(provider_task, retain_resources_until_complete=True)
        await release_discovery_plugin(plugin_check)

    cleanup_task: asyncio.Task[None] | None = None
    try:
        await admitted.wait()
        while deadline is not None and not provider_task.done():
            remaining = deadline.remaining_seconds()
            if discovery_context is not None:
                remaining = min(
                    discovery_context.deadline.remaining_seconds(),
                    discovery_context.budget.inactivity_deadline.remaining_seconds(),
                )
            if remaining <= 0:
                if discovery_context is not None:
                    discovery_context.cancellation_event.set()
                error = SoAITimeoutError(
                    MODEL_DISCOVERY_TIMEOUT_MESSAGE,
                    operation=OPERATION_MODEL_DISCOVERY_RUN_DISCOVERY_PROVIDERS_DISCOVER_PLUGIN,
                )
                error.public_message = MODEL_DISCOVERY_TIMEOUT_MESSAGE
                cleanup_task = create_ephemeral_task(
                    finish_provider(),
                    name=f"model-discovery-cleanup-{plugin_check.plugin_name}",
                    log_exceptions=False,
                )
                return PluginCheckFailure(plugin_check.plugin_name, error, cleanup_task)
            await asyncio.wait({provider_task}, timeout=remaining)
    finally:
        if cleanup_task is None:
            await uncancel_then_cleanup(finish_provider(), retain_resources_until_complete=True)
    result = _settle_provider_result(
        provider_task,
        plugin_check.plugin_name,
        operation,
        provider_catalog_only=plugin_check.provider_catalog_only,
    )
    if discovery_context is None:
        if not isinstance(result, Exception):
            return result
        failure = discovery_check_failure(plugin_check.plugin_name, result)
        return failure if failure.retryable else result
    models = result.models if isinstance(result, ModelDiscoverySnapshot) else result
    if isinstance(models, dict):
        for model_id, record in models.items():
            provider_id = get_model_provider_id(record)
            if artifact_id := artifact_bindings.get(model_id) or (
                rejected_provider_artifacts.get(provider_id) if provider_id is not None else None
            ):
                record["discovery_artifact_id"] = artifact_id
    if isinstance(result, Exception):
        return PluginCheckFailure(plugin_check.plugin_name, result)
    if operation.superseded:
        return result
    for artifact_path, outcome in sorted(incomplete_artifact_outcomes.items()):
        if outcome == "candidate" and report is not None:
            last_sequence += 1
            await report(
                ModelDiscoveryReport.from_dict(
                    {
                        "type": "rejected",
                        "sequence": last_sequence,
                        "artifact_path": artifact_path,
                        "reason": "inspection_incomplete",
                    }
                )
            )
    unresolved_artifacts = {
        model_discovery_artifact_id(path)
        for path in incomplete_artifact_outcomes
        if os.path.isabs(path)
    }
    if not incomplete_artifact_outcomes:
        return result
    if isinstance(result, ModelDiscoverySnapshot):
        snapshot = result
    elif isinstance(result, dict):
        snapshot = ModelDiscoverySnapshot(result, {}, inventory_complete=bool(result))
    else:
        return result
    retained = set(snapshot.retained_model_ids)
    for model_id, record in coordination.existing_models.get(plugin_check.plugin_name, {}).items():
        if local_model_artifact_id(record) in unresolved_artifacts:
            retained.add(model_id)
    models = {
        model_id: record
        for model_id, record in snapshot.models.items()
        if model_id not in retained or local_model_artifact_id(record) not in unresolved_artifacts
    }
    return replace(snapshot, models=models, retained_model_ids=tuple(sorted(retained)))
