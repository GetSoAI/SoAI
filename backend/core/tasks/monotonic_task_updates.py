"""SoAI - Monotonic task state updates [backend/core/tasks/monotonic_task_updates.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING

from core.studio.execution_policy import resolve_task_image_execution
from core.tasks.enums import TaskStatus
from core.tasks.progress_monotonicity import MonotonicProgressUpdate
from core.tasks.task import Task
from core.timing.epoch import epoch_ms

if TYPE_CHECKING:
    from core.logging.protocols import LoggerProtocol
    from core.tasks.protocols import TaskRegistryLifecycleView

__all__ = ("apply_monotonic_task_update", "persist_monotonic_task_update_under_lock")


async def persist_monotonic_task_update_under_lock(
    registry: TaskRegistryLifecycleView,
    task: Task,
    monotonic_update: MonotonicProgressUpdate,
    *,
    status: TaskStatus | None,
    progress_total: int | None,
    logger: LoggerProtocol,
    failure_message: str,
) -> Task | None:
    execution = resolve_task_image_execution(task)
    succeeded = await registry.database_tasks.update_unified_task_status(
        task_id=task.task_id,
        status=(status if status is not None else task.status).value,
        status_message=monotonic_update.status_message,
        progress_current=monotonic_update.progress_current,
        progress_total=task.progress_total if status is None else progress_total,
        progress_details=monotonic_update.progress_details,
        expected_image_execution=execution.to_dict() if execution is not None else None,
    )
    if not succeeded:
        refreshed = await registry.get(task.task_id, force_refresh=True)
        if refreshed is None or not refreshed.status.is_terminal():
            logger.warning(failure_message, task.task_id)
        return None
    updated = apply_monotonic_task_update(
        task=task,
        monotonic_update=monotonic_update,
        updated_at_ms=epoch_ms(),
        status=status,
        progress_total=progress_total,
    )
    await registry.update_task_cache(updated)
    return updated


def apply_monotonic_task_update(
    *,
    task: Task,
    monotonic_update: MonotonicProgressUpdate,
    updated_at_ms: int,
    status: TaskStatus | None,
    progress_total: int | None,
) -> Task:
    resolved_status = status if status is not None else task.status
    resolved_progress_total = progress_total if progress_total is not None else task.progress_total
    return dataclasses.replace(
        task,
        status=resolved_status,
        updated_at_ms=updated_at_ms,
        update_counter=task.update_counter + 1,
        status_message=(
            monotonic_update.status_message
            if monotonic_update.status_message is not None
            else task.status_message
        ),
        progress_current=(
            monotonic_update.progress_current
            if monotonic_update.progress_current is not None
            else task.progress_current
        ),
        progress_total=(
            resolved_progress_total if resolved_progress_total is not None else task.progress_total
        ),
        progress_details=(
            monotonic_update.progress_details
            if monotonic_update.progress_details is not None
            else task.progress_details
        ),
    )
