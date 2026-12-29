"""SoAI - Installation identity across host reboot [backend/plugins/actions/backend_install_checkpoints.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import cancellation_cleanup
from core.errors.exceptions import SoAIError, StateError
from core.errors.public_projection import apply_public_error_payload
from core.events.types_plugins import InstallPluginBackendCommand
from core.hardware.gpu_inventory_errors import (
    GPUInventoryBusyError,
    GPUInventoryTimeoutError,
    GPUObservationUnavailableError,
)
from core.plugins.backend_install_reboot import BackendInstallReboot
from core.plugins.backend_update_records import BackendUpdateIdentity
from core.plugins.backend_variant_ids import require_backend_variant_id
from core.plugins.protocols_instance import PluginInstanceProtocol
from core.runtime.ownership import resolve_http_owner_id
from core.runtime.platform import get_runtime_platform
from core.state.access import AccessAction
from core.state.state_names import PLUGIN_STATE_BACKEND_NOT_INSTALLED, PLUGIN_STATE_INSTALL_ERROR
from core.system.host_boot import read_host_boot
from core.tasks.enums import TaskStatus
from core.tasks.notifications import notify_status_changed
from core.tasks.recovery import server_restarted_failure
from core.timing.epoch import epoch_ms
from core.timing.retry_backoff import compute_exponential_backoff_seconds
from plugins.actions.backend_lifecycle_backend_actions import execute_backend_action
from plugins.actions.backend_lifecycle_state import (
    resolve_retained_backend_state,
    stop_running_backend,
)
from plugins.manager.backend_update_identity import capture_backend_update_identity
from plugins.manager.instances import clear_loaded_plugin_state
from plugins.manager.windows_guest import prepare_windows_guest
from plugins.manager.windows_guest_dependencies import GuestPlan, decode_guest_plan
from plugins.protocols_internal.runtime.internal_protocols import PluginManagerRuntimeProtocol
from plugins.state.transition_publication import transition_plugin_state_and_wait

if TYPE_CHECKING:
    from plugins.manager.windows_guest_acquisition import GuestProgress

__all__ = ("prepare_backend_install", "execute_install_callback", "suspend_backend_install")

_PLAN_ATTEMPTS = 3
_SETTLING_OBSERVATIONS = frozenset(
    {
        GPUObservationUnavailableError.code,
        GPUInventoryBusyError.code,
        GPUInventoryTimeoutError.code,
    }
)


async def _validate_installation(
    manager: PluginManagerRuntimeProtocol,
    command: InstallPluginBackendCommand,
    instance: PluginInstanceProtocol,
    task_id: str | None,
) -> BackendUpdateIdentity | None:
    claim = command.mutation_claim
    if claim is None:
        return None
    continuing = claim.execution_phase != "accepted"
    if instance.SUPPORTS_BACKEND_INSTALL_REBOOT is not True:
        if continuing:
            raise StateError("Backend no longer supports installation continuation.")
        return None
    context = command.context
    if (
        context is None
        or context.task_id != task_id
        or claim.task_id != task_id
        or context.mutation_fencing_token != claim.fencing_token
        or claim.target_identity != command.plugin_name
    ):
        raise StateError("Backend installation claim does not match the command.")
    if (
        instance.SUPPORTS_BACKEND_INSTALLATION is not True
        or context.user_id <= 0
        or resolve_http_owner_id(context) != claim.owner_id
        or AccessAction.PLUGIN_ADMIN not in context.access_actions
    ):
        raise StateError("Backend installation authority changed.")
    database = manager.dependencies.infrastructure.task_registry.database_tasks
    if not await database.validate_mutation_claim(
        claim.task_id, claim.fencing_token, now_ms=epoch_ms()
    ):
        raise StateError("Backend installation claim expired.")
    identity = await capture_backend_update_identity(
        manager, command.plugin_name, require_loaded_hash=True
    )
    return identity


async def _persist_install_phase(
    manager: PluginManagerRuntimeProtocol,
    command: InstallPluginBackendCommand,
    checkpoint: BackendInstallReboot,
    phase: str,
) -> None:
    claim = command.mutation_claim
    if claim is None:
        raise StateError("Backend installation lost its execution claim.")
    started = replace(claim, execution_phase=phase, execution_state=checkpoint.encode())
    database = manager.dependencies.infrastructure.task_registry.database_tasks
    if not await database.advance_mutation_execution(
        claim.task_id,
        claim.fencing_token,
        expected_phase=claim.execution_phase,
        next_phase=phase,
        execution_state=started.execution_state,
        now_ms=epoch_ms(),
    ):
        raise StateError("Backend installation ownership changed before execution.")
    command.mutation_claim = started


async def prepare_backend_install(
    manager: PluginManagerRuntimeProtocol,
    command: InstallPluginBackendCommand,
    instance: PluginInstanceProtocol,
    task_id: str | None,
) -> tuple[BackendInstallReboot, GuestPlan | None] | None:
    identity = await _validate_installation(manager, command, instance, task_id)
    claim = command.mutation_claim
    if claim is None or identity is None:
        return None
    requested = require_backend_variant_id(command.backend_variant_id)
    if claim.execution_phase == "accepted" and (
        claim.attempt_count != 1 or claim.execution_state != "{}" or not claim.claim_owner
    ):
        raise StateError("Backend installation cannot repeat an interrupted callback.")
    plan = await _resolve_guest_plan(instance, requested, claim.execution_phase != "accepted")
    if claim.execution_phase in {"resume_after_host_reboot", "preparing_windows_guest"}:
        checkpoint = BackendInstallReboot.from_continuation(claim)
        if (
            checkpoint.identity != identity
            or checkpoint.requested_variant != requested
            or checkpoint.guest_variant != (None if plan is None else plan.variant)
            or checkpoint.guest_plan != (None if plan is None else plan.digest)
        ):
            raise StateError(
                "Backend installation cannot resume with changed or incomplete prerequisites."
            )
        if checkpoint.host_boot == await asyncio.to_thread(read_host_boot):
            interrupted = StateError("Backend installation cannot resume without a host reboot.")
            apply_public_error_payload(interrupted, server_restarted_failure())
            raise interrupted
        await _persist_install_phase(manager, command, checkpoint, "execution_started")
    elif claim.execution_phase == "accepted":
        checkpoint = BackendInstallReboot(
            identity,
            requested,
            await asyncio.to_thread(read_host_boot),
            claim.owner_id,
            claim.fencing_token,
            None if plan is None else plan.variant,
            None if plan is None else plan.digest,
        )
        checkpoint.validate_claim(claim, expected_fence=claim.fencing_token)
        await _persist_install_phase(manager, command, checkpoint, checkpoint.initial_phase)
    else:
        raise StateError("Backend installation phase is invalid.")
    return checkpoint, plan


async def _resolve_guest_plan(
    instance: PluginInstanceProtocol, requested: str, after_boot: bool
) -> GuestPlan | None:
    if not get_runtime_platform().is_windows:
        return None
    attempt = 0
    while True:
        try:
            payload = await instance.get_windows_guest_plan(requested)
        except SoAIError as error:
            attempt += 1
            if (
                not after_boot
                or error.code not in _SETTLING_OBSERVATIONS
                or attempt == _PLAN_ATTEMPTS
            ):
                raise
            await asyncio.sleep(
                compute_exponential_backoff_seconds(
                    attempt - 1, base_seconds=2.0, maximum_seconds=5.0, jitter_ratio=0.1
                )
            )
            continue
        return decode_guest_plan(payload) if payload else None


async def execute_install_callback(
    manager: PluginManagerRuntimeProtocol,
    command: InstallPluginBackendCommand,
    installation: BackendInstallReboot,
    plan: GuestPlan | None,
    instance: PluginInstanceProtocol,
    output_callback: GuestProgress,
) -> bool:
    claim = command.mutation_claim
    if claim is None:
        raise StateError("Backend installation lost its execution claim.")
    completed = False

    async def install() -> bool:
        nonlocal completed
        if claim.execution_phase == "preparing_windows_guest":
            await _persist_install_phase(manager, command, installation, "execution_started")
        prepared = (
            replace(command, backend_variant_id=installation.guest_variant)
            if installation.guest_variant is not None
            else command
        )
        completed = await execute_backend_action(
            action="install_backend",
            command=prepared,
            plugin_instance=instance,
            output_callback=output_callback,
        )
        return completed

    if plan is None:
        return await install()
    if not await stop_running_backend(instance):
        raise StateError("The running backend could not be stopped before its installation.")
    await prepare_windows_guest(
        manager.dependencies,
        plan,
        plugin_name=command.plugin_name,
        claim=claim,
        install=install,
        output_callback=output_callback,
    )
    return completed


async def suspend_backend_install(
    manager: PluginManagerRuntimeProtocol,
    command: InstallPluginBackendCommand,
    instance: PluginInstanceProtocol,
    checkpoint: BackendInstallReboot | None,
) -> None:
    claim = command.mutation_claim
    if (
        claim is None
        or checkpoint is None
        or claim.execution_phase != checkpoint.initial_phase
        or claim.attempt_count != 1
    ):
        raise StateError("Backend installation cannot suspend for a host reboot.")
    infrastructure = manager.dependencies.infrastructure
    if (
        checkpoint.requested_variant != command.backend_variant_id
        or checkpoint.host_boot != await asyncio.to_thread(read_host_boot)
    ):
        raise StateError("Backend installation changed during provisioning.")
    checkpoint.validate_claim(claim, expected_fence=claim.fencing_token)
    if claim.execution_state != checkpoint.encode():
        raise StateError("Backend installation evidence changed during provisioning.")
    retained = await resolve_retained_backend_state(
        instance,
        fallback_state=PLUGIN_STATE_INSTALL_ERROR,
        absent_state=PLUGIN_STATE_BACKEND_NOT_INSTALLED,
        logger=manager.logger,
    )
    if retained == PLUGIN_STATE_INSTALL_ERROR:
        raise StateError("Cannot verify retained backend before reboot.")
    await transition_plugin_state_and_wait(
        manager,
        command.plugin_name,
        retained,
        "Backend installation paused at a host prerequisite.",
        command.context,
    )
    async with infrastructure.config_manager.plugin_config_mutation_scope(
        command.plugin_name, operation="plugins.actions.backend_install.suspend"
    ):
        current = await _validate_installation(manager, command, instance, claim.task_id)
        if current != checkpoint.identity:
            raise StateError("Backend installation identity changed during provisioning.")
        await clear_loaded_plugin_state(manager, command.plugin_name, expected_instance=instance)
        async with manager.state.locks.load_lock:
            if command.plugin_name in manager.state.catalog.loaded_plugin_instances:
                raise StateError("Backend installation worker is still in use.")
        registry = infrastructure.task_registry
        if not await cancellation_cleanup(
            registry.database_tasks.suspend_backend_install(claim, checkpoint),
            retain_resources_until_complete=True,
        ):
            task = await registry.get(claim.task_id, force_refresh=True)
            if task is not None and task.cancellation_requested_at_ms is not None:
                raise asyncio.CancelledError
            raise StateError("Backend installation suspension was not committed.")
    task = await registry.get(claim.task_id, force_refresh=True)
    if task is not None:
        await notify_status_changed(registry.event_bus, task, TaskStatus.WORKING)
