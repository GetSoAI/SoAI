"""SoAI - Reply queue task state resolution [backend/features/api/streaming/reply_queue_task_state.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import time
from contextlib import nullcontext
from typing import TYPE_CHECKING

from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_handled_exception
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.tasks.task_registry_cache import resolve_cached_task_locked
from core.tasks.type_catalog import is_orchestrated_inference_task_type
from core.timing.constants import CONTROL_TIMEOUT_SEC
from features.api.streaming.subscriptions import resolve_task_id_from_sources
from features.api.streaming.task_polling import task_to_complete_event

if TYPE_CHECKING:
    from core.events.types_base import Event
    from core.logging.protocols import TraceLogger
    from core.runtime.protocols import RequestContextProtocol
    from core.tasks.protocols import TaskRegistryProtocol
    from core.tasks.task import Task

__all__ = (
    "read_reply_queue_task",
    "resolve_reply_queue_terminal_event",
    "reply_queue_timeout_applies",
)

OPERATION_READ_REPLY_QUEUE_TASK = "api_streaming.iter_reply_queue_events.read_reply_queue_task"
OPERATION_RESOLVE_TIMEOUT_SUSPENSION = (
    "api_streaming.iter_reply_queue_events.resolve_timeout_suspension"
)


async def read_reply_queue_task(
    *,
    task_registry: TaskRegistryProtocol,
    context: RequestContextProtocol | None,
    reply_queue: asyncio.Queue[Event],
    logger: TraceLogger,
    trace_id: str,
    listener_queue: asyncio.Queue[Event | None],
    idle_slots: asyncio.Semaphore | None,
) -> Task | None:
    task_id = resolve_task_id_from_sources(context, reply_queue, task_registry=task_registry)
    if task_id is None:
        return None
    idle = idle_slots is not None
    loop = asyncio.get_running_loop()
    deadline = loop.time() + CONTROL_TIMEOUT_SEC
    for _ in range(3 if idle else 1):
        try:
            async with (
                asyncio.timeout_at(deadline),
                idle_slots if idle_slots is not None else nullcontext(),
            ):
                if idle and not listener_queue.empty():
                    return None
                task = await task_registry.get(task_id, force_refresh=True)
        except RECOVERABLE_EXCEPTIONS as exception:
            operation = (
                OPERATION_RESOLVE_TIMEOUT_SUSPENSION if idle else OPERATION_READ_REPLY_QUEUE_TASK
            )
            coerced = coerce_to_soai_error(exception, operation=operation)
            log_handled_exception(
                logger,
                coerced,
                message="Failed to resolve reply queue task state (non-critical).",
                trace_id=trace_id,
                operation=OPERATION_READ_REPLY_QUEUE_TASK,
                details={"idle": idle},
                level="debug",
            )
        else:
            if task is not None:
                return task
        if loop.time() >= deadline:
            break
    if idle and loop.time() >= deadline:
        try:
            async with asyncio.timeout_at(deadline), task_registry.tasks_lock:
                return resolve_cached_task_locked(task_registry, task_id, now=time.monotonic())
        except TimeoutError:
            logger.debug("[%s] Reply queue task cache was busy at the refresh deadline.", trace_id)
    return None


def resolve_reply_queue_terminal_event(task: Task | None) -> Event | None:
    if task is None or not task.status.is_terminal():
        return None
    return task_to_complete_event(task)


def reply_queue_timeout_applies(task: Task | None) -> bool:
    return task is None or not is_orchestrated_inference_task_type(task.task_type)
