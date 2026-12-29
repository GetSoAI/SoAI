"""SoAI - Deferred inference outcome settlement after owned cleanup [backend/orchestrator/execution/deferred_outcome_settlement.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.orchestrator.protocols_queue import QueueCycleType
from core.tasks.orchestration_authority import is_current_routing_binding
from core.tasks.task import Task
from core.tasks.task_lock_control import load_task_with_drop_control, task_lock_control
from orchestrator.execution.image_result_dependencies import ImageResultDependencies
from orchestrator.execution.image_terminal_cleanup import (
    settle_idle_image_private_resources,
    settle_image_private_resources,
)
from orchestrator.execution.internal_protocols import OutcomeManagerProtocol
from orchestrator.execution.invocation_outcome import (
    DeferredExecutionFailure,
    RoutingRejection,
    StudioInvocationResult,
    TranslationInvocationResult,
)
from orchestrator.execution.routing_rejection import requeue_rejected_execution
from orchestrator.execution.studio_output_settlement import settle_studio_output
from orchestrator.execution.translation_dependencies import TranslationExecutionDependencies
from orchestrator.execution.translation_settlement import settle_translation_invocation
from orchestrator.queueing.internal_protocols import QueueServiceView

if TYPE_CHECKING:
    from orchestrator.execution.invocation_outcome import DeferredInferenceOutcome

__all__ = (
    "close_owned_plugin_cycle",
    "complete_inference_cleanup",
    "settle_deferred_execution_outcome",
)


async def settle_deferred_execution_outcome(
    outcome: DeferredInferenceOutcome | None,
    *,
    queue: QueueServiceView,
    outcomes: OutcomeManagerProtocol,
    image_results: ImageResultDependencies,
    translation: TranslationExecutionDependencies,
    cleanup_complete: bool = True,
) -> None:
    if isinstance(outcome, RoutingRejection):
        await requeue_rejected_execution(queue, outcomes, outcome)
    elif isinstance(outcome, StudioInvocationResult):
        await uncancel_then_cleanup(
            settle_studio_output(
                queue, outcomes, image_results, outcome, cleanup_complete=cleanup_complete
            ),
            retain_resources_until_complete=True,
        )
    elif isinstance(outcome, TranslationInvocationResult):
        await uncancel_then_cleanup(
            settle_translation_invocation(
                translation, outcomes, outcome, cleanup_complete=cleanup_complete
            ),
            retain_resources_until_complete=True,
        )
    elif isinstance(outcome, DeferredExecutionFailure):
        await outcomes.fail_task(
            outcome.task,
            outcome.reason,
            allow_failover=outcome.allow_failover,
            error_type=outcome.error_type,
            reason_is_public=outcome.reason_is_public,
            public_error=outcome.public_error,
        )
        await settle_image_private_resources(image_results, outcome.task)


async def close_owned_plugin_cycle(queue: QueueServiceView, task: Task) -> None:
    async with task_lock_control(queue.task_registry, task.task_id) as lock_control:
        current = await load_task_with_drop_control(queue.task_registry, lock_control, task.task_id)
        if current is not None and not current.status.is_terminal():
            if not is_current_routing_binding(task, current):
                return
        await queue.cycles.close_cycle(task, QueueCycleType.PLUGIN)


async def complete_inference_cleanup(
    queue: QueueServiceView,
    image_results: ImageResultDependencies,
    task: Task,
    completion: asyncio.Future[bool],
    *,
    registry_clean: bool,
    engine_clean: bool,
) -> None:
    try:
        await uncancel_then_cleanup(
            close_owned_plugin_cycle(queue, task), retain_resources_until_complete=True
        )
        if registry_clean and engine_clean:
            await uncancel_then_cleanup(settle_idle_image_private_resources(image_results, task))
        completion.set_result(registry_clean and engine_clean)
    finally:
        if not completion.done():
            completion.set_result(False)
