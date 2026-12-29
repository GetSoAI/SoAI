"""SoAI - Media operation cancellation token racing [backend/core/media/cancellation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import TYPE_CHECKING

from core.concurrency.cancellation import TaskCancelledError
from core.concurrency.cancellation_cleanup import cancellation_cleanup, deliver_pending_cancellation
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.concurrency.task_groups import cancel_and_await
from core.errors.exceptions import SoAITimeoutError, StateError
from core.tasks.awaitable_cleanup import try_close_unawaited

if TYPE_CHECKING:
    from core.concurrency.protocols import CancellationTokenProtocol

__all__ = ("await_media_operation",)


async def await_media_operation[T](
    operation: Coroutine[None, None, T],
    cancellation_token: CancellationTokenProtocol | None,
    *,
    extraction_deadline: float,
) -> T:
    deadline = MonotonicDeadline(extraction_deadline)
    try:
        if cancellation_token is not None:
            cancellation_token.raise_if_cancelled()
        if deadline.expired():
            raise SoAITimeoutError("Media extraction deadline exceeded.")
    except (asyncio.CancelledError, TaskCancelledError, SoAITimeoutError):
        try_close_unawaited(operation)
        raise
    operation_task = create_ephemeral_task(operation, name="media-operation", log_exceptions=False)
    cancellation_task: asyncio.Task[None] | None = None
    try:
        if cancellation_token is not None:
            cancellation_task = create_ephemeral_task(
                cancellation_token.wait(),
                name=f"media-cancellation:{cancellation_token.cancellation_id}",
                log_exceptions=False,
            )
        watched = (
            (operation_task,) if cancellation_task is None else (operation_task, cancellation_task)
        )
        done, _pending = await asyncio.wait(
            watched,
            return_when=asyncio.FIRST_COMPLETED,
            timeout=deadline.remaining_seconds(),
        )
        if operation_task not in done:
            if cancellation_token is not None:
                cancellation_token.raise_if_cancelled()
            if cancellation_task is not None and cancellation_task in done:
                cancellation_task.result()
                raise StateError("Media cancellation watcher completed without cancellation.")
            raise SoAITimeoutError("Media extraction deadline exceeded.")
        result = operation_task.result()
    finally:
        await cancellation_cleanup(
            cancel_and_await(
                (operation_task, cancellation_task), task_label="media operation race"
            ),
            retain_resources_until_complete=True,
        )
    await deliver_pending_cancellation()
    if cancellation_token is not None:
        cancellation_token.raise_if_cancelled()
    if deadline.expired():
        raise SoAITimeoutError("Media extraction deadline exceeded.")
    return result
