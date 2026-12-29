"""SoAI - Durable terminal state for file conversion and its tool call [backend/files/conversion_task.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import (
    current_task_has_pending_cancellation,
    uncancel_then_cleanup,
    wait_for_task_completion,
)
from core.concurrency.ephemeral_tasks import create_ephemeral_task
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import DatabaseError, StateError
from core.files.conversion_lifecycle import CONVERSION_PUBLICATION_STARTED
from core.logging.trace import get_logger
from core.serialization.json import serialize_json_compact_stable_strict
from core.tasks.creation import create
from core.tasks.enums import TaskStatus
from core.tasks.finalization import finalize
from core.tasks.monotonic_task_updates import persist_monotonic_task_update_under_lock
from core.tasks.progress_monotonicity import resolve_monotonic_progress_update
from core.tasks.task_lock_control import task_lock_control
from core.tasks.type_catalog import TASK_OWNER_FILE_EXPLORER_CONVERT, TASK_TYPE_FILE_EXPLORER_OP
from core.timing.constants import YIELD_CONTROL_SEC
from core.timing.epoch import epoch_ms
from core.tool_calls.status_values import (
    TOOL_CALL_STATUS_CANCELLED,
    TOOL_CALL_STATUS_COMPLETED,
    TOOL_CALL_STATUS_ERROR,
    is_active_tool_call_status,
)
from files.conversion_output import conversion_task_id

if TYPE_CHECKING:
    from collections.abc import Coroutine

    from core.errors.payload import ErrorPublicPayload
    from core.tasks.protocols import TaskRegistryProtocol
    from core.tasks.task import Task
    from core.tool_calls.protocols import DatabaseToolCallsProtocol
    from core.types.json import JSONDict

__all__ = (
    "accepted_conversion_storage_call",
    "await_conversion_job",
    "begin_conversion_publication",
    "bind_conversion_tool",
    "create_conversion_task",
    "persist_conversion_tool",
    "settle_conversion_task",
)

LOGGER_NAME = "SoAI.files.conversion_task"
OPERATION = "files.convert.settle"


def accepted_conversion_storage_call(task: Task) -> str:
    value = task.metadata.get("storage_call_id")
    if (
        task.owner_id != TASK_OWNER_FILE_EXPLORER_CONVERT
        or task.task_type != TASK_TYPE_FILE_EXPLORER_OP
        or not isinstance(value, str)
        or not value
        or conversion_task_id(task.user_id, value) != task.task_id
    ):
        raise StateError("The stored file conversion task identity is invalid.")
    return value


async def create_conversion_task(
    registry: TaskRegistryProtocol,
    task_id: str,
    user_id: int,
    cancellation_id: str,
    storage_call_id: str,
    registration_file_id: str | None = None,
) -> Task:
    metadata: JSONDict = {"storage_call_id": storage_call_id}
    if registration_file_id is not None:
        metadata["registration_file_id"] = registration_file_id
    return await uncancel_then_cleanup(
        create(
            registry,
            TASK_TYPE_FILE_EXPLORER_OP,
            user_id,
            TASK_OWNER_FILE_EXPLORER_CONVERT,
            "system",
            task_id=task_id,
            cancellation_id=cancellation_id,
            status=TaskStatus.WORKING,
            metadata=metadata,
        ),
        retain_resources_until_complete=True,
    )


async def begin_conversion_publication(registry: TaskRegistryProtocol, task_id: str) -> None:
    async with task_lock_control(registry, task_id):
        task = await registry.get(task_id)
        if task is None or task.status.is_terminal():
            raise StateError("Conversion publication requires an active owner task.")
        updated = await persist_monotonic_task_update_under_lock(
            registry,
            task,
            resolve_monotonic_progress_update(
                task,
                progress_current=None,
                status_message=None,
                progress_details=CONVERSION_PUBLICATION_STARTED,
            ),
            status=None,
            progress_total=None,
            logger=get_logger(LOGGER_NAME),
            failure_message="Could not durably record conversion publication for %s.",
        )
        if updated is None:
            raise StateError("Could not durably record that conversion publication started.")


async def await_conversion_job(
    operation: Coroutine[None, None, JSONDict], registry: TaskRegistryProtocol, task_id: str
) -> JSONDict:
    job = create_ephemeral_task(operation, name=task_id, log_exceptions=False)
    try:
        return await asyncio.shield(job)
    except asyncio.CancelledError as exception:
        if current_task_has_pending_cancellation():
            if not job.done() and not job.cancelling():
                job.cancel()
            await wait_for_task_completion(
                job, retain_resources_until_complete=True, preserve_cancellation_requests=True
            )
            if not job.cancelled():
                job.exception()
            raise
        task = await registry.get(task_id, force_refresh=True)
        if task is None or not task.status.is_terminal() or task.result is None:
            raise StateError(
                "The cancelled conversion could not confirm its outcome."
            ) from exception
        return task.result


async def bind_conversion_tool(
    database: DatabaseToolCallsProtocol, task_id: str, storage_call_id: str
) -> None:
    row = await database.update_tool_call_result(storage_call_id, owner_task_id=task_id)
    if (
        row is None
        or row.get("owner_task_id") != task_id
        or not is_active_tool_call_status(str(row.get("status", "")))
    ):
        raise StateError("The active conversion tool call could not be claimed.")


async def persist_conversion_tool(
    registry: TaskRegistryProtocol,
    database: DatabaseToolCallsProtocol,
    task: Task,
    storage_call_id: str,
) -> JSONDict | None:
    if not task.status.is_terminal() or task.result is None:
        raise StateError("A conversion tool call requires a settled conversion result.")
    if task.status is TaskStatus.COMPLETED:
        status = TOOL_CALL_STATUS_COMPLETED
        message = None
    elif task.status is TaskStatus.CANCELLED:
        status = TOOL_CALL_STATUS_CANCELLED
        message = "File conversion cancelled."
    else:
        status = TOOL_CALL_STATUS_ERROR
        message = task.public_error_message or "File conversion failed."
    terminal_at_ms = task.completed_at_ms or epoch_ms()
    result = serialize_json_compact_stable_strict(task.result)
    settlement_attempted = False
    async with task_lock_control(registry, task.task_id):
        for attempt in range(3):
            try:
                row = await database.get_tool_call_by_storage_id(storage_call_id)
                if row is None or row.get("owner_task_id") != task.task_id:
                    return None
                if is_active_tool_call_status(str(row.get("status", ""))):
                    settlement_attempted = True
                    row = await database.finalize_active_tool_call_with_result(
                        storage_call_id,
                        status=status,
                        tool_result=result,
                        error_message=message,
                        duration_ms=max(0, terminal_at_ms - task.created_at_ms),
                        completed_at_ms=terminal_at_ms,
                    )
                if row is not None and row.get("status") != status:
                    raise StateError("Conversion and tool call terminal outcomes differ.")
                return row if settlement_attempted else None
            except DatabaseError as exception:
                if not exception.is_transient or attempt == 2:
                    raise
                await asyncio.sleep(YIELD_CONTROL_SEC)
    raise StateError("Conversion tool settlement exhausted its bounded attempts.")


async def settle_conversion_task(
    registry: TaskRegistryProtocol,
    database: DatabaseToolCallsProtocol,
    task: Task,
    status: TaskStatus,
    *,
    result: JSONDict,
    storage_call_id: str,
    public_error: ErrorPublicPayload | None = None,
) -> None:
    async def settle() -> None:
        terminal = await finalize(
            registry,
            task.task_id,
            status,
            result=result,
            public_error=public_error,
            error_message=public_error.message if public_error is not None else None,
        )
        if terminal is None or terminal.status is not status:
            raise StateError("The conversion task could not record the settled outcome.")
        try:
            await persist_conversion_tool(registry, database, terminal, storage_call_id)
        except DatabaseError as exception:
            log_handled_exception(
                get_logger(LOGGER_NAME),
                exception,
                message="Conversion tool state will be reconciled from its durable task.",
                operation=OPERATION,
                details={"task_id": task.task_id},
                level="warning",
            )

    await uncancel_then_cleanup(settle(), retain_resources_until_complete=True)
