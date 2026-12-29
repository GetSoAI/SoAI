"""SoAI - Background task logging utilities [backend/core/tasks/logging.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio

from core.concurrency.cancellation import TaskCancelledError
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception, resolve_failure_log_level
from core.logging.protocols import LoggerProtocol

__all__ = ("log_task_exception",)

OPERATION = "task_helper.log_task_exception"


def _unhandled_exception_kind(exception: BaseException) -> str:
    return "grouped exception" if isinstance(exception, ExceptionGroup) else "exception"


def log_task_exception[TaskResult](task: asyncio.Task[TaskResult], logger: LoggerProtocol) -> None:
    exception: BaseException | None
    try:
        exception = task.exception()
    except asyncio.CancelledError:
        logger.debug("Background task '%s' was cancelled.", task.get_name())
        return
    except asyncio.InvalidStateError as state_error:
        exception = state_error
    if exception is None:
        return
    if isinstance(exception, TaskCancelledError):
        logger.debug("Background task '%s' was cancelled.", task.get_name())
    elif isinstance(exception, Exception):
        exception_kind = _unhandled_exception_kind(exception)
        log_exception(
            logger,
            coerce_to_soai_error(exception, operation=OPERATION),
            message=f"Unhandled {exception_kind} in background task '{task.get_name()}'",
            operation=OPERATION,
            level=resolve_failure_log_level(exception),
        )
    else:
        raise exception
