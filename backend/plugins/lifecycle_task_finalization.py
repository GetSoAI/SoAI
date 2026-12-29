"""SoAI - Plugin lifecycle task finalization on errors [backend/plugins/lifecycle_task_finalization.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio

from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.public_projection import project_public_error
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.logging.trace import get_logger
from core.runtime.request_context import RequestContext
from core.tasks.enums import TaskStatus
from core.tasks.protocols import TaskRegistryProtocol
from plugins.lifecycle_dependencies import PluginLifecycleDependencies
from plugins.lifecycle_scope_exit import finalize_scope_exit_if_needed

__all__ = ("finalize_task_on_error", "settle_scheduled_command")

LOGGER_NAME = "SoAI.plugins.lifecycle_task_finalization"
OPERATION = "plugin_lifecycle.finalize_task_on_error"


async def finalize_task_on_error(
    deps: PluginLifecycleDependencies,
    registry: TaskRegistryProtocol,
    *,
    task_id: str | None,
    exception: BaseException,
    mutation_fencing_token: int | None = None,
) -> None:
    logger = get_logger(LOGGER_NAME)
    if not task_id:
        return
    try:
        record = await registry.get(task_id, force_refresh=True)
        if record is None or record.status.is_terminal():
            return
        if (
            record.status == TaskStatus.INPUT_REQUIRED
            and mutation_fencing_token is not None
            and await registry.database_tasks.get_suspended_backend_install(
                task_id, claim_fence=mutation_fencing_token, plugin_name=None
            )
            is not None
        ):
            return
        if isinstance(exception, asyncio.CancelledError):
            await deps.task_cancel(
                registry,
                task_id,
                reason="Operation cancelled",
                mutation_fencing_token=mutation_fencing_token,
            )
        else:
            error = coerce_to_soai_error(exception)
            public_error = project_public_error(error)
            await deps.task_finalize(
                registry,
                task_id,
                TaskStatus.FAILED,
                error_code=error.http_status,
                error_type=str(public_error.code),
                error_message=str(exception),
                public_error=public_error,
                mutation_fencing_token=mutation_fencing_token,
            )
    except RECOVERABLE_EXCEPTIONS as finalize_exception:
        log_exception(
            logger,
            finalize_exception,
            message="Failed to finalize unified task after lifecycle error.",
            operation=OPERATION,
            details={"task_id": task_id},
            level="warning",
        )


async def settle_scheduled_command(
    deps: PluginLifecycleDependencies,
    completed: asyncio.Task[None],
    *,
    context: RequestContext,
    plugin_name: str | None,
) -> None:
    exception = asyncio.CancelledError() if completed.cancelled() else completed.exception()
    if exception is not None:
        await finalize_task_on_error(
            deps,
            deps.task_registry,
            task_id=context.task_id,
            exception=exception,
            mutation_fencing_token=context.mutation_fencing_token,
        )
        return
    await finalize_scope_exit_if_needed(
        deps,
        unified_task_id=context.task_id,
        task_type=completed.get_name(),
        plugin_name=plugin_name,
        mutation_fencing_token=context.mutation_fencing_token,
    )
