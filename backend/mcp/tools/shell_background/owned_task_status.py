"""SoAI - Background shell owned-task terminal status mapping [backend/mcp/tools/shell_background/owned_task_status.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import uncancel_and_wait, uncancel_then_cleanup
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.execution.owned_execution_tasks import (
    finalize_owned_execution_task,
)
from core.tool_calls.status_values import (
    TOOL_CALL_STATUS_CANCELLED,
    TOOL_CALL_STATUS_COMPLETED,
    TOOL_CALL_STATUS_ERROR,
)
from mcp.tools.shell_background.watcher import ShellBackgroundWatch, run_background_shell_watch

if TYPE_CHECKING:
    from core.logging.protocols import LoggerProtocol
    from core.tasks.protocols import TaskRegistryProtocol

__all__ = (
    "ShellBackgroundOwnedTaskTerminalStatus",
    "resolve_owned_task_terminal_status",
    "run_owned_shell_watch",
)


@dataclass(frozen=True, slots=True)
class ShellBackgroundOwnedTaskTerminalStatus:
    status_message: str
    error_message: str | None


def resolve_owned_task_terminal_status(final_status: str) -> ShellBackgroundOwnedTaskTerminalStatus:
    if final_status == TOOL_CALL_STATUS_COMPLETED:
        return ShellBackgroundOwnedTaskTerminalStatus(
            status_message="Completed",
            error_message=None,
        )
    return ShellBackgroundOwnedTaskTerminalStatus(
        status_message="Failed",
        error_message="Background shell failed.",
    )


OPERATION_SHELL_BACKGROUND_RUN = "mcp.tools.shell_background.service.run_owned_watch"


async def run_owned_shell_watch(
    *,
    watch: ShellBackgroundWatch,
    owner_task_id: str,
    task_registry: TaskRegistryProtocol,
    logger: LoggerProtocol,
) -> None:
    try:
        final_status = await run_background_shell_watch(watch)
    except asyncio.CancelledError:
        await uncancel_then_cleanup(
            finalize_owned_execution_task(
                task_registry,
                owner_task_id=owner_task_id,
                final_status=TOOL_CALL_STATUS_CANCELLED,
                status_message="Cancelled",
                error_message="Shell cancelled.",
            ),
        )
        raise
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        coerced = coerce_to_soai_error(
            exception,
            operation=OPERATION_SHELL_BACKGROUND_RUN,
        )
        log_exception(
            logger,
            coerced,
            message="Background shell watch task failed unexpectedly.",
            operation=OPERATION_SHELL_BACKGROUND_RUN,
            details={"owner_task_id": owner_task_id},
        )
        await uncancel_and_wait(
            finalize_owned_execution_task(
                task_registry,
                owner_task_id=owner_task_id,
                final_status=TOOL_CALL_STATUS_ERROR,
                status_message="Failed",
                error_message=coerced.message,
            ),
        )
        return
    terminal_status = resolve_owned_task_terminal_status(final_status)
    await uncancel_and_wait(
        finalize_owned_execution_task(
            task_registry,
            owner_task_id=owner_task_id,
            final_status=final_status,
            status_message=terminal_status.status_message,
            error_message=terminal_status.error_message,
        ),
    )
