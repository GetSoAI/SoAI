"""SoAI - Scheduler action-generation data prefetch [backend/orchestrator/scheduling/scheduler_data_prefetch.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.media.built_in_speech_catalog import (
    BUILT_IN_SPEECH_RUNTIME,
    find_built_in_speech_model,
)
from core.orchestrator.protocols_lifecycle import PluginStateProtocol
from core.orchestrator.routing_config import VirtualModelConfig
from core.state.state_transition_sets import SCHEDULER_INACTIVE_STATES
from orchestrator.scheduling.action_generation_dependencies import (
    SchedulerActionGenerationDependencies,
)
from orchestrator.scheduling.persistence_snapshot import (
    build_plugin_persistence_snapshot,
)

if TYPE_CHECKING:
    from core.state.protocols import ImmutablePluginStates
    from core.types.json import JSONDict

__all__ = (
    "SchedulerPrefetchData",
    "prefetch_scheduler_data",
)


@dataclass(frozen=True, slots=True)
class SchedulerPrefetchData:
    model_info_map: dict[str, JSONDict]
    all_states: ImmutablePluginStates
    plugin_persistence: dict[str, bool]
    active_non_persistent_count: int
    lifecycle_locks: dict[str, bool]
    all_plugin_outstanding: dict[str, int]
    idle_plugins_snapshot: list[str]
    plugin_states_snapshot: dict[str, PluginStateProtocol]
    queue_empty_snapshot: dict[str, bool]
    pending_universal_ids_snapshot: dict[str, set[str]]
    virtual_model_map: dict[str, VirtualModelConfig]
    starting_plugins: frozenset[str] = frozenset()


async def prefetch_scheduler_data(
    deps: SchedulerActionGenerationDependencies,
    routing_keys_to_evaluate: set[str],
) -> SchedulerPrefetchData:
    virtual_model_map = await deps.lifecycle.startup.get_virtual_model_map()
    all_states = await deps.state_aggregator.get_all_plugin_states()
    if any(
        find_built_in_speech_model(key) is not None
        or (
            (virtual_model := virtual_model_map.get(key)) is not None
            and virtual_model.is_enabled
            and any(
                find_built_in_speech_model(member.universal_id) is not None
                for member in virtual_model.models
            )
        )
        for key in routing_keys_to_evaluate
    ):
        all_states = {
            **all_states,
            BUILT_IN_SPEECH_RUNTIME: {
                "status": await deps.state_aggregator.get_plugin_status(BUILT_IN_SPEECH_RUNTIME)
            },
        }
    plugin_persistence, active_non_persistent_count = await build_plugin_persistence_snapshot(
        deps.plugin_manager,
        all_states,
        inactive_states=SCHEDULER_INACTIVE_STATES,
    )
    plugin_names = set(all_states)
    starting_plugins = frozenset(
        name
        for name, data in all_states.items()
        if not plugin_persistence.get(name)
        and data.get("status") in SCHEDULER_INACTIVE_STATES
        and deps.scheduler_start_task_tracker.get_running(name) is not None
    )
    lifecycle_locks = deps.get_lifecycle_locks_snapshot(plugin_names)
    (
        idle_plugins_snapshot,
        plugin_states_snapshot,
        queue_sizes,
        pending_universal_ids_snapshot,
    ) = await asyncio.gather(
        deps.lifecycle.watchers.get_idle_plugins_snapshot(),
        deps.lifecycle.watchers.get_plugin_states_snapshot(plugin_names),
        deps.capacity.get_queue_sizes(list(plugin_names)),
        deps.queue.tracking.get_pending_universal_ids_snapshot(),
        return_exceptions=False,
    )
    model_ids = routing_keys_to_evaluate - virtual_model_map.keys()
    model_ids.update(
        universal_id
        for universal_ids in pending_universal_ids_snapshot.values()
        for universal_id in universal_ids
    )
    model_info_map = (
        await deps.model_information_service.model_get_info_batch(list(model_ids))
        if model_ids
        else {}
    )
    queue_empty_snapshot: dict[str, bool] = {}
    all_plugin_outstanding: dict[str, int] = {}
    for plugin_name in plugin_names:
        state = plugin_states_snapshot.get(plugin_name)
        active_count = len(state.active_tasks) if state is not None else 0
        queue_size = queue_sizes.get(plugin_name, 0)
        queue_empty_snapshot[plugin_name] = queue_size == 0
        all_plugin_outstanding[plugin_name] = active_count + queue_size
    return SchedulerPrefetchData(
        model_info_map=model_info_map,
        all_states=all_states,
        plugin_persistence=plugin_persistence,
        active_non_persistent_count=active_non_persistent_count + len(starting_plugins),
        lifecycle_locks=lifecycle_locks,
        all_plugin_outstanding=all_plugin_outstanding,
        idle_plugins_snapshot=[
            name
            for name in idle_plugins_snapshot
            if not deps.plugin_manager.lifecycle.download_keeps_engine_running(name)
        ],
        plugin_states_snapshot=plugin_states_snapshot,
        queue_empty_snapshot=queue_empty_snapshot,
        pending_universal_ids_snapshot=pending_universal_ids_snapshot,
        virtual_model_map=virtual_model_map,
        starting_plugins=starting_plugins,
    )
