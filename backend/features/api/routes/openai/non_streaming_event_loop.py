"""SoAI - Shared non-streaming inference event loop runner [backend/features/api/routes/openai/non_streaming_event_loop.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.task_groups import QueueEventWaiter
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import StateError
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.events.non_streaming_hard_deadline import (
    ProgressEventHandler,
    TerminalEventHandler,
    run_inactivity_timeout_event_loop,
)
from core.events.types_base import Event
from core.events.types_models_streaming import (
    InferenceResultEvent,
    StreamChunkEvent,
    StreamEndEvent,
)
from core.events.types_plugins import ErrorEvent
from core.events.types_tasks import TaskCompleteEvent, TaskProgressEvent
from core.logging.trace import get_logger
from core.runtime.protocols import RequestProtocol
from core.tasks.enums import TaskStatus
from core.tasks.owned_task_projection import project_owned_task
from core.tasks.type_catalog import TASK_TYPE_OPENAI_RESPONSE, is_orchestrated_inference_task_type
from core.timing.constants import CONTROL_TIMEOUT_SEC, INTERACTIVE_TIMEOUT_SEC
from features.api.routes.openai.non_streaming_event_wait import (
    wait_for_non_streaming_event,
)
from features.api.runtime.errors import raise_service_unavailable
from features.api.streaming.task_polling import task_to_complete_event
from features.api.streaming.types import StreamDependencies

if TYPE_CHECKING:
    from core.tasks.task import Task

    type StreamChunkHandler = Callable[[StreamChunkEvent], Awaitable[None]]
    type UnknownEventHandler = Callable[[Event], Awaitable[None]]

__all__ = ("run_non_streaming_event_loop",)

LOGGER_NAME = "SoAI.features.api.non_streaming_event_loop"
OPERATION_RESPONSES_IDLE_REFRESH = "api_openai.responses.idle_refresh"


async def run_non_streaming_event_loop[ResultT](
    *,
    request: RequestProtocol | None,
    stream_dependencies: StreamDependencies,
    reply_queue: asyncio.Queue[Event] | None = None,
    listener_queue: asyncio.Queue[Event | None] | None = None,
    task_id: str,
    responses_task: Task | None = None,
    timeout: float,
    on_inference_result: Callable[[InferenceResultEvent], Awaitable[ResultT]],
    on_stream_chunk: StreamChunkHandler,
    on_stream_end: Callable[[StreamEndEvent], Awaitable[ResultT]],
    on_task_complete: Callable[[TaskCompleteEvent], Awaitable[ResultT]],
    on_error_event: Callable[[ErrorEvent], Awaitable[ResultT]] | None = None,
    on_closed_queue: Callable[[], Awaitable[ResultT]] | None = None,
    on_unknown_event: UnknownEventHandler | None = None,
    timeout_message: str = (
        "Timed out waiting for non-streaming task result without new task events."
    ),
    timeout_operation: str = "api_openai.non_streaming_event_loop",
) -> ResultT:
    subscription = None
    if listener_queue is None:
        if request is None or reply_queue is None:
            raise StateError("Non-streaming event loop requires a request and reply queue.")
        subscription = await stream_dependencies.acquire_stream_subscription(
            reply_queue,
            task_id=task_id,
        )
        if subscription is None:
            raise_service_unavailable(request, "Task stream unavailable.")
        listener_queue = subscription.queue
    waiter: QueueEventWaiter[Event | None] = QueueEventWaiter(
        listener_queue,
        stream_dependencies.shutdown_event,
    )

    async def _handle_inference_result_event(event: Event | None) -> ResultT:
        if not isinstance(event, InferenceResultEvent):
            raise StateError("Expected InferenceResultEvent.")
        return await on_inference_result(event)

    async def _handle_stream_end_event(event: Event | None) -> ResultT:
        if not isinstance(event, StreamEndEvent):
            raise StateError("Expected StreamEndEvent.")
        return await on_stream_end(event)

    async def _handle_task_complete_event(event: Event | None) -> ResultT:
        if not isinstance(event, TaskCompleteEvent):
            raise StateError("Expected TaskCompleteEvent.")
        if event.success:
            completed_task = await stream_dependencies.task_registry.get(
                task_id, force_refresh=False
            )
            if (
                completed_task is not None
                and completed_task.status == TaskStatus.COMPLETED
                and is_orchestrated_inference_task_type(completed_task.task_type)
                and completed_task.result is not None
                and project_owned_task(completed_task) is None
            ):
                return await on_inference_result(
                    InferenceResultEvent(payload=completed_task.result)
                )
        return await on_task_complete(event)

    async def _handle_stream_chunk_event(event: Event | None) -> None:
        if not isinstance(event, StreamChunkEvent):
            raise StateError("Expected StreamChunkEvent.")
        await on_stream_chunk(event)

    async def _handle_unknown_event(event: Event | None) -> None:
        if event is None or on_unknown_event is None:
            return
        await on_unknown_event(event)

    async def _handle_error_event(event: Event | None) -> ResultT:
        if not isinstance(event, ErrorEvent):
            raise StateError("Expected ErrorEvent.")
        if on_error_event is None:
            return await _handle_unknown_terminal_event(event)
        return await on_error_event(event)

    async def _handle_closed_queue(event: Event | None) -> ResultT:
        if event is not None:
            raise StateError("Expected closed non-streaming queue.")
        if on_closed_queue is None:
            if request is None:
                raise StateError("Non-streaming task stream closed before completion.")
            raise_service_unavailable(request, "Task stream closed before completion.")
        return await on_closed_queue()

    async def _handle_unknown_terminal_event(event: Event | None) -> ResultT:
        if event is not None:
            await _handle_unknown_event(event)
        raise StateError("Non-streaming task ended without a terminal result.")

    terminal_handlers: tuple[TerminalEventHandler[Event | None, ResultT], ...] = (
        TerminalEventHandler(
            matches=lambda event: event is None,
            handler=_handle_closed_queue,
        ),
        TerminalEventHandler(
            matches=lambda event: isinstance(event, ErrorEvent),
            handler=_handle_error_event,
        ),
        TerminalEventHandler(
            matches=lambda event: isinstance(event, InferenceResultEvent),
            handler=_handle_inference_result_event,
        ),
        TerminalEventHandler(
            matches=lambda event: isinstance(event, StreamEndEvent),
            handler=_handle_stream_end_event,
        ),
        TerminalEventHandler(
            matches=lambda event: isinstance(event, TaskCompleteEvent),
            handler=_handle_task_complete_event,
        ),
    )
    progress_handlers: tuple[ProgressEventHandler[Event | None], ...] = (
        ProgressEventHandler(
            matches=lambda event: isinstance(event, StreamChunkEvent),
            handler=_handle_stream_chunk_event,
        ),
        ProgressEventHandler(
            matches=lambda event: isinstance(event, TaskProgressEvent),
            handler=lambda _event: _noop_progress_handler(),
        ),
    )

    next_event: Callable[[float], Awaitable[Event | None]]
    if request is None:
        next_event = waiter.wait
    else:

        async def wait_for_request_event(remaining: float) -> Event | None:
            return await wait_for_non_streaming_event(
                request=request,
                stream_dependencies=stream_dependencies,
                waiter=waiter,
                timeout=remaining,
            )

        next_event = wait_for_request_event

    async def resolve_responses_deadline() -> float | None:
        if responses_task is None or responses_task.task_id != task_id:
            return None
        return await _responses_idle_deadline(
            responses_task, stream_dependencies, listener_queue, timeout
        )

    return await run_inactivity_timeout_event_loop(
        resolve_later_deadline=resolve_responses_deadline if responses_task is not None else None,
        inactivity_timeout_seconds=timeout,
        next_event=next_event,
        terminal_handlers=terminal_handlers,
        progress_handlers=progress_handlers,
        unknown_event_handler=_handle_unknown_event,
        cleanup_callbacks=(
            lambda: uncancel_then_cleanup(waiter.cancel()),
            *(
                (lambda: uncancel_then_cleanup(subscription.close()),)
                if subscription is not None
                else ()
            ),
        ),
        timeout_message=timeout_message,
        timeout_operation=timeout_operation,
    )


async def _noop_progress_handler() -> None:
    return None


async def _responses_idle_deadline(
    expected: Task,
    dependencies: StreamDependencies,
    listener: asyncio.Queue[Event | None],
    timeout: float,
) -> float | None:
    if expected.task_type != TASK_TYPE_OPENAI_RESPONSE or dependencies.shutdown_event.is_set():
        return None
    current = None
    try:
        async with (
            asyncio.timeout(CONTROL_TIMEOUT_SEC),
            dependencies.stream_channel_registry.idle_refresh_slots,
        ):
            if listener.empty():
                current = await dependencies.task_registry.get(expected.task_id, force_refresh=True)
    except RECOVERABLE_EXCEPTIONS as exception:
        log_handled_exception(
            get_logger(LOGGER_NAME),
            exception,
            operation=OPERATION_RESPONSES_IDLE_REFRESH,
            message="Could not verify the waiting Responses request.",
            details={"task_id": expected.task_id},
            level="warning",
        )
    next_check = time.monotonic() + min(timeout, INTERACTIVE_TIMEOUT_SEC)
    if not listener.empty() or dependencies.shutdown_event.is_set():
        return next_check
    if (
        current is None
        or current.task_type != expected.task_type
        or current.task_id != expected.task_id
    ):
        return None
    if (
        current.user_id != expected.user_id
        or current.owner_type != expected.owner_type
        or current.owner_id != expected.owner_id
        or current.cancellation_id != expected.cancellation_id
    ):
        return None
    if current.status.is_terminal():
        listener.put_nowait(task_to_complete_event(current))
        return next_check
    context = current.orchestration_context
    if context is None or current.cancellation_requested_at_ms is not None:
        return None
    budget = context.execution_budget
    if budget is not None:
        if budget.generation != context.execution_generation:
            return None
        return budget.deadline.deadline_monotonic
    if current.status in {
        TaskStatus.PENDING,
        TaskStatus.QUEUED,
        TaskStatus.AWAITING_SCHEDULER,
        TaskStatus.DEDUPED,
        TaskStatus.DISPATCHED,
        TaskStatus.PROCESSING,
    }:
        return next_check
    return None
