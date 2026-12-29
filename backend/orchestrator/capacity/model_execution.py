"""SoAI - Model-owned execution capacity leases [backend/orchestrator/capacity/model_execution.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Awaitable, Callable

from core.errors.exceptions import StateError, ValidationError
from core.types.json import JSONDict
from core.validation.record_fields import require_int, require_non_empty_str
from orchestrator.capacity.concurrency_limiter import PluginConcurrencyLimiter
from orchestrator.capacity.runtime_state import CapacityRuntimeState, ModelExecutionCapacityBinding
from orchestrator.capacity.slot_lease import PluginSlotLease

__all__ = (
    "acquire_model_execution_slot",
    "deactivate_model_execution_slots",
    "try_acquire_model_execution_slot",
)


def _resolve_model_binding(
    state: CapacityRuntimeState, plugin_name: str, model_info: JSONDict
) -> tuple[tuple[str, str], ModelExecutionCapacityBinding | None]:
    limit = model_info.get("execution_concurrency_limit")
    identifier = require_non_empty_str(
        model_info.get("universal_id"), label="universal_id", build_error=ValidationError
    )
    key = (plugin_name, identifier)
    current = state.model_limiters.get(key)
    if "execution_concurrency_limit" not in model_info:
        if current is None:
            return key, None
        retained = current.limiter
        if not retained.active_lease_count and not retained.snapshot().queue:
            retained.deactivate()
            state.model_limiters.pop(key)
            return key, None
        limit = retained.limit
    limit = require_int(
        limit, label="execution_concurrency_limit", minimum=1, build_error=ValidationError
    )
    owner = state.plugin_limiters.get(plugin_name)
    if owner is None or not owner.accepting:
        return key, None
    epoch = owner.snapshot().lifecycle_epoch
    if current is not None:
        limiter = current.limiter
        if current.owner is not owner or current.owner_epoch != epoch or limiter.limit != limit:
            limiter.deactivate()
            if limiter.active_lease_count:
                raise StateError("Previous model execution must stop before capacity can change.")
            current = None
    if current is None:
        limiter = PluginConcurrencyLimiter(plugin_name, limit)
        current = ModelExecutionCapacityBinding(owner, epoch, limiter)
        state.model_limiters[key] = current
    return key, current


async def acquire_model_execution_slot(
    state: CapacityRuntimeState,
    plugin_name: str,
    model_info: JSONDict,
    acquire_plugin: Callable[[str], Awaitable[PluginSlotLease]],
) -> PluginSlotLease:
    key, current = _resolve_model_binding(state, plugin_name, model_info)
    if current is None:
        return await acquire_plugin(plugin_name)
    limiter = current.limiter
    try:
        await limiter.acquire()
    finally:
        _discard_idle_model_binding(state, key, current)
    plugin_lease = PluginSlotLease.noop(plugin_name)
    admitted = False
    try:
        plugin_lease = await acquire_plugin(plugin_name)
        if (
            not current.owner.accepting
            or current.owner.snapshot().lifecycle_epoch != current.owner_epoch
        ):
            raise StateError("Plugin execution capacity changed while waiting.")
        admitted = True
    finally:
        if not admitted:
            try:
                plugin_lease.release()
            finally:
                _release_model_binding(state, key, current)

    return _combined_model_lease(state, plugin_name, key, current, plugin_lease)


def try_acquire_model_execution_slot(
    state: CapacityRuntimeState,
    plugin_name: str,
    model_info: JSONDict,
    acquire_plugin: Callable[[str], PluginSlotLease | None],
) -> PluginSlotLease | None:
    key, current = _resolve_model_binding(state, plugin_name, model_info)
    if current is None:
        return acquire_plugin(plugin_name)
    try:
        acquired = current.limiter.try_acquire()
    finally:
        _discard_idle_model_binding(state, key, current)
    if not acquired:
        return None
    plugin_lease: PluginSlotLease | None = None
    admitted = False
    try:
        plugin_lease = acquire_plugin(plugin_name)
        if plugin_lease is None:
            return None
        if (
            not current.owner.accepting
            or current.owner.snapshot().lifecycle_epoch != current.owner_epoch
        ):
            raise StateError("Plugin execution capacity changed during its nonwaiting claim.")
        admitted = True
        return _combined_model_lease(state, plugin_name, key, current, plugin_lease)
    finally:
        if not admitted:
            try:
                if plugin_lease is not None:
                    plugin_lease.release()
            finally:
                _release_model_binding(state, key, current)


def _combined_model_lease(
    state: CapacityRuntimeState,
    plugin_name: str,
    key: tuple[str, str],
    current: ModelExecutionCapacityBinding,
    plugin_lease: PluginSlotLease,
) -> PluginSlotLease:
    def release() -> None:
        try:
            plugin_lease.release()
        finally:
            _release_model_binding(state, key, current)

    return PluginSlotLease(plugin_name, release)


def _release_model_binding(
    state: CapacityRuntimeState, key: tuple[str, str], binding: ModelExecutionCapacityBinding
) -> None:
    limiter = binding.limiter
    limiter.release()
    _discard_idle_model_binding(state, key, binding)


def _discard_idle_model_binding(
    state: CapacityRuntimeState, key: tuple[str, str], binding: ModelExecutionCapacityBinding
) -> None:
    limiter = binding.limiter
    if not limiter.active_lease_count and not limiter.snapshot().queue:
        if state.model_limiters.get(key) is binding:
            state.model_limiters.pop(key)


def deactivate_model_execution_slots(state: CapacityRuntimeState, plugin_name: str) -> None:
    for key, binding in tuple(state.model_limiters.items()):
        if key[0] == plugin_name:
            limiter = binding.limiter
            limiter.deactivate()
            _discard_idle_model_binding(state, key, binding)
