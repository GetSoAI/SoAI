"""SoAI - Queue execution member reservations [backend/orchestrator/queueing/execution_reservations.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Sequence

from core.errors.exceptions import StateError
from core.orchestrator.execution_plan import EXECUTION_PLAN_STATUS_AVAILABLE, ExecutionPlan
from core.orchestrator.protocols_queue import OrchestratorQueueProtocol
from core.tasks.orchestration_authority import is_current_routing_binding
from core.tasks.task import Task
from core.tasks.task_lock_control import task_lock_control

__all__ = (
    "QueueExecutionReservations",
    "change_execution_reservation",
    "reserve_execution_plan_primary",
)


async def reserve_execution_plan_primary(
    queue: OrchestratorQueueProtocol, task: Task | None, plan: ExecutionPlan
) -> None:
    if plan["status"] != EXECUTION_PLAN_STATUS_AVAILABLE:
        await change_execution_reservation(queue, task, None)
        return
    virtual_model_name = plan.get("virtual_model_name")
    universal_ids = plan["universal_ids_to_try"]
    if not isinstance(virtual_model_name, str) or not virtual_model_name or not universal_ids:
        await change_execution_reservation(queue, task, None)
        return
    await change_execution_reservation(queue, task, universal_ids[0])


async def change_execution_reservation(
    queue: OrchestratorQueueProtocol, expected: Task | None, universal_id: str | None
) -> bool:
    if expected is None:
        return False
    context = expected.orchestration_context
    if context is None:
        return False
    async with task_lock_control(queue.task_registry, expected.task_id):
        current = await queue.task_registry.get(expected.task_id)
        if current is not None and not is_current_routing_binding(expected, current):
            if universal_id is not None:
                return False
            terminal_receipt_matches = (
                current.task_id == expected.task_id
                and current.status.is_terminal()
                and current.status == expected.status
                and current.completed_at_ms == expected.completed_at_ms
            )
            if not terminal_receipt_matches or current.snapshot_tracking_id != context.tracking_id:
                return False
        if universal_id is not None and (
            (current is not None and current.status.is_terminal())
            or await queue.is_task_cancelled(current or expected)
        ):
            return False
        if universal_id is None:
            await queue.execution_reservations.release(context.tracking_id)
        else:
            await queue.execution_reservations.reserve(context.tracking_id, universal_id)
        return True


class QueueExecutionReservations:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._universal_id_by_tracking_id: dict[str, str] = {}
        self._tracking_ids_by_universal_id: defaultdict[str, set[str]] = defaultdict(set)

    async def reserve(self, tracking_id: str, universal_id: str) -> None:
        if not tracking_id:
            raise StateError("Execution reservation requires tracking_id.")
        if not universal_id:
            raise StateError("Execution reservation requires universal_id.")
        async with self._lock:
            previous_universal_id = self._universal_id_by_tracking_id.get(tracking_id)
            if previous_universal_id == universal_id:
                return
            if previous_universal_id is not None:
                self._remove_locked(tracking_id, previous_universal_id)
            self._universal_id_by_tracking_id[tracking_id] = universal_id
            self._tracking_ids_by_universal_id[universal_id].add(tracking_id)

    async def release(self, tracking_id: str) -> None:
        if not tracking_id:
            return
        async with self._lock:
            universal_id = self._universal_id_by_tracking_id.get(tracking_id)
            if universal_id is None:
                return
            self._remove_locked(tracking_id, universal_id)

    async def snapshot(self, universal_ids: Sequence[str]) -> dict[str, int]:
        async with self._lock:
            return {
                universal_id: len(self._tracking_ids_by_universal_id.get(universal_id, set()))
                for universal_id in universal_ids
            }

    def _remove_locked(self, tracking_id: str, universal_id: str) -> None:
        self._universal_id_by_tracking_id.pop(tracking_id, None)
        tracking_ids = self._tracking_ids_by_universal_id.get(universal_id)
        if tracking_ids is None:
            return
        tracking_ids.discard(tracking_id)
        if not tracking_ids:
            self._tracking_ids_by_universal_id.pop(universal_id, None)
