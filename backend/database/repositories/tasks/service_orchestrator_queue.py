"""SoAI - Database task repository durable queue service methods [backend/database/repositories/tasks/service_orchestrator_queue.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from database.repositories.tasks import (
    active_queries,
    internal_protocols,
    local_image_acceptance,
    orchestrator_queue_acceptance,
    orchestrator_queue_leases,
    orchestrator_queue_phases,
    orchestrator_queue_requeue,
    orchestrator_queue_scheduling_clock,
    queries,
)

if TYPE_CHECKING:
    from core.database.task_requests import (
        CreateDurableInferenceTaskRequest,
        DurableQueueClaimResult,
        DurableQueueRecoveryResult,
        LocalImageAdmissionRequest,
    )
    from core.orchestrator.request_priority import RequestPriority
    from core.types.json import JSONDict

__all__ = (
    "accept_durable_inference_task",
    "accept_local_image_inference",
    "claim_orchestrator_queue_items",
    "finalize_orchestrator_queue_item",
    "get_unified_tasks_by_ids",
    "is_orchestrator_queue_item_ready",
    "mark_orchestrator_queue_item_prefetched_if_leased",
    "mark_orchestrator_queue_item_running_if_leased",
    "query_prefetched_orchestrated_task_ids",
    "recover_expired_orchestrator_queue_items",
    "release_orchestrator_queue_item_lease",
    "requeue_orchestrated_inference_task",
    "reserve_orchestrator_queue_scheduling_time",
)


async def get_unified_tasks_by_ids(
    self: internal_protocols.DatabaseTasksQueueCoreOwnerProtocol,
    task_ids: tuple[str, ...],
) -> list[JSONDict]:
    return await self.core.reader.execute_read(queries.get_unified_tasks_by_ids_query, task_ids)


async def claim_orchestrator_queue_items(
    self: internal_protocols.DatabaseTasksQueueCoreOwnerProtocol,
    *,
    now_ms: int,
    lease_owner: str,
    lease_ttl_ms: int,
    limit: int,
    request_priority: RequestPriority,
    represented_plugins: tuple[str, ...] = (),
    unrepresented_only: bool = False,
) -> DurableQueueClaimResult:
    return await self.core.writer.queue_write_operation(
        orchestrator_queue_leases.sync_claim_orchestrator_queue_items,
        now_ms,
        lease_owner,
        lease_ttl_ms,
        limit,
        request_priority,
        represented_plugins,
        unrepresented_only,
    )


async def recover_expired_orchestrator_queue_items(
    self: internal_protocols.DatabaseTasksQueueCoreOwnerProtocol,
    *,
    now_ms: int,
    sweep_ready: bool = True,
) -> DurableQueueRecoveryResult:
    return await self.core.writer.queue_write_operation(
        orchestrator_queue_leases.sync_recover_expired_orchestrator_queue_items,
        now_ms,
        sweep_ready,
    )


async def release_orchestrator_queue_item_lease(
    self: internal_protocols.DatabaseTasksQueueCoreOwnerProtocol,
    task_id: str,
    *,
    available_at_ms: int,
    expected_image_execution: JSONDict | None = None,
    expected_lease_owner: str | None = None,
) -> bool:
    return await self.core.writer.queue_write_operation(
        orchestrator_queue_leases.sync_release_orchestrator_queue_item_lease,
        task_id,
        available_at_ms,
        retain_resources_until_complete=True,
        expected_image_execution=expected_image_execution,
        expected_lease_owner=expected_lease_owner,
    )


async def mark_orchestrator_queue_item_running_if_leased(
    self: internal_protocols.DatabaseTasksQueueCoreOwnerProtocol,
    task_id: str,
    *,
    lease_owner: str,
) -> bool:
    return await self.core.writer.queue_write_operation(
        orchestrator_queue_phases.sync_mark_orchestrator_queue_item_running_if_leased,
        task_id,
        lease_owner,
    )


async def mark_orchestrator_queue_item_prefetched_if_leased(
    self: internal_protocols.DatabaseTasksQueueCoreOwnerProtocol,
    task_id: str,
    *,
    lease_owner: str,
) -> bool:
    return await self.core.writer.queue_write_operation(
        orchestrator_queue_phases.sync_mark_orchestrator_queue_item_prefetched_if_leased,
        task_id,
        lease_owner,
    )


async def finalize_orchestrator_queue_item(
    self: internal_protocols.DatabaseTasksQueueCoreOwnerProtocol,
    task_id: str,
    status: str,
) -> None:
    await self.core.writer.queue_write_operation(
        orchestrator_queue_phases.sync_finalize_orchestrator_queue_item,
        task_id,
        status,
    )


async def requeue_orchestrated_inference_task(
    self: internal_protocols.DatabaseTasksQueueCoreOwnerProtocol,
    task_id: str,
    *,
    available_at_ms: int,
    status_message: str | None = None,
    expected_image_execution: JSONDict | None = None,
) -> bool:
    return await self.core.writer.queue_write_operation(
        orchestrator_queue_requeue.sync_requeue_orchestrated_inference_task,
        task_id,
        available_at_ms,
        status_message,
        retain_resources_until_complete=True,
        expected_image_execution=expected_image_execution,
    )


async def query_prefetched_orchestrated_task_ids(
    self: internal_protocols.DatabaseTasksQueueCoreOwnerProtocol,
    *,
    limit: int = 10000,
) -> list[str]:
    return await self.core.reader.execute_read(
        active_queries.query_prefetched_orchestrated_task_ids_query,
        limit=limit,
    )


async def accept_durable_inference_task(
    self: internal_protocols.DatabaseTaskAdmissionOwnerProtocol,
    request: CreateDurableInferenceTaskRequest,
) -> int:
    policy = self.durable_acceptance_policy
    return await self.core.writer.queue_write_operation(
        orchestrator_queue_acceptance.sync_accept_durable_inference_task,
        request,
        policy,
        enqueue_timeout=policy.acceptance_db_busy_timeout_sec,
    )


async def accept_local_image_inference(
    self: internal_protocols.DatabaseTaskAdmissionOwnerProtocol,
    request: LocalImageAdmissionRequest,
) -> int:
    policy = self.durable_acceptance_policy
    return await self.core.writer.queue_write_operation(
        local_image_acceptance.sync_accept_local_image_inference,
        request,
        policy,
        enqueue_timeout=policy.acceptance_db_busy_timeout_sec,
        retain_resources_until_complete=True,
    )


async def is_orchestrator_queue_item_ready(
    self: internal_protocols.DatabaseTasksQueueCoreOwnerProtocol, task_id: str
) -> bool:
    return await self.core.reader.execute_read(
        queries.is_orchestrator_queue_item_ready_query, task_id
    )


async def reserve_orchestrator_queue_scheduling_time(
    self: internal_protocols.DatabaseTasksQueueCoreOwnerProtocol, candidate_at_ms: int
) -> int:
    return await self.core.writer.queue_write_operation(
        orchestrator_queue_scheduling_clock.reserve_orchestrator_queue_scheduling_time,
        candidate_at_ms,
    )
