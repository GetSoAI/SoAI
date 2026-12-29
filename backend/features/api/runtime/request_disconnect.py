"""SoAI - Request disconnect cancellation bridge [backend/features/api/runtime/request_disconnect.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import sys
import threading
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from starlette.requests import ClientDisconnect

from core.concurrency.cancellation_cleanup import (
    current_task_has_pending_cancellation,
    uncancel_and_wait,
)
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.concurrency.wait_race import wait_for_first_completed_tasks
from core.errors.exception_logging import log_exception
from core.logging.trace import get_logger
from core.runtime.request_trace_id import get_request_trace_id
from core.timing.constants import ASYNC_POLL_SLICE_SEC

if TYPE_CHECKING:
    from fastapi import Request

__all__ = ("run_with_request_disconnect_watch",)

_LOGGER_NAME = "SoAI.features.api.request_disconnect"
OPERATION_DISCONNECT_SETTLE = "api_runtime.request_disconnect.settle"


async def _watch_request_disconnect(request: Request, cancellation_event: threading.Event) -> bool:
    while not cancellation_event.is_set():
        if await request.is_disconnected():
            return True
        await asyncio.sleep(ASYNC_POLL_SLICE_SEC)
    return False


async def run_with_request_disconnect_watch[ResultT](
    request: Request,
    operation: Callable[[threading.Event], Awaitable[ResultT]],
    *,
    cancel_operation_on_disconnect: bool = False,
) -> ResultT:
    cancellation_event = threading.Event()

    async def run_operation() -> ResultT:
        return await operation(cancellation_event)

    watch_task = create_ephemeral_task(
        _watch_request_disconnect(request, cancellation_event),
        name="request-disconnect-watch",
        log_exceptions=False,
    )
    tasks: set[asyncio.Task[bool | ResultT]] = {watch_task}
    observed_tasks: set[asyncio.Task[bool | ResultT]] = set()
    try:
        operation_task = create_ephemeral_task(
            run_operation(),
            name="request-disconnect-operation",
            log_exceptions=False,
        )
        tasks.add(operation_task)
        await wait_for_first_completed_tasks(tasks, cancel_pending=False)
        cancelled_for_disconnect = False
        if not operation_task.done():
            observed_tasks.add(watch_task)
            disconnected = watch_task.result()
            if disconnected and cancel_operation_on_disconnect and not operation_task.cancelling():
                cancelled_for_disconnect = operation_task.cancel()
            cancellation_event.set()
            await wait_for_first_completed_tasks({operation_task}, cancel_pending=False)
        observed_tasks.add(operation_task)
        try:
            return operation_task.result()
        except asyncio.CancelledError as exception:
            if cancelled_for_disconnect and not current_task_has_pending_cancellation():
                raise ClientDisconnect() from exception
            raise
    finally:
        primary_exception = sys.exception()
        cancellation_event.set()
        pending_tasks = {task for task in tasks if not task.done()}
        if pending_tasks:
            for task in pending_tasks:
                if not task.cancelling():
                    task.cancel()
            await uncancel_and_wait(
                asyncio.wait(pending_tasks),
                retain_resources_until_complete=True,
            )
        for task in tasks - observed_tasks:
            if task.cancelled():
                continue
            failure = task.exception()
            if failure is not None:
                log_exception(
                    get_logger(_LOGGER_NAME),
                    failure,
                    message="Request disconnect task failed while settling the operation.",
                    operation=OPERATION_DISCONNECT_SETTLE,
                    trace_id=get_request_trace_id(request),
                    details={"task_name": task.get_name()},
                )
        if (primary_exception is None or isinstance(primary_exception, ClientDisconnect)) and (
            current_task_has_pending_cancellation()
        ):
            raise asyncio.CancelledError()
