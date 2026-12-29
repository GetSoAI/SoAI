"""SoAI - Database task mutation admission service [backend/database/repositories/tasks/service_mutation_admission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio

from core.database.mutation_requests import (
    MutationAdmissionOutcome,
    MutationAdmissionRequest,
    MutationClaim,
    MutationRecoveryCandidate,
    MutationRecoveryRequiredAdmission,
)
from core.database.task_requests import CreateUnifiedTaskRequest
from core.errors.exceptions import StateError
from core.plugins.backend_install_reboot import BackendInstallReboot
from core.plugins.backend_update_child import BackendUpdateChild
from core.system.host_boot import read_host_boot
from database.repositories.tasks.backend_install_reboot import (
    find_plugin_install_suspension,
    query_suspended_install_candidates,
    read_suspended_backend_install,
    sync_mark_backend_install_recovery_required,
    sync_suspend_backend_install,
    sync_wake_backend_install,
)
from database.repositories.tasks.backend_update_children import sync_reserve_backend_update_child
from database.repositories.tasks.internal_protocols import (
    DatabaseTasksCoreAndSecretsOwnerProtocol,
    DatabaseTasksQueueCoreOwnerProtocol,
)
from database.repositories.tasks.mutation_admission import sync_accept_mutation_task
from database.repositories.tasks.mutation_lifecycle import (
    sync_advance_mutation_execution,
    sync_claim_mutation,
    sync_claim_next_mutation,
    sync_mutation_requires_fenced_finalization,
    sync_renew_mutation_claim,
    sync_validate_mutation_claim,
)
from database.repositories.tasks.mutation_recovery import (
    sync_has_unsettled_backend_update,
    sync_quarantine_exhausted_mutations,
    sync_query_expired_mutation_recovery_candidates,
    sync_query_recovery_required_admissions,
    sync_release_backend_update_recovery,
)
from database.repositories.users.domain_event_outbox_dispatch_signal import (
    notify_domain_event_outbox_dispatch_requested,
)
from database.repositories.users.notifications_value_validation import (
    read_max_notifications_per_user,
)

__all__ = (
    "query_suspended_backend_installs",
    "get_plugin_install_suspension",
    "get_suspended_backend_install",
    "suspend_backend_install",
    "mark_backend_install_recovery_required",
    "wake_backend_install",
    "reserve_backend_update_child",
    "has_unsettled_backend_update",
    "release_backend_update_recovery",
    "accept_mutation_task",
    "advance_mutation_execution",
    "claim_mutation",
    "claim_next_mutation",
    "mutation_requires_fenced_finalization",
    "quarantine_exhausted_mutations",
    "query_expired_mutation_recovery_candidates",
    "query_recovery_required_admissions",
    "release_mutation_recovery",
    "renew_mutation_claim",
    "validate_mutation_claim",
)


async def reserve_backend_update_child(
    self: DatabaseTasksQueueCoreOwnerProtocol,
    parent_task_id: str,
    proposed: BackendUpdateChild,
) -> BackendUpdateChild:
    return await self.core.writer.queue_write_operation(
        sync_reserve_backend_update_child,
        parent_task_id,
        proposed,
    )


async def has_unsettled_backend_update(
    self: DatabaseTasksQueueCoreOwnerProtocol,
    plugin_name: str | None,
    *,
    excluded_task_id: str | None = None,
) -> bool:
    return await self.core.writer.queue_write_operation(
        sync_has_unsettled_backend_update,
        plugin_name,
        excluded_task_id,
    )


async def advance_mutation_execution(
    self: DatabaseTasksQueueCoreOwnerProtocol,
    task_id: str,
    fencing_token: int,
    *,
    expected_phase: str,
    next_phase: str,
    execution_state: str,
    now_ms: int,
) -> bool:
    return await self.core.writer.queue_write_operation(
        sync_advance_mutation_execution,
        task_id,
        fencing_token,
        expected_phase,
        next_phase,
        execution_state,
        now_ms,
    )


async def accept_mutation_task(
    self: DatabaseTasksQueueCoreOwnerProtocol,
    task_request: CreateUnifiedTaskRequest,
    admission_request: MutationAdmissionRequest,
    *,
    server_time_ms: int,
) -> MutationAdmissionOutcome:
    return await self.core.writer.queue_write_operation(
        sync_accept_mutation_task,
        task_request,
        admission_request,
        server_time_ms,
        (None if self.mutation_storage is None else self.mutation_storage.admission_hook),
    )


async def claim_mutation(
    self: DatabaseTasksQueueCoreOwnerProtocol,
    request_id: str,
    worker_id: str,
    *,
    now_ms: int,
    lease_duration_ms: int,
) -> MutationClaim | None:
    return await self.core.writer.queue_write_operation(
        sync_claim_mutation,
        request_id,
        worker_id,
        now_ms,
        lease_duration_ms,
    )


async def claim_next_mutation(
    self: DatabaseTasksQueueCoreOwnerProtocol,
    worker_id: str,
    *,
    now_ms: int,
    lease_duration_ms: int,
) -> MutationClaim | None:
    return await self.core.writer.queue_write_operation(
        sync_claim_next_mutation,
        worker_id,
        now_ms,
        lease_duration_ms,
    )


async def query_expired_mutation_recovery_candidates(
    self: DatabaseTasksQueueCoreOwnerProtocol,
    *,
    now_ms: int,
    limit: int,
) -> tuple[MutationRecoveryCandidate, ...]:
    return await self.core.writer.queue_write_operation(
        sync_query_expired_mutation_recovery_candidates,
        now_ms,
        limit,
    )


async def quarantine_exhausted_mutations(
    self: DatabaseTasksCoreAndSecretsOwnerProtocol,
    *,
    now_ms: int,
) -> tuple[str, ...]:
    quarantined = await self.core.writer.queue_write_operation(
        sync_quarantine_exhausted_mutations,
        now_ms,
        read_max_notifications_per_user(self.config),
    )
    if quarantined:
        notify_domain_event_outbox_dispatch_requested(self.event_bus)
    return quarantined


async def query_recovery_required_admissions(
    self: DatabaseTasksQueueCoreOwnerProtocol,
    *,
    operation_type: str | None = None,
) -> tuple[MutationRecoveryRequiredAdmission, ...]:
    return await self.core.writer.queue_write_operation(
        sync_query_recovery_required_admissions,
        operation_type,
    )


async def release_mutation_recovery(
    self: DatabaseTasksQueueCoreOwnerProtocol,
    request_id: str,
    target_identity: str,
    *,
    now_ms: int,
) -> bool:
    if self.mutation_storage is None:
        raise StateError("Edition mutation storage is unavailable.")
    recovery_release = self.mutation_storage.recovery_release
    if recovery_release is None:
        raise StateError("Edition mutation recovery release is unavailable.")
    return await self.core.writer.queue_write_operation(
        recovery_release,
        request_id,
        target_identity,
        now_ms,
    )


async def renew_mutation_claim(
    self: DatabaseTasksQueueCoreOwnerProtocol,
    request_id: str,
    fencing_token: int,
    worker_id: str,
    *,
    now_ms: int,
    lease_duration_ms: int,
) -> bool:
    return await self.core.writer.queue_write_operation(
        sync_renew_mutation_claim,
        request_id,
        fencing_token,
        worker_id,
        now_ms,
        lease_duration_ms,
    )


async def mutation_requires_fenced_finalization(
    self: DatabaseTasksQueueCoreOwnerProtocol,
    task_id: str,
) -> bool:
    return await self.core.writer.queue_write_operation(
        sync_mutation_requires_fenced_finalization,
        task_id,
    )


async def validate_mutation_claim(
    self: DatabaseTasksQueueCoreOwnerProtocol,
    task_id: str,
    fencing_token: int,
    *,
    now_ms: int,
) -> bool:
    return await self.core.writer.queue_write_operation(
        sync_validate_mutation_claim,
        task_id,
        fencing_token,
        now_ms,
    )


async def release_backend_update_recovery(
    self: DatabaseTasksQueueCoreOwnerProtocol, request_id: str, plugin_name: str, *, now_ms: int
) -> bool:
    return await self.core.writer.queue_write_operation(
        sync_release_backend_update_recovery, request_id, plugin_name, now_ms
    )


async def suspend_backend_install(
    self: DatabaseTasksQueueCoreOwnerProtocol,
    claim: MutationClaim,
    checkpoint: BackendInstallReboot,
) -> bool:
    if checkpoint.host_boot != await asyncio.to_thread(read_host_boot):
        raise StateError("Backend installation boot identity changed.")
    return await self.core.writer.queue_write_operation(
        sync_suspend_backend_install, claim, checkpoint
    )


async def mark_backend_install_recovery_required(
    self: DatabaseTasksQueueCoreOwnerProtocol,
    task_id: str,
    checkpoint: BackendInstallReboot,
) -> bool:
    host_boot = await asyncio.to_thread(read_host_boot)
    return await self.core.writer.queue_write_operation(
        sync_mark_backend_install_recovery_required, task_id, checkpoint, host_boot
    )


async def wake_backend_install(
    self: DatabaseTasksQueueCoreOwnerProtocol,
    task_id: str,
    checkpoint: BackendInstallReboot,
) -> bool:
    host_boot = await asyncio.to_thread(read_host_boot)
    return await self.core.writer.queue_write_operation(
        sync_wake_backend_install, task_id, checkpoint, host_boot
    )


async def get_suspended_backend_install(
    self: DatabaseTasksQueueCoreOwnerProtocol,
    task_id: str,
    *,
    claim_fence: int,
    plugin_name: str | None,
) -> BackendInstallReboot | None:
    checkpoint = await self.core.reader.execute_read(read_suspended_backend_install, task_id)
    if checkpoint is None or checkpoint.claim_fence != claim_fence:
        return None
    if plugin_name is not None and plugin_name != checkpoint.identity.plugin_name:
        return None
    return checkpoint


async def get_plugin_install_suspension(
    self: DatabaseTasksQueueCoreOwnerProtocol, plugin_name: str
) -> BackendInstallReboot | None:
    return await self.core.reader.execute_read(find_plugin_install_suspension, plugin_name)


async def query_suspended_backend_installs(
    self: DatabaseTasksQueueCoreOwnerProtocol, after_task_id: str
) -> tuple[tuple[str, str, int], ...]:
    return await self.core.reader.execute_read(query_suspended_install_candidates, after_task_id)
