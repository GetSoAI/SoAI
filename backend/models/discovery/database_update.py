"""SoAI - Database mutation phase for discovered models [backend/models/discovery/database_update.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import (
    current_task_has_pending_cancellation,
    uncancel_then_cleanup,
)
from core.concurrency.deadlines import deadline_after
from core.database.model_discovery_mutations import ModelDiscoveryCommitOptions
from core.errors.exceptions import SoAIError, StateError
from core.logging.trace import get_logger
from core.models.discovery_snapshot import ModelDiscoverySnapshot
from core.models.model_info_fields import coerce_plugin_name
from core.models.provider_backing import get_model_provider_id
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC
from core.validation.record_fields import require_non_empty_str
from models.catalog_locking import enter_model_record_locks
from models.discovery.configuration import load_discovery_configuration
from models.discovery.failure_deactivation import (
    model_ids_for_failed_plugins,
    report_discovery_failures,
)
from models.discovery.model_capability_parameter_freshness import (
    exclude_stale_model_capability_updates,
)
from models.discovery.provider_bounded_execution import DiscoveryAdmission, PluginCheckFailure
from models.discovery.reconciliation import (
    discovery_deactivations,
    occupied_model_ids,
    scope_provider_inventory,
    settle_provider_commits,
)
from models.discovery.record_preparation import (
    index_model_candidates,
    model_fingerprint_records,
    prepare_model_upserts,
    reconcile_discovery_identity_scopes,
)
from models.discovery.removal_processing import identify_and_log_removed_models
from models.discovery.run import ModelDiscoveryRun
from models.discovery.virtual_model_reconciliation import (
    reconcile_virtual_models_for_removed_universal_ids,
)

if TYPE_CHECKING:
    from core.database.model_discovery_mutations import ModelDiscoveryCommitOutcome
    from core.types.json import JSONDict
    from models.discovery.dependencies import ModelDiscoveryUpdateDependencies
    from models.discovery.provider_bounded_execution import PluginDiscoveryResult
    from models.mutation_notifications import ModelCatalogChangeBatch

__all__ = ("update_discovered_models_in_db",)

LOGGER_NAME = "SoAI.models.discovery.database_update"


async def update_discovered_models_in_db(
    deps: ModelDiscoveryUpdateDependencies,
    discovered_data: dict[str, PluginDiscoveryResult],
    existing_models: dict[str, dict[str, JSONDict]],
    startup_discovery_complete: bool,
    last_model_upsert_fingerprint: str | None,
    *,
    run: ModelDiscoveryRun | None = None,
    catalog_changes: ModelCatalogChangeBatch | None = None,
) -> str | None:
    provider_scope, existing_models = scope_provider_inventory(discovered_data, existing_models)
    indexed_candidates = index_model_candidates(discovered_data, existing_models)
    initial_removed_universal_ids = identify_and_log_removed_models(
        discovered_data,
        existing_models,
        indexed_candidates["all_discovered_universal_ids_by_plugin"],
        startup_discovery_complete,
    )
    failed_plugin_names = {
        plugin_name
        for plugin_name, result in discovered_data.items()
        if isinstance(result, Exception) or result is None
    }
    candidates = indexed_candidates["candidate_records_by_universal_id"]
    lock_universal_ids = set(candidates)
    lock_universal_ids.update(occupied_model_ids(candidates, existing_models))
    lock_universal_ids.update(initial_removed_universal_ids)
    lock_universal_ids.update(discovery_deactivations(discovered_data, candidates, existing_models))
    lock_universal_ids.update(model_ids_for_failed_plugins(failed_plugin_names, existing_models))
    if (
        not lock_universal_ids
        and not failed_plugin_names
        and not any(
            isinstance(result, ModelDiscoverySnapshot) for result in discovered_data.values()
        )
        and not (
            run is not None and set(discovered_data).intersection(run.configuration_fingerprints)
        )
    ):
        await report_discovery_failures(discovered_data, deps.plugin_manager, deps.metrics)
        return last_model_upsert_fingerprint
    async with AsyncExitStack() as committed_effects, AsyncExitStack() as record_lock_stack:
        if run is not None:
            for plugin_name in sorted(
                set(discovered_data).intersection(run.configuration_fingerprints)
            ):
                if run.is_deferred(plugin_name):
                    return last_model_upsert_fingerprint
                try:
                    await record_lock_stack.enter_async_context(
                        deps.plugin_manager.dependencies.infrastructure.config_manager.plugin_config_mutation_scope(
                            plugin_name,
                            operation="models.discovery.commit_configuration",
                            deadline=deadline_after(INTERACTIVE_TIMEOUT_SEC),
                        )
                    )
                    _configuration, configuration_fingerprint = await load_discovery_configuration(
                        deps.plugin_manager, plugin_name
                    )
                except (OSError, SoAIError) as exception:
                    if isinstance(exception, SoAIError) and not exception.is_transient:
                        raise
                    failure = PluginCheckFailure(plugin_name, exception, retryable=True)
                    run.settled(plugin_name, failure, DiscoveryAdmission.ADMITTED)
                    await report_discovery_failures(
                        {plugin_name: failure}, deps.plugin_manager, deps.metrics
                    )
                    return last_model_upsert_fingerprint
                if configuration_fingerprint != run.configuration_fingerprints[plugin_name]:
                    run.defer(plugin_name)
                    deps.request_discovery_retry([plugin_name])
                    return last_model_upsert_fingerprint
        await enter_model_record_locks(
            record_lock_stack,
            deps.model_record_locks,
            lock_universal_ids,
        )
        partial_local_inventory = len(discovered_data) == 1 and all(
            isinstance(result, ModelDiscoverySnapshot) and result.is_partial_local_inventory
            for result in discovered_data.values()
        )
        authoritative_models: dict[str, dict[str, JSONDict]]
        if provider_scope is not None:
            authoritative_models = await deps.database_models.get_models_for_providers(
                *provider_scope
            )
        elif partial_local_inventory:
            authoritative_models = {}
            plugin_name = next(iter(discovered_data))
            records = await deps.database_models.get_models_info(sorted(lock_universal_ids))
            for stored in records.values():
                if coerce_plugin_name(stored) != plugin_name:
                    raise StateError("Stored discovery model belongs to a different plugin scope.")
                model_id = require_non_empty_str(
                    stored.get("model_id"), label="Stored model identity", build_error=StateError
                )
                if plugin_name not in authoritative_models:
                    authoritative_models[plugin_name] = {}
                authoritative_models[plugin_name][model_id] = stored
        else:
            plugin_scope = next(iter(discovered_data)) if len(discovered_data) == 1 else None
            authoritative_models = await deps.database_models.get_all_models_by_plugin(plugin_scope)
        authoritative_candidates = index_model_candidates(discovered_data, authoritative_models)
        authoritative_removals = identify_and_log_removed_models(
            discovered_data,
            authoritative_models,
            authoritative_candidates["all_discovered_universal_ids_by_plugin"],
            startup_discovery_complete,
        )
        filtered_data, excluded_ids, changed_providers = reconcile_discovery_identity_scopes(
            discovered_data,
            indexed_candidates,
            authoritative_candidates,
            existing_models,
            authoritative_models,
            lock_universal_ids,
            authoritative_removals,
        )
        if changed_providers:
            if run is not None:
                for plugin, fingerprints in changed_providers.items():
                    run.reconciliation.supersede(plugin, fingerprints)
            deps.request_discovery_retry(sorted(changed_providers))
            discovered_data = filtered_data
            authoritative_candidates = index_model_candidates(discovered_data, authoritative_models)
        removed_universal_ids = [
            universal_id
            for universal_id in authoritative_removals
            if universal_id not in excluded_ids
        ]
        prepared_updates = prepare_model_upserts(
            authoritative_candidates, authoritative_models, replacing=set(removed_universal_ids)
        )
        models_to_upsert = await exclude_stale_model_capability_updates(
            deps, prepared_updates["models_to_upsert"]
        )
        invalid_ids = discovery_deactivations(
            discovered_data,
            authoritative_candidates["candidate_records_by_universal_id"],
            authoritative_models,
            models_to_upsert,
        )
        invalid_ids.update(model_ids_for_failed_plugins(failed_plugin_names, authoritative_models))
        unlocked_universal_ids = invalid_ids.union(removed_universal_ids) - lock_universal_ids
        if unlocked_universal_ids:
            raise StateError(
                "Model catalog changed while acquiring discovery reconciliation locks.",
                operation="models.discovery.update_discovered_models_in_db",
                details={"unlocked_universal_ids": sorted(unlocked_universal_ids)},
            )
        guarded_snapshots = {
            plugin_name: result
            for plugin_name, result in discovered_data.items()
            if isinstance(result, ModelDiscoverySnapshot)
        }
        if not (
            models_to_upsert
            or removed_universal_ids
            or invalid_ids
            or guarded_snapshots
            or (failed_plugin_names and run is not None and run.task_id is not None)
        ):
            await report_discovery_failures(discovered_data, deps.plugin_manager, deps.metrics)
            return last_model_upsert_fingerprint
        initial_by_id = (
            {
                str(record["universal_id"]): record
                for records in existing_models.values()
                for record in records.values()
            }
            if removed_universal_ids
            else {}
        )
        memberships = (
            await deps.database_models.find_virtual_models_using_universal_ids(
                removed_universal_ids
            )
            if removed_universal_ids
            else {}
        )
        fingerprints = {
            provider_id: fingerprint
            for snapshot in guarded_snapshots.values()
            for provider_id, fingerprint in snapshot.provider_configuration_fingerprints.items()
        }
        authoritative_by_id = {
            str(record["universal_id"]): record
            for records in authoritative_models.values()
            for record in records.values()
        }
        task_id = (
            await run.admit(tuple(prepared_updates["added_universal_ids"]))
            if run is not None
            else None
        )
        options: ModelDiscoveryCommitOptions = {"discovery_task_id": task_id} if task_id else {}
        if invalid_ids:
            options["invalid_universal_ids"] = tuple(sorted(invalid_ids))
        if current_task_has_pending_cancellation():
            raise asyncio.CancelledError()
        outcome = await uncancel_then_cleanup(
            deps.database_models.reconcile_model_discovery(
                models_to_upsert,
                {
                    universal_id: get_model_provider_id(initial_by_id.get(universal_id, {}))
                    or get_model_provider_id(authoritative_by_id[universal_id])
                    for universal_id in removed_universal_ids
                },
                fingerprints,
                **options,
            ),
            retain_resources_until_complete=True,
        )
        if outcome.cancelled and run is not None:
            run.cancel_pending_inspection()
            return last_model_upsert_fingerprint
        if (
            outcome.committed_universal_ids
            or outcome.removed_universal_ids
            or outcome.deactivated_universal_ids
        ):
            committed_effects.push_async_callback(
                uncancel_then_cleanup,
                _finish_catalog_effects(deps, outcome, memberships, catalog_changes),
                propagate_cancellation=True,
                retain_resources_until_complete=True,
            )
        committed_ids = set(outcome.committed_universal_ids)
        models_to_upsert = [
            record for record in models_to_upsert if record["universal_id"] in committed_ids
        ]
        removed_universal_ids = list(outcome.removed_universal_ids)
        retry_plugins = settle_provider_commits(
            guarded_snapshots,
            outcome.superseded_provider_ids,
            run.reconciliation if run is not None else None,
        )
        if retry_plugins:
            deps.request_discovery_retry(retry_plugins)
        if deps.catalog_committed is not None:
            deps.catalog_committed(outcome)
        if removed_universal_ids:
            deps.metrics.increment_counter(
                "model_manager", "models_removed", value=len(removed_universal_ids)
            )
        new_fingerprint = last_model_upsert_fingerprint
        if models_to_upsert:
            logger = get_logger(LOGGER_NAME)
            fingerprint = model_fingerprint_records(models_to_upsert)
            if fingerprint != last_model_upsert_fingerprint:
                logger.debug("Updating/inserting %s model records.", len(models_to_upsert))
            new_fingerprint = fingerprint
            deps.metrics.increment_counter(
                "model_manager", "models_updated", value=len(models_to_upsert)
            )
    await report_discovery_failures(discovered_data, deps.plugin_manager, deps.metrics)
    return new_fingerprint


async def _finish_catalog_effects(
    deps: ModelDiscoveryUpdateDependencies,
    outcome: ModelDiscoveryCommitOutcome,
    memberships: dict[str, list[str]],
    catalog_changes: ModelCatalogChangeBatch | None,
) -> None:
    removed = list(outcome.removed_universal_ids)
    if removed:
        await deps.mutation_effects.invalidate_parameter_cache_for_models(removed)
        await reconcile_virtual_models_for_removed_universal_ids(
            removed,
            deps.database_models,
            deps.virtual_model_get,
            deps.virtual_model_delete,
            deps.virtual_model_update,
            captured_memberships={
                universal_id: memberships.get(universal_id, []) for universal_id in removed
            },
        )
    await deps.mutation_effects.invalidate_all_resolution_cache()
    added = list(outcome.added_universal_ids)
    unavailable = sorted(set(outcome.removed_universal_ids + outcome.deactivated_universal_ids))
    if catalog_changes is not None:
        catalog_changes.record(added, unavailable)
    else:
        await deps.mutation_effects.publish_catalog_changed(
            added_universal_ids=added, removed_universal_ids=unavailable
        )
