"""SoAI - Snapshot utilities for the orchestrator state aggregator [backend/orchestrator/state/snapshot_builder.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from types import MappingProxyType
from typing import TYPE_CHECKING

from core.errors.exceptions import StateError
from core.state.state_names import PLUGIN_STATE_NOT_DETECTED, resolve_plugin_runtime_state_name
from core.validation.strict_numbers import require_non_negative_int_strict

if TYPE_CHECKING:
    from core.state.protocols import ImmutablePluginState, ImmutablePluginStates
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "create_default_plugin_state",
    "create_immutable_plugin_states_snapshot",
    "get_or_create_plugin_state",
    "project_authoritative_database_state_row",
)


def project_authoritative_database_state_row(
    record: JSONDict,
    *,
    now_ms: int,
    now_monotonic: float,
) -> tuple[str, JSONDict]:
    plugin_name = record.get("plugin_name")
    state = record.get("state")
    if not isinstance(plugin_name, str) or not plugin_name:
        raise StateError("The stored plugin identity is invalid.")
    if not isinstance(state, str) or not state or resolve_plugin_runtime_state_name(state) is None:
        raise StateError("The stored plugin state is invalid.")
    sequence = require_non_negative_int_strict(
        record.get("publication_sequence", 0),
        error_message="The stored state publication position is invalid.",
    )
    return plugin_name, {
        "status": state,
        "publication_sequence": sequence,
        "authority": "database_bootstrap",
        "reason": "Restored authoritative state from the database",
        "last_updated_ms": now_ms,
        "last_updated_monotonic": now_monotonic,
    }


def create_default_plugin_state() -> JSONDict:
    return {
        "status": PLUGIN_STATE_NOT_DETECTED,
        "last_updated_ms": 0,
        "last_updated_monotonic": 0.0,
        "authority": None,
        "reason": "",
        "details": {},
    }


def _freeze_plugin_state(state: JSONDict) -> ImmutablePluginState:
    details = state.get("details")
    if isinstance(details, dict):
        frozen_state: dict[str, JSONValue] = dict(state)
        frozen_state["details"] = MappingProxyType(dict(details))
        return MappingProxyType(frozen_state)
    return MappingProxyType(state)


def create_immutable_plugin_states_snapshot(
    plugin_states: dict[str, JSONDict],
) -> ImmutablePluginStates:
    return MappingProxyType(
        {name: _freeze_plugin_state(state) for name, state in plugin_states.items()},
    )


def get_or_create_plugin_state(
    plugin_states: dict[str, JSONDict],
    plugin_name: str,
) -> JSONDict:
    if plugin_name not in plugin_states:
        plugin_states[plugin_name] = create_default_plugin_state()
    return plugin_states[plugin_name]
