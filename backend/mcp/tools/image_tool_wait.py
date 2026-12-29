"""SoAI - Bounded observation and cancellation of accepted image tool work [backend/mcp/tools/image_tool_wait.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from math import ceil
from typing import TYPE_CHECKING

from core.errors.exceptions import ConflictError, NotFoundError, SecurityError, StateError
from core.errors.public_projection import apply_public_error_payload
from core.events.types_tasks import StudioCreationsChangedEvent
from core.media.image_outcome_fields import decode_image_failure
from core.tasks.owned_task_wait import wait_for_owned_task_snapshot
from core.tasks.task_cancellation import request_task_cancellation
from core.timing.constants import STANDARD_DELAY_SEC

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.events.types_base import Event
    from core.studio.protocols_storage import StudioToolFollowUpPersistenceProtocol
    from core.tasks.protocols import TaskRegistryProtocol
    from core.tasks.task import Task
    from mcp.tools.internal_protocols import MCPUtilityToolsProtocol

__all__ = ("cancel_image_tool_work", "wait_for_image_tool_task", "wait_for_image_tool_follow_up")


async def wait_for_image_tool_task(
    registry: TaskRegistryProtocol, task_id: str, user_id: int, *, deadline: MonotonicDeadline
) -> Task:
    async def reload_task() -> Task | None:
        task = await registry.get(task_id, force_refresh=True)
        if task is not None and task.user_id != user_id:
            raise SecurityError("Image tool work differs from its authenticated owner.")
        return task

    snapshot = await reload_task()
    if snapshot is None:
        raise NotFoundError("Accepted image job is no longer available.")
    if snapshot.status.is_terminal():
        return snapshot
    remaining_ms = ceil(deadline.remaining_seconds() * 1000)
    if remaining_ms == 0:
        raise TimeoutError("Image job observation expired.")
    task = await wait_for_owned_task_snapshot(
        registry,
        snapshot=snapshot,
        owner_task_id=task_id,
        timeout_ms=remaining_ms,
        can_wait=lambda current: not current.status.is_terminal(),
        reload_snapshot=reload_task,
    )
    if task is None or not task.status.is_terminal():
        raise StateError("Image job completion has no terminal checkpoint.")
    return task


async def wait_for_image_tool_follow_up(
    utility_tools: MCPUtilityToolsProtocol,
    follow_ups: StudioToolFollowUpPersistenceProtocol,
    parent: Task,
    *,
    deadline: MonotonicDeadline,
) -> Task:
    changed = asyncio.Event()

    async def signal_change(event: Event) -> None:
        if (
            isinstance(event, StudioCreationsChangedEvent)
            and event.user_id == parent.user_id
            and parent.task_id in event.task_ids
        ):
            changed.set()

    utility_tools.event_bus.subscribe(StudioCreationsChangedEvent, signal_change)
    try:
        while True:
            if deadline.expired():
                raise TimeoutError("Image follow-up observation expired.")
            changed.clear()
            state = await follow_ups.read_studio_tool_follow_up(parent.user_id, parent.task_id)
            if state is None:
                raise NotFoundError("The requested Studio follow-up is no longer available.")
            child_task_id = state.child_task_id
            if child_task_id is not None:
                break
            if state.error is not None:
                failure = StateError("Studio could not start the requested upscale.")
                apply_public_error_payload(failure, decode_image_failure(state.error))
                raise failure
            if state.state == "cancelled":
                raise ConflictError("The requested Studio follow-up was cancelled.")
            try:
                await asyncio.wait_for(
                    changed.wait(), timeout=min(STANDARD_DELAY_SEC, deadline.remaining_seconds())
                )
            except TimeoutError:
                continue
    finally:
        utility_tools.event_bus.unsubscribe(StudioCreationsChangedEvent, signal_change)
    return await wait_for_image_tool_task(
        utility_tools.task_registry, child_task_id, parent.user_id, deadline=deadline
    )


async def cancel_image_tool_work(
    registry: TaskRegistryProtocol,
    task_id: str,
    user_id: int,
    follow_ups: StudioToolFollowUpPersistenceProtocol | None,
) -> None:
    reason = "Image tool cancelled."
    await request_task_cancellation(registry, task_id, reason)
    if follow_ups is not None:
        cancellation_id = await follow_ups.cancel_studio_tool_follow_up(user_id, task_id)
        if cancellation_id is not None:
            await registry.cancellation_coordinator.cancel_scope(cancellation_id, reason)
