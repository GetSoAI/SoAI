"""SoAI - Request tracking state [backend/orchestrator/queueing/request_tracking/state.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass

from core.orchestrator.scheduler_work import SchedulerWait
from core.studio.execution_policy import resolve_task_image_tracking_id
from core.studio.task_metadata import has_image_task_metadata
from core.tasks.orchestration_authority import is_current_execution_attempt
from core.tasks.orchestration_context import OrchestrationContext
from core.tasks.task import Task

__all__ = (
    "PendingWait",
    "QueueRequestTrackingState",
    "create_tracking_state",
    "tracking_references_are_owned",
    "resolve_tracking_id",
)


@dataclass(slots=True)
class PendingWait:
    started_ms: int
    generation: int
    tracking_id: str
    blocked_by: SchedulerWait | None = None
    blocked_since_ms: int = 0


@dataclass(slots=True)
class QueueRequestTrackingState:
    active_tasks: dict[str, Task]
    tracking_ids_by_task_id: defaultdict[str, set[str]]
    tasks_by_id: dict[str, Task]
    task_ids_by_cancellation_id: defaultdict[str, set[str]]
    pending_by_routing_key: defaultdict[str, deque[str]]
    pending_total_count: int
    pending_keys: defaultdict[str, set[str]]
    pending_entries: dict[str, Task]
    pending_waits: dict[str, PendingWait]
    pending_universal_ids_by_plugin: defaultdict[str, set[str]]
    last_deferral_reason: dict[str, str]
    tasks_lock: asyncio.Lock
    pending_routes_with_changed_order: set[str]


def resolve_tracking_id(
    task: Task, require_orchestration_context: Callable[[Task], OrchestrationContext]
) -> str:
    image_tracking_id = resolve_task_image_tracking_id(task)
    if image_tracking_id is not None:
        return image_tracking_id
    return require_orchestration_context(task).tracking_id


def tracking_references_are_owned(
    state: QueueRequestTrackingState,
    *,
    task_id: str,
    expected_task: Task | None,
) -> bool:
    if expected_task is not None and expected_task.task_id != task_id:
        return False
    tracked = [state.tasks_by_id.get(task_id)]
    for token in state.tracking_ids_by_task_id.get(task_id, ()):
        tracked.extend((state.active_tasks.get(token), state.pending_entries.get(token)))
    for current in tracked:
        if current is None:
            continue
        image_owned = has_image_task_metadata(current.metadata) or (
            current.orchestration_context is not None
            and current.orchestration_context.image_execution is not None
        )
        if expected_task is not None:
            image_owned = (
                image_owned
                or has_image_task_metadata(expected_task.metadata)
                or (
                    expected_task.orchestration_context is not None
                    and expected_task.orchestration_context.image_execution is not None
                )
            )
        if image_owned and (
            expected_task is None or not is_current_execution_attempt(expected_task, current)
        ):
            return False
    return True


def create_tracking_state() -> QueueRequestTrackingState:
    return QueueRequestTrackingState(
        active_tasks={},
        tracking_ids_by_task_id=defaultdict(set),
        tasks_by_id={},
        task_ids_by_cancellation_id=defaultdict(set),
        pending_by_routing_key=defaultdict(deque),
        pending_total_count=0,
        pending_keys=defaultdict(set),
        pending_entries={},
        pending_waits={},
        pending_universal_ids_by_plugin=defaultdict(set),
        last_deferral_reason={},
        tasks_lock=asyncio.Lock(),
        pending_routes_with_changed_order=set(),
    )
