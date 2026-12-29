"""SoAI - Streaming chunk delivery to task reply queues [backend/orchestrator/execution/stream_delivery.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from core.concurrency.deadlines import deadline_after
from core.errors.exception_logging import log_exception
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.events.types_models_streaming import StreamChunkEvent
from core.logging.protocols import TraceLogger
from core.tasks.task import Task
from core.tasks.task_lock_control import load_task_with_drop_control, task_lock_control
from core.timing.constants import SHORT_POLL_INTERVAL_SEC
from orchestrator.execution.streaming import ChunkDeliveryTimeoutError

if TYPE_CHECKING:
    from core.orchestrator.protocols_queue import OrchestratorQueueProtocol

__all__ = ("deliver_stream_chunk", "try_deliver_stream_chunks")

OPERATION_ORCHESTRATOR_EXECUTION_STREAM_DELIVERY_DELIVER_STREAM_CHUNK = (
    "orchestrator.execution.stream_delivery.deliver_stream_chunk"
)


async def deliver_stream_chunk(
    *,
    task: Task,
    chunk_bytes: bytes,
    streaming_chunk_delivery_timeout: float,
    operation: str,
    logger: TraceLogger,
    attempt_queue: OrchestratorQueueProtocol | None = None,
) -> None:
    reply_queue = task.reply_queue
    if reply_queue is None:
        return
    try:
        event = StreamChunkEvent(chunk=chunk_bytes)
        if attempt_queue is None:
            await asyncio.wait_for(
                reply_queue.put(event),
                timeout=streaming_chunk_delivery_timeout,
            )
        else:
            deadline = deadline_after(streaming_chunk_delivery_timeout)
            registry = attempt_queue.task_registry
            async with asyncio.timeout_at(deadline.deadline_monotonic):
                while not deadline.expired():
                    async with task_lock_control(registry, task.task_id) as lock:
                        current = await load_task_with_drop_control(
                            registry, lock, task.task_id, expected_task=task
                        )
                        if (
                            current is None
                            or current.status.is_terminal()
                            or current.reply_queue is not reply_queue
                            or await attempt_queue.is_task_cancelled(current)
                        ):
                            raise asyncio.CancelledError()
                        if not reply_queue.full() and not deadline.expired():
                            reply_queue.put_nowait(event)
                            return
                    await asyncio.sleep(min(SHORT_POLL_INTERVAL_SEC, deadline.remaining_seconds()))
                raise TimeoutError("The current speech delivery deadline expired.")
    except TimeoutError as exception:
        raise ChunkDeliveryTimeoutError(streaming_chunk_delivery_timeout) from exception
    except RECOVERABLE_EXCEPTIONS as exception:
        log_exception(
            logger,
            exception,
            message=f"Failed to deliver streaming chunk for task [{task.task_id}]",
            operation=OPERATION_ORCHESTRATOR_EXECUTION_STREAM_DELIVERY_DELIVER_STREAM_CHUNK,
            details={"task_id": task.task_id, "operation": operation},
        )
        raise


async def try_deliver_stream_chunks(
    *,
    task: Task,
    chunks: tuple[bytes, ...],
    streaming_chunk_delivery_timeout: float,
    operation: str,
    logger: TraceLogger,
) -> bool:
    try:
        for chunk_bytes in chunks:
            await deliver_stream_chunk(
                task=task,
                chunk_bytes=chunk_bytes,
                streaming_chunk_delivery_timeout=streaming_chunk_delivery_timeout,
                operation=operation,
                logger=logger,
            )
    except HANDLED_RUNTIME_EXCEPTIONS:
        return False
    return True
