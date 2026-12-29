"""SoAI - Request tracking for pending and active orchestrator tasks [backend/orchestrator/queueing/request_tracking/tracker.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections import deque

from core.orchestrator.request_priority import RequestPriority
from core.orchestrator.scheduler_work import SchedulerWait
from core.studio.execution_policy import resolve_task_image_tracking_id
from core.tasks.enums import TaskStatus
from core.tasks.orchestration_authority import is_current_routing_binding
from core.tasks.task import Task
from core.timing.monotonic import monotonic_ms
from orchestrator.queueing.request_tracking.active_ops import (
    deindex_task,
    discard_active_task_token,
    has_tracking_ref_for_tracking_id,
    index_task,
    purge_task_tracking_refs_for_task_id,
    register_active_task,
    unregister_active_task,
)
from orchestrator.queueing.request_tracking.dependencies import (
    QueueRequestTrackingDependencies,
)
from orchestrator.queueing.request_tracking.pending_ops import (
    register_pending_task,
    unlink_pending_token_from_keys,
    unregister_pending_queue_locked,
    unregister_pending_task_by_token_locked,
    unregister_pending_task_token_for_key,
)
from orchestrator.queueing.request_tracking.queries import (
    count_prompt_slot_active_tasks,
    get_pending_priority_counts,
    get_pending_universal_ids_for_plugins,
    get_pending_universal_ids_snapshot,
    get_tasks_by_ids,
    get_tasks_by_status,
    get_tasks_for_cancellation_id,
    peek_pending_task,
    snapshot_pending_summary,
)
from orchestrator.queueing.request_tracking.state import (
    create_tracking_state,
    tracking_references_are_owned,
)

__all__ = ("QueueRequestTracking",)


class QueueRequestTracking:
    def __init__(self, deps: QueueRequestTrackingDependencies) -> None:
        self._deps = deps
        self._state = create_tracking_state()
        self.pending_by_routing_key = self._state.pending_by_routing_key
        self.last_deferral_reason = self._state.last_deferral_reason

    async def count_prompt_slot_active_tasks(self) -> int:
        async with self._state.tasks_lock:
            return count_prompt_slot_active_tasks(self._state)

    async def index_task(self, task: Task) -> None:
        async with self._state.tasks_lock:
            index_task(self._state, task=task)

    async def update_task(self, task: Task, *, existing_only: bool = False) -> None:
        async with self._state.tasks_lock:
            if existing_only and task.task_id not in self._state.tasks_by_id:
                return
            index_task(self._state, task=task)

    async def transfer_routing_owner(self, previous: Task, updated: Task) -> None:
        token = self._deps.require_orchestration_context(previous).tracking_id
        async with self._state.tasks_lock:
            active = self._state.active_tasks.get(token)
            pending = self._state.pending_entries.get(token)
            was_active = active is not None and active.task_id == previous.task_id
            was_pending = pending is not None and pending.task_id == previous.task_id
            if was_active:
                discard_active_task_token(self._state, token=token, task_id=previous.task_id)
            if was_pending:
                unlink_pending_token_from_keys(self._state, token=token)
            if was_active or was_pending:
                index_task(self._state, task=updated)
                if tracking_references_are_owned(
                    self._state, task_id=updated.task_id, expected_task=updated
                ):
                    register_active_task(
                        self._state,
                        require_orchestration_context=self._deps.require_orchestration_context,
                        task=updated,
                    )

    async def get_task_by_id(self, task_id: str) -> Task | None:
        if not task_id:
            return None
        async with self._state.tasks_lock:
            return self._state.tasks_by_id.get(task_id)

    async def forget_task(self, task_id: str, *, expected_task: Task | None = None) -> None:
        if not task_id:
            return
        async with self._state.tasks_lock:
            if not tracking_references_are_owned(
                self._state, task_id=task_id, expected_task=expected_task
            ):
                return
            task = self._state.tasks_by_id.get(task_id)
            purge_task_tracking_refs_for_task_id(self._state, task_id=task_id)
            if task is not None:
                deindex_task(self._state, task=task)
                return
            for cancellation_id, task_ids in list(self._state.task_ids_by_cancellation_id.items()):
                task_ids.discard(task_id)
                if not task_ids:
                    self._state.task_ids_by_cancellation_id.pop(cancellation_id, None)

    async def has_task_ownership(self, task: Task) -> bool:
        context = task.orchestration_context
        image_tracking_id = resolve_task_image_tracking_id(task)
        if context is None and image_tracking_id is None:
            return False
        async with self._state.tasks_lock:
            if not tracking_references_are_owned(
                self._state, task_id=task.task_id, expected_task=task
            ):
                return False
            return has_tracking_ref_for_tracking_id(
                self._state,
                tracking_id=(
                    image_tracking_id
                    if image_tracking_id is not None
                    else self._deps.require_orchestration_context(task).tracking_id
                ),
                task_id=task.task_id,
            )

    async def get_tasks_for_cancellation_id(self, cancellation_id: str) -> list[Task]:
        if not cancellation_id:
            return []
        async with self._state.tasks_lock:
            return get_tasks_for_cancellation_id(self._state, cancellation_id)

    async def get_cancellation_ids_snapshot(self) -> set[str]:
        async with self._state.tasks_lock:
            return set(self._state.task_ids_by_cancellation_id.keys())

    async def get_pending_keys(self) -> set[str]:
        async with self._state.tasks_lock:
            return set(self._state.pending_by_routing_key.keys())

    async def has_pending_tasks(self) -> bool:
        async with self._state.tasks_lock:
            return any(self._state.pending_by_routing_key.values())

    async def get_pending_universal_ids_snapshot(self) -> dict[str, set[str]]:
        async with self._state.tasks_lock:
            return get_pending_universal_ids_snapshot(self._state)

    async def get_pending_universal_ids_for_plugins(self, plugin_names: set[str]) -> set[str]:
        async with self._state.tasks_lock:
            return get_pending_universal_ids_for_plugins(self._state, plugin_names)

    async def peek_pending_task(
        self,
        key: str,
    ) -> tuple[Task | None, str | None, TaskStatus | None]:
        async with self._state.tasks_lock:
            return peek_pending_task(self._state, key)

    async def pending_wait_elapsed_ms(self, task: Task) -> int | None:
        async with self._state.tasks_lock:
            wait = self._state.pending_waits.get(task.task_id)
            context = task.orchestration_context
            if (
                wait is None
                or context is None
                or context.tracking_id != wait.tracking_id
                or context.execution_generation != wait.generation
            ):
                return None
            return max(0, monotonic_ms() - wait.started_ms)

    async def record_scheduler_wait(self, task: Task, wait: SchedulerWait | None) -> int:
        async with self._state.tasks_lock:
            pending = self._state.pending_waits.get(task.task_id)
            if pending is None:
                return 0
            current = self._state.pending_entries.get(pending.tracking_id)
            keys = self._state.pending_keys.get(pending.tracking_id)
            if not keys or not is_current_routing_binding(task, current):
                return 0
            if not any(
                queue and queue[0] == pending.tracking_id
                for queue in (self._state.pending_by_routing_key.get(key) for key in keys)
            ):
                return 0
            now = monotonic_ms()
            if pending.blocked_by != wait:
                pending.blocked_by = wait
                pending.blocked_since_ms = now
            return max(0, now - pending.blocked_since_ms)

    async def move_pending_task(
        self,
        task: Task,
        from_key: str,
        to_key: str,
        *,
        insert_left: bool = False,
    ) -> bool:
        context = self._deps.require_orchestration_context(task)
        token = context.tracking_id
        async with self._state.tasks_lock:
            if task.task_id in self._state.tasks_by_id:
                index_task(self._state, task=task)
            if not tracking_references_are_owned(
                self._state, task_id=task.task_id, expected_task=task
            ):
                return False
            queue = self._state.pending_by_routing_key.get(from_key)
            if queue and (queue[0] == token):
                unregister_pending_task_token_for_key(
                    self._state,
                    require_orchestration_context=self._deps.require_orchestration_context,
                    task=task,
                    key=from_key,
                )
                register_pending_task(
                    self._state,
                    require_orchestration_context=self._deps.require_orchestration_context,
                    key=to_key,
                    task=task,
                    insert_left=insert_left,
                )
                if context.plugin_name:
                    self._state.pending_universal_ids_by_plugin[context.plugin_name].add(to_key)
                return True
            if to_key in self._state.pending_keys.get(token, set()):
                return True
        return False

    async def unregister_pending_queue(self, key: str) -> deque[Task]:
        async with self._state.tasks_lock:
            return unregister_pending_queue_locked(self._state, key=key)

    async def unregister_pending_task_token_for_key(self, task: Task, key: str) -> None:
        async with self._state.tasks_lock:
            unregister_pending_task_token_for_key(
                self._state,
                require_orchestration_context=self._deps.require_orchestration_context,
                task=task,
                key=key,
            )

    async def register_active_task(self, task: Task) -> None:
        async with self._state.tasks_lock:
            register_active_task(
                self._state,
                require_orchestration_context=self._deps.require_orchestration_context,
                task=task,
            )

    async def register_indexed_active_task(self, task: Task) -> None:
        async with self._state.tasks_lock:
            index_task(self._state, task=task)
            register_active_task(
                self._state,
                require_orchestration_context=self._deps.require_orchestration_context,
                task=task,
            )

    async def unregister_active_task(self, task: Task) -> None:
        async with self._state.tasks_lock:
            unregister_active_task(
                self._state,
                require_orchestration_context=self._deps.require_orchestration_context,
                task=task,
            )

    async def cleanup_completed_task(self, task: Task) -> None:
        async with self._state.tasks_lock:
            if tracking_references_are_owned(self._state, task_id=task.task_id, expected_task=task):
                self._state.pending_waits.pop(task.task_id, None)
            unregister_active_task(
                self._state,
                require_orchestration_context=self._deps.require_orchestration_context,
                task=task,
            )
            unregister_pending_task_by_token_locked(
                self._state,
                require_orchestration_context=self._deps.require_orchestration_context,
                task=task,
            )
            deindex_task(self._state, task=task)

    async def register_pending_task(
        self,
        task: Task,
        routing_key: str,
        *,
        plugin_name: str | None,
        insert_left: bool,
    ) -> None:
        async with self._state.tasks_lock:
            if task.task_id in self._state.tasks_by_id:
                index_task(self._state, task=task)
            registered = register_pending_task(
                self._state,
                require_orchestration_context=self._deps.require_orchestration_context,
                key=routing_key,
                task=task,
                insert_left=insert_left,
            )
            if registered and plugin_name:
                self._state.pending_universal_ids_by_plugin[plugin_name].add(routing_key)

    async def set_deferral_reason(self, key: str | None, reason: str) -> None:
        if key is None:
            return
        async with self._state.tasks_lock:
            self._state.last_deferral_reason[key] = reason

    async def snapshot_pending_summary(self) -> dict[str, int]:
        async with self._state.tasks_lock:
            return snapshot_pending_summary(self._state)

    async def get_pending_priority_counts(self) -> dict[RequestPriority, int]:
        async with self._state.tasks_lock:
            return get_pending_priority_counts(self._state)

    async def get_total_pending_count(self) -> int:
        async with self._state.tasks_lock:
            return self._state.pending_total_count

    async def get_tasks_by_ids(self, task_ids: set[str]) -> list[Task]:
        async with self._state.tasks_lock:
            return get_tasks_by_ids(self._state, task_ids)

    async def get_tasks_by_status(self, status: TaskStatus) -> list[Task]:
        async with self._state.tasks_lock:
            return get_tasks_by_status(self._state, status)
