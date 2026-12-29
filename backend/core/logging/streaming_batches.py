"""SoAI - Streaming log batch generator [backend/core/logging/streaming_batches.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import AsyncGenerator, Callable
from typing import TYPE_CHECKING

from core.concurrency.bounded_blocking import BoundedBlockingPool, run_bounded_blocking_call
from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.deadlines import deadline_remaining
from core.concurrency.task_groups import QueueEventWaiter
from core.errors.exceptions import SoAITimeoutError, ValidationError
from core.logging.formatter_support import resolve_log_level
from core.logging.handlers.streaming import StreamingLogHandler
from core.logging.severity import CANONICAL_LOG_LEVELS, canonical_log_level

if TYPE_CHECKING:
    from core.types.json import JSONDict

__all__ = ("stream_log_batches",)


async def stream_log_batches(
    *,
    handler: StreamingLogHandler,
    source: str,
    batch_size: int,
    timeout: float,
    shutdown_event: asyncio.Event,
    idle_ping_interval: float,
    min_batch_interval: float,
    history_limit: int | None,
    minimum_level: str | None = None,
    scoped: bool = False,
    history_pool: BoundedBlockingPool | None = None,
    get_current_handler: Callable[[str], StreamingLogHandler | None],
) -> AsyncGenerator[JSONDict]:
    if batch_size <= 0:
        raise ValidationError("batch_size must be a positive integer.")
    if history_limit is not None and history_limit <= 0:
        raise ValidationError("history_limit must be a positive integer.")
    if scoped and (minimum_level is not None and minimum_level not in CANONICAL_LOG_LEVELS):
        raise ValidationError("minimum_level must be null or a canonical severity.")
    if scoped and history_pool is None:
        raise ValidationError("Scoped log history executor is unavailable.")
    queue: asyncio.Queue[JSONDict] = asyncio.Queue(maxsize=max(1, handler.capacity))
    heartbeat_interval = max(float(idle_ping_interval or 0.0), 0.0)
    batch_interval = max(float(min_batch_interval or 0.0), 0.0)
    last_activity = time.monotonic()
    waiter = QueueEventWaiter(queue, shutdown_event)
    try:
        if scoped:
            handler.set_loop(asyncio.get_running_loop())
            effective_level = max(
                handler.level,
                resolve_log_level(minimum_level or canonical_log_level(handler.level)),
            )
            watermark, snapshot = handler.register_scoped_listener(queue, effective_level)
            metadata: JSONDict = {
                "handler_id": handler.history.instance_id,
                "watermark": watermark,
                "history_capacity": handler.history.capacity,
                "backend_level": canonical_log_level(handler.level),
                "effective_minimum": canonical_log_level(effective_level),
                "history_limit": min(
                    history_limit or handler.history.capacity, handler.history.capacity
                ),
            }
            yield {"type": "subscribed", **metadata}
            if history_pool is None:
                raise ValidationError("Scoped log history executor is unavailable.")
            history = await run_bounded_blocking_call(
                history_pool,
                handler.history.select,
                snapshot,
                history_limit or handler.history.capacity,
                total_timeout_sec=timeout,
            )
        else:
            metadata = {}
            handler.add_listener(queue)
            history = handler.get_recent(
                handler.capacity if history_limit is None else min(history_limit, handler.capacity)
            )
        if scoped or history:
            yield {"type": "batch", "mode": "history", "entries": history, **metadata}
        while not shutdown_event.is_set():
            if scoped and get_current_handler(source) is not handler:
                yield {"type": "reconfigured"}
                break
            batch: deque[JSONDict] = deque(maxlen=batch_size)
            try:
                event = await waiter.wait(timeout=timeout)
                if event is None:
                    break
                batch.append({**event})
                if batch_interval > 0.0:
                    deadline = time.monotonic() + batch_interval
                    while len(batch) < batch_size:
                        remaining = deadline_remaining(deadline)
                        if remaining <= 0:
                            break
                        try:
                            next_event = await waiter.wait(timeout=remaining)
                        except (SoAITimeoutError, TimeoutError):
                            break
                        if next_event is None:
                            return
                        batch.append({**next_event})
                else:
                    while len(batch) < batch_size:
                        try:
                            batch.append({**queue.get_nowait()})
                        except asyncio.QueueEmpty:
                            break
                yield {"type": "batch", "mode": "live", "entries": list(batch), **metadata}
                last_activity = time.monotonic()
            except (SoAITimeoutError, TimeoutError):
                if get_current_handler(source) is not handler:
                    yield {"type": "reconfigured"}
                    break
                if heartbeat_interval:
                    now_ts = time.monotonic()
                    if now_ts - last_activity >= heartbeat_interval:
                        yield {"type": "heartbeat"}
                        last_activity = now_ts
                continue
    finally:
        handler.remove_listener(queue)
        await uncancel_then_cleanup(waiter.cancel())
