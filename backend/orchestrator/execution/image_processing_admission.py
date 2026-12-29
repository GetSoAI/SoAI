"""SoAI - Image PROCESSING admission after invocation is authorized [backend/orchestrator/execution/image_processing_admission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from core.logging.trace import get_logger
from core.tasks.enums import TaskStatus
from core.tasks.errors import TASK_STATE_PERSISTENCE_FAILED_MESSAGE
from core.tasks.orchestration_persistence import persist_with_logging
from core.tasks.status_transitions import update_status
from core.tasks.task import Task
from orchestrator.execution.image_invocation_dependencies import ImageInvocationDependencies

__all__ = ("admit_image_processing",)

LOGGER_NAME = "SoAI.orchestrator.execution.image_processing_admission"
OPERATION_ADMIT_IMAGE_PROCESSING = "orchestrator.execution.admit_image_processing"


async def admit_image_processing(deps: ImageInvocationDependencies, task: Task) -> Task | None:
    if task.status is TaskStatus.PROCESSING:
        return task
    task_registry = deps.results.registry
    processing_task = await update_status(
        task_registry, task.task_id, TaskStatus.PROCESSING, expected_task=task
    )
    if processing_task is None:
        return None
    success, _ = await persist_with_logging(
        task_registry,
        task.task_id,
        logger=get_logger(LOGGER_NAME),
        operation=OPERATION_ADMIT_IMAGE_PROCESSING,
    )
    if not success:
        await deps.outcomes.fail_task(
            processing_task, TASK_STATE_PERSISTENCE_FAILED_MESSAGE, allow_failover=False
        )
        return None
    await deps.results.active_inferences.update_expected_task(processing_task)
    return processing_task
