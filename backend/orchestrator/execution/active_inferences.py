"""SoAI - Active inference tracking for orchestrator executor [backend/orchestrator/execution/active_inferences.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, TypedDict

from core.di.validation import require_dependencies
from core.events.types_base import Event
from core.studio.execution_policy import resolve_task_image_tracking_id
from core.tasks.enums import TaskStatus
from core.tasks.orchestration_authority import (
    is_current_execution_attempt,
    is_current_routing_binding,
)
from core.tasks.task_state_merge import merge_task_state

if TYPE_CHECKING:
    from core.studio.inference_progress import StudioInferenceProgress
    from core.tasks.execution_budget import ExecutionBudget
    from core.tasks.task import Task
    from core.types.json import JSONDict
    from orchestrator.execution.invocation_outcome import InferenceExecutionOutcome

__all__ = (
    "ActiveInferenceInfo",
    "ActiveInferenceInfoBase",
    "ActiveInferenceRegistry",
    "ActiveInferenceRegistryDependencies",
)


class ActiveInferenceInfoBase(TypedDict):
    tracking_id: str
    task_id: str
    cancellation_id: str
    context: JSONDict
    plugin_name: str
    model_uid: str
    start_time: float
    last_progress_time: float
    stream_activity_seen: bool
    is_streaming: bool
    is_persistent: bool
    reply_channel: asyncio.Queue[Event] | None
    task: asyncio.Task[InferenceExecutionOutcome]
    expected_task: Task
    cleanup_complete: asyncio.Future[bool]


class ActiveInferenceInfo(ActiveInferenceInfoBase, total=False):
    dispatch_time: float
    request_timeout_sec: float
    health_watchdog_sec: float
    execution_budget: ExecutionBudget
    native_cleanup_handoff: asyncio.Event
    studio_progress: StudioInferenceProgress
    plugin_response_complete: bool


PROGRESS_UPDATE_THROTTLE_SECONDS: float = 0.1


@dataclass(frozen=True, slots=True)
class ActiveInferenceRegistryDependencies:
    def __post_init__(self) -> None:
        require_dependencies(owner="ActiveInferenceRegistryDependencies")


class ActiveInferenceRegistry:
    def __init__(self, deps: ActiveInferenceRegistryDependencies) -> None:
        self._deps = deps
        self.lock = asyncio.Lock()
        self._active: dict[str, ActiveInferenceInfo] = {}
        self._next_progress_update_time: dict[str, float] = {}

    async def register(self, tracking_id: str, info: ActiveInferenceInfo) -> None:
        async with self.lock:
            self._active[tracking_id] = info
            self._next_progress_update_time[tracking_id] = 0.0

    async def pop(
        self, tracking_id: str, *, execution_task: asyncio.Task[InferenceExecutionOutcome]
    ) -> ActiveInferenceInfo | None:
        async with self.lock:
            current = self._active.get(tracking_id)
            if current is None or current["task"] is not execution_task:
                return None
            self._next_progress_update_time.pop(tracking_id, None)
            return self._active.pop(tracking_id, None)

    async def get(self, tracking_id: str) -> ActiveInferenceInfo | None:
        async with self.lock:
            return self._active.get(tracking_id)

    async def update_expected_task(self, task: Task) -> bool:
        tracking_id = resolve_task_image_tracking_id(task)
        if tracking_id is None:
            return False
        async with self.lock:
            info = self._active.get(tracking_id)
            if info is None or info["task_id"] != task.task_id:
                return False
            merged = merge_task_state(cached=info["expected_task"], incoming=task)
            if not is_current_routing_binding(task, merged):
                return False
            info["expected_task"] = merged
            return True

    async def record_studio_progress(
        self,
        task: Task,
        progress: StudioInferenceProgress,
        *,
        closing_revision: int | None = None,
    ) -> bool:
        tracking_id = resolve_task_image_tracking_id(task)
        if tracking_id is None:
            return False
        async with self.lock:
            info = self._active.get(tracking_id)
            if info is None or info["task_id"] != task.task_id:
                return False
            previous = info.get("studio_progress")
            if previous is not None and progress.revision <= previous.revision:
                return False
            if closing_revision is not None:
                if previous is None or previous.revision != closing_revision:
                    return False
            else:
                current = info["expected_task"]
                if (
                    current.status is not TaskStatus.PROCESSING
                    or current.cancellation_requested_at_ms is not None
                    or not is_current_execution_attempt(
                        task, current, allow_availability_updates=True
                    )
                ):
                    return False
            info["studio_progress"] = progress
            return True

    async def read_studio_progress(self, user_id: int, task_id: str) -> JSONDict | None:
        async with self.lock:
            latest: StudioInferenceProgress | None = None
            for info in self._active.values():
                if info["task_id"] != task_id:
                    continue
                task = info["expected_task"]
                if (
                    task.user_id != user_id
                    or task.status is not TaskStatus.PROCESSING
                    or task.cancellation_requested_at_ms is not None
                ):
                    continue
                progress = info.get("studio_progress")
                if progress is not None and (latest is None or progress.revision > latest.revision):
                    latest = progress
            return latest.to_dict() if latest is not None else None

    async def update_progress(self, tracking_id: str) -> None:
        current_time = time.monotonic()
        next_allowed_time = self._next_progress_update_time.get(tracking_id)
        if next_allowed_time is not None and current_time < next_allowed_time:
            return
        async with self.lock:
            info = self._active.get(tracking_id)
            if info is None:
                self._next_progress_update_time.pop(tracking_id, None)
                return
            now = time.monotonic()
            next_allowed_time = self._next_progress_update_time.get(tracking_id, 0.0)
            if now < next_allowed_time:
                return
            info["last_progress_time"] = now
            info["stream_activity_seen"] = True
            self._next_progress_update_time[tracking_id] = now + PROGRESS_UPDATE_THROTTLE_SECONDS

    async def mark_plugin_response_complete(self, tracking_id: str) -> None:
        async with self.lock:
            info = self._active.get(tracking_id)
            if info is not None and info["task"] is asyncio.current_task():
                info["plugin_response_complete"] = True

    async def set_dispatch_time(self, tracking_id: str, dispatch_time: float) -> None:
        async with self.lock:
            info = self._active.get(tracking_id)
            if info is not None:
                info["dispatch_time"] = dispatch_time

    async def set_execution_limits(
        self,
        tracking_id: str,
        *,
        request_timeout: float,
        health_watchdog: float,
        execution_budget: ExecutionBudget | None = None,
    ) -> None:
        async with self.lock:
            info = self._active.get(tracking_id)
            if info is not None:
                info["request_timeout_sec"] = request_timeout
                info["health_watchdog_sec"] = health_watchdog
                if execution_budget is not None:
                    info["execution_budget"] = execution_budget

    async def get_dispatch_time(self, tracking_id: str) -> float | None:
        async with self.lock:
            info = self._active.get(tracking_id)
            if info is not None:
                dispatch_time = info.get("dispatch_time")
                return dispatch_time if isinstance(dispatch_time, int | float) else None
            return None

    async def list_for_plugin(self, plugin_name: str) -> list[ActiveInferenceInfo]:
        async with self.lock:
            return [info for info in self._active.values() if info["plugin_name"] == plugin_name]

    async def count_for_plugin(self, plugin_name: str) -> int:
        async with self.lock:
            return sum(1 for info in self._active.values() if info["plugin_name"] == plugin_name)

    async def has_tracking_id(self, tracking_id: str) -> bool:
        async with self.lock:
            return tracking_id in self._active

    async def tasks(self) -> list[asyncio.Task[InferenceExecutionOutcome]]:
        async with self.lock:
            return [info["task"] for info in self._active.values()]

    async def snapshot(self) -> list[JSONDict]:
        async with self.lock:
            snapshots: list[JSONDict] = []
            for info in self._active.values():
                snapshot: JSONDict = {
                    "tracking_id": info["tracking_id"],
                    "task_id": info["task_id"],
                    "cancellation_id": info["cancellation_id"],
                    "context": info["context"],
                    "plugin_name": info["plugin_name"],
                    "model_uid": info["model_uid"],
                    "start_time": info["start_time"],
                    "last_progress_time": info["last_progress_time"],
                    "stream_activity_seen": info["stream_activity_seen"],
                    "is_streaming": info["is_streaming"],
                    "is_persistent": info["is_persistent"],
                }
                if info.get("plugin_response_complete") is True:
                    snapshot["plugin_response_complete"] = True
                dispatch_time = info.get("dispatch_time")
                if dispatch_time is not None:
                    snapshot["dispatch_time"] = dispatch_time
                request_timeout = info.get("request_timeout_sec")
                health_watchdog = info.get("health_watchdog_sec")
                if request_timeout is not None and health_watchdog is not None:
                    snapshot["request_timeout_sec"] = request_timeout
                    snapshot["health_watchdog_sec"] = health_watchdog
                budget = info.get("execution_budget")
                if budget is not None:
                    snapshot["initial_output_deadline_monotonic"] = (
                        budget.deadline.deadline_monotonic
                    )
                    snapshot["execution_budget_source"] = budget.source.value
                    if budget.health_check_config is not None:
                        idle_timeout = budget.health_check_config.get("STREAMING_IDLE_TIMEOUT_SEC")
                        if isinstance(idle_timeout, int | float):
                            snapshot["streaming_idle_timeout_sec"] = idle_timeout
                snapshots.append(snapshot)
            return snapshots
