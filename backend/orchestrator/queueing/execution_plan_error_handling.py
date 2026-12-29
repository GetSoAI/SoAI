"""SoAI - Execution plan reservation error handling [backend/orchestrator/queueing/execution_plan_error_handling.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception, log_handled_exception
from core.errors.exceptions import SoAIError
from core.errors.http_status_classification import resolve_execution_error_type_for_http_status
from core.errors.public_projection import project_public_error
from core.events.types_models_requests import InferenceRequestReceived
from core.orchestrator.protocols_queue import OrchestratorQueueProtocol
from core.tasks.failure_events import send_error_event_and_finalize
from core.tasks.task import Task
from core.types.json import JSONDict
from orchestrator.queueing.execution_reservations import change_execution_reservation
from orchestrator.queueing.internal_protocols import QueueServiceView

if TYPE_CHECKING:
    from core.logging.protocols import LoggerProtocol

__all__ = (
    "release_execution_plan_reservation_after_cancellation",
    "run_execution_plan_with_reservation_guard",
    "settle_execution_plan_preparation_failure",
)


async def release_execution_plan_reservation_after_cancellation(
    *,
    queue: OrchestratorQueueProtocol,
    task: Task,
) -> None:
    await uncancel_then_cleanup(change_execution_reservation(queue, task, None))


async def run_execution_plan_with_reservation_guard[ExecutionPlanResult](
    *,
    operation: str,
    message: str,
    logger: LoggerProtocol,
    queue: OrchestratorQueueProtocol,
    task: Task,
    details: JSONDict,
    awaitable: Awaitable[ExecutionPlanResult],
) -> ExecutionPlanResult:
    try:
        return await awaitable
    except asyncio.CancelledError:
        await release_execution_plan_reservation_after_cancellation(
            queue=queue,
            task=task,
        )
        raise
    except Exception as exception:
        coerced = coerce_to_soai_error(
            exception,
            operation=operation,
        )
        log_exception(
            logger,
            coerced,
            message=message,
            operation=operation,
            details=details,
        )
        await uncancel_then_cleanup(change_execution_reservation(queue, task, None))
        raise


async def settle_execution_plan_preparation_failure(
    *,
    queue: QueueServiceView,
    event: InferenceRequestReceived,
    task_id: str,
    task: Task,
    exception: Exception,
    operation: str,
    logger: LoggerProtocol,
) -> None:
    coerced = coerce_to_soai_error(exception, operation=operation)
    details: JSONDict = {"task_id": task_id}
    if isinstance(exception, SoAIError):
        log_handled_exception(
            logger,
            coerced,
            message="Pre-created inference task admission was rejected during preparation.",
            operation=operation,
            details=details,
            level="debug",
        )
    else:
        log_exception(
            logger,
            coerced,
            message="Failed to prepare pre-created inference task admission.",
            operation=operation,
            details=details,
        )
    await uncancel_then_cleanup(change_execution_reservation(queue, task, None))
    public_error = project_public_error(
        coerced,
        trace_id=event.context.trace_id if event.context is not None else None,
    )
    await send_error_event_and_finalize(
        event.reply_channel,
        public_error.message,
        resolve_execution_error_type_for_http_status(coerced.http_status),
        registry=queue.task_registry,
        task_id=task_id,
        public_error=public_error,
        expected_task=task,
    )
