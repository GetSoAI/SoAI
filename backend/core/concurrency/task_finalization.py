"""SoAI - Async task finalization helpers [backend/core/concurrency/task_finalization.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio

__all__ = ("cancel_and_await_task",)


async def cancel_and_await_task[T](task: asyncio.Task[T] | None) -> None:
    if task is None:
        return
    if task.done():
        if not task.cancelled():
            await task
        return
    owner = asyncio.current_task()
    task.cancel()
    if owner is not None and owner.cancelling():
        results = await asyncio.gather(task, return_exceptions=True)
        if isinstance(results[0], BaseException) and not task.cancelled():
            await task
        return
    try:
        await task
    except asyncio.CancelledError:
        if owner is not None and owner.cancelling():
            raise
        return
    if owner is not None and owner.cancelling():
        raise asyncio.CancelledError
