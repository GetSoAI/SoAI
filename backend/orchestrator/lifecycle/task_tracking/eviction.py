"""SoAI - Eviction candidate selection algorithm [backend/orchestrator/lifecycle/task_tracking/eviction.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import time
from collections.abc import Mapping
from typing import TYPE_CHECKING

from core.orchestrator.protocols_lifecycle import PluginStateProtocol
from core.state.state_names import ORCH_STATE_ERROR, ORCH_STATE_QUARANTINED
from core.state.state_transition_sets import INTERRUPTIBLE_IDLE_STATES

if TYPE_CHECKING:
    from core.state.protocols import ImmutablePluginStates

__all__ = ("select_eviction_candidate",)

SCHEDULER_INACTIVE_STATES = frozenset({ORCH_STATE_QUARANTINED})
EVICTION_HYSTERESIS_SEC = 30.0


def select_eviction_candidate(
    plugin_persistence: Mapping[str, bool],
    *,
    exclude: set[str] | None = None,
    all_states: ImmutablePluginStates,
    idle_plugins_snapshot: list[str],
    plugin_states_snapshot: Mapping[str, PluginStateProtocol],
    queue_empty_snapshot: Mapping[str, bool],
    pending_universal_ids_snapshot: Mapping[str, set[str]] | None = None,
    current_time: float | None = None,
) -> str | None:
    exclude_set = exclude or set()
    pending_ids = pending_universal_ids_snapshot or {}
    time_now = current_time if current_time is not None else time.monotonic()

    for plugin_name, state_data in all_states.items():
        if (
            plugin_name not in exclude_set
            and state_data.get("status") in {ORCH_STATE_ERROR, ORCH_STATE_QUARANTINED}
            and (not plugin_persistence.get(plugin_name))
        ):
            return plugin_name

    for plugin_name in idle_plugins_snapshot:
        if plugin_name in exclude_set:
            continue
        state = plugin_states_snapshot.get(plugin_name)
        if state is None or not _holds_evictable_idle_model(
            state, time_now, pending_ids.get(plugin_name, set())
        ):
            continue
        plugin_status = (all_states.get(plugin_name) or {}).get("status")
        if plugin_status in SCHEDULER_INACTIVE_STATES:
            continue
        if plugin_status in INTERRUPTIBLE_IDLE_STATES and queue_empty_snapshot.get(
            plugin_name, True
        ):
            return plugin_name

    for plugin_name, state in plugin_states_snapshot.items():
        if plugin_name in exclude_set or plugin_persistence.get(plugin_name):
            continue
        if state is None or not _holds_evictable_idle_model(
            state, time_now, pending_ids.get(plugin_name, set())
        ):
            continue
        plugin_status = (all_states.get(plugin_name) or {}).get("status")
        if (
            plugin_status in SCHEDULER_INACTIVE_STATES
            or plugin_status not in INTERRUPTIBLE_IDLE_STATES
        ):
            continue
        if not queue_empty_snapshot.get(plugin_name, True):
            continue
        return plugin_name

    return None


def _holds_evictable_idle_model(
    state: PluginStateProtocol, time_now: float, pending_universal_ids: set[str]
) -> bool:
    if (
        not state.loaded_model_universal_id
        or state.is_busy
        or state.active_tasks
        or state.finalize_pending
    ):
        return False
    if (
        state.served_since_model_load
        and state.loaded_model_universal_id not in pending_universal_ids
    ):
        return True
    model_load_time = state.model_load_time
    return model_load_time is None or time_now - model_load_time >= EVICTION_HYSTERESIS_SEC
