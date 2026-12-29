"""SoAI - Model discovery service dependencies [backend/models/discovery/dependencies.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import partial

from core.concurrency.bounded_blocking import BoundedBlockingPool
from core.concurrency.protocols import AsyncLockRegistryProtocol
from core.config.protocols import ConfigProtocol
from core.database.model_discovery_mutations import ModelDiscoveryCommitOutcome
from core.di.validation import require_dependencies
from core.metrics.protocols import MetricsManagerProtocol
from core.models.protocols_database import DatabaseModelsProtocol
from core.orchestrator.routing_config import VirtualModelConfig
from core.plugins.protocols import PluginManagerProtocol
from core.state.protocols import StateAggregatorProtocol
from core.tasks.protocols import TaskRegistryProtocol
from core.types.json import JSONDict
from models.discovery.inventory import ModelDiscoveryInventory
from models.discovery.progress import ModelDiscoveryProgress
from models.discovery.requests import ModelDiscoveryRequests
from models.internal_protocols import ModelMutationEffectsProtocol

__all__ = ("ModelDiscoveryServiceDependencies", "ModelDiscoveryUpdateDependencies")


@dataclass(frozen=True, slots=True)
class ModelDiscoveryUpdateDependencies:
    database_models: DatabaseModelsProtocol
    plugin_manager: PluginManagerProtocol
    metrics: MetricsManagerProtocol
    mutation_effects: ModelMutationEffectsProtocol
    model_record_locks: AsyncLockRegistryProtocol[str]
    virtual_model_get: Callable[[str], Awaitable[VirtualModelConfig | None]]
    virtual_model_delete: Callable[[str], Awaitable[bool]]
    virtual_model_update: Callable[[str, JSONDict], Awaitable[VirtualModelConfig]]
    request_discovery_retry: Callable[[list[str]], None]
    catalog_committed: Callable[[ModelDiscoveryCommitOutcome], None] | None = None

    def __post_init__(self) -> None:
        require_dependencies(
            owner="ModelDiscoveryUpdateDependencies",
            database_models=self.database_models,
            metrics=self.metrics,
            model_record_locks=self.model_record_locks,
            mutation_effects=self.mutation_effects,
            plugin_manager=self.plugin_manager,
            request_discovery_retry=self.request_discovery_retry,
            virtual_model_delete=self.virtual_model_delete,
            virtual_model_get=self.virtual_model_get,
            virtual_model_update=self.virtual_model_update,
        )


@dataclass(frozen=True, slots=True)
class ModelDiscoveryServiceDependencies:
    config: ConfigProtocol
    task_registry: TaskRegistryProtocol
    inventory: ModelDiscoveryInventory
    storage_probe_pool: BoundedBlockingPool
    requests: ModelDiscoveryRequests
    progress: ModelDiscoveryProgress
    database_models: DatabaseModelsProtocol
    plugin_manager: PluginManagerProtocol
    state_aggregator: StateAggregatorProtocol
    metrics: MetricsManagerProtocol
    mutation_effects: ModelMutationEffectsProtocol
    model_record_locks: AsyncLockRegistryProtocol[str]
    shutdown_event: asyncio.Event
    installed_plugin_names_ref: Callable[[], set[str]]
    virtual_model_get: Callable[[str], Awaitable[VirtualModelConfig | None]]
    virtual_model_delete: Callable[[str], Awaitable[bool]]
    virtual_model_update: Callable[[str, JSONDict], Awaitable[VirtualModelConfig]]

    def catalog_update_dependencies(self) -> ModelDiscoveryUpdateDependencies:
        return ModelDiscoveryUpdateDependencies(
            database_models=self.database_models,
            plugin_manager=self.plugin_manager,
            metrics=self.metrics,
            mutation_effects=self.mutation_effects,
            model_record_locks=self.model_record_locks,
            virtual_model_get=self.virtual_model_get,
            virtual_model_delete=self.virtual_model_delete,
            virtual_model_update=self.virtual_model_update,
            request_discovery_retry=partial(self.requests.request, reuse_existing_models=False),
            catalog_committed=self.progress.committed,
        )

    def __post_init__(self) -> None:
        require_dependencies(
            owner="ModelDiscoveryServiceDependencies",
            config=self.config,
            progress=self.progress,
            task_registry=self.task_registry,
            requests=self.requests,
            inventory=self.inventory,
            storage_probe_pool=self.storage_probe_pool,
            database_models=self.database_models,
            installed_plugin_names_ref=self.installed_plugin_names_ref,
            metrics=self.metrics,
            model_record_locks=self.model_record_locks,
            mutation_effects=self.mutation_effects,
            plugin_manager=self.plugin_manager,
            shutdown_event=self.shutdown_event,
            state_aggregator=self.state_aggregator,
            virtual_model_delete=self.virtual_model_delete,
            virtual_model_get=self.virtual_model_get,
            virtual_model_update=self.virtual_model_update,
        )
