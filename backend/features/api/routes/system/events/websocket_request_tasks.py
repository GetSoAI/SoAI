"""SoAI - Connection-owned tasks for slow WebSocket requests [backend/features/api/routes/system/events/websocket_request_tasks.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from typing import TYPE_CHECKING

from core.logging.trace import get_logger
from core.runtime.soai_identifiers import create_system_id
from core.tasks.cancellation_ids import normalize_cancellation_id
from features.api.routes.system.events.websocket_task_spawning import (
    create_managed_task,
)

if TYPE_CHECKING:
    from features.api.routes.system.events.websocket_event_context import (
        WebsocketEventRuntimeContext,
    )

__all__ = ("spawn_request_task",)

LOGGER_NAME = "SoAI.features.api.websocket_request_tasks"


def spawn_request_task(
    coro: Coroutine[None, None, None],
    *,
    runtime_context: WebsocketEventRuntimeContext,
    task_key: str,
    name: str,
    subsystem: str,
) -> None:
    request_tasks = runtime_context.connection.request_tasks
    task = create_managed_task(
        coro,
        name=name,
        logger=get_logger(LOGGER_NAME),
        cancellation_binder=runtime_context.api_context.dependencies.task_cancellation_binder,
        finalizer_tracker=runtime_context.api_context.dependencies.task_finalizer_tracker,
        cancellation_id=_resolve_cancellation_id(runtime_context, subsystem),
        owner=f"{subsystem}_request",
    )
    request_tasks[task_key] = task
    task.add_done_callback(_create_request_task_discarder(request_tasks, task_key))


def _resolve_cancellation_id(runtime_context: WebsocketEventRuntimeContext, subsystem: str) -> str:
    try:
        context = runtime_context.request_adapter.state.context
    except AttributeError:
        context = None
    cancellation_id_value = context.cancellation_id if context is not None else None
    cancellation_id = normalize_cancellation_id(cancellation_id_value)
    if cancellation_id:
        return cancellation_id
    return create_system_id(
        subsystem=subsystem,
        owner=str(runtime_context.trace_id or "unknown"),
        include_random_suffix=True,
    )


def _create_request_task_discarder(
    request_tasks: dict[str, asyncio.Task[None]],
    task_key: str,
) -> Callable[[asyncio.Task[None]], None]:
    def discard_request_task(completed_task: asyncio.Task[None]) -> None:
        if request_tasks.get(task_key) is completed_task:
            del request_tasks[task_key]

    return discard_request_task
