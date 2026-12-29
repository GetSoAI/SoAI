"""SoAI - Orchestrator requeue context preparation [backend/orchestrator/requeue_preparation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from core.studio.execution_policy import resolve_task_image_execution
from core.tasks.orchestration_authority import is_current_routing_binding
from core.tasks.orchestration_context import OrchestrationContext
from core.tasks.task import Task

if TYPE_CHECKING:
    from core.tasks.protocols import TaskRegistryProtocol

__all__ = (
    "REQUEUE_BLOCKED_BY_DELIVERY_MESSAGE",
    "RequeueAttemptResult",
    "RequeueTaskResolution",
    "is_requeue_blocked_by_delivery",
    "prepare_task_for_requeue",
    "resolve_current_requeue_task",
)

REQUEUE_BLOCKED_BY_DELIVERY_MESSAGE = "Cannot requeue task after delivery started."


@dataclass(frozen=True, slots=True)
class RequeueAttemptResult:
    task: Task
    requeued: bool
    blocked_by_delivery: bool
    superseded: bool = False


@dataclass(frozen=True, slots=True)
class RequeueTaskResolution:
    task: Task
    rejection: RequeueAttemptResult | None


async def resolve_current_requeue_task(
    task_registry: TaskRegistryProtocol, expected: Task
) -> RequeueTaskResolution:
    current = await task_registry.get(expected.task_id)
    if current is not None and (
        not is_current_routing_binding(expected, current) or current.status != expected.status
    ):
        return RequeueTaskResolution(
            expected, RequeueAttemptResult(expected, False, False, superseded=True)
        )
    task = current if current is not None else expected
    checkpoint = task.require_orchestration_context().translation_checkpoint
    if checkpoint is not None and not checkpoint.can_replay:
        return RequeueTaskResolution(task, RequeueAttemptResult(task, False, False))
    execution = resolve_task_image_execution(task)
    if execution is not None and not execution.can_authorize_attempt:
        return RequeueTaskResolution(task, RequeueAttemptResult(task, False, False))
    return RequeueTaskResolution(task, None)


def is_requeue_blocked_by_delivery(context: OrchestrationContext) -> bool:
    return bool(context.delivery_in_progress or context.streaming_started)


def prepare_task_for_requeue(
    task: Task,
    *,
    clear_parameter_snapshot: bool = False,
) -> Task:
    image_execution = resolve_task_image_execution(task)
    if image_execution is not None and not image_execution.can_authorize_attempt:
        return task
    context = task.require_orchestration_context()
    if is_requeue_blocked_by_delivery(context):
        return task
    if (
        clear_parameter_snapshot
        and image_execution is None
        and context.translation_checkpoint is None
    ):
        next_routing_key = (
            context.execution_universal_ids[0]
            if context.execution_universal_ids
            else context.routing_key
        )
        context = replace(
            context,
            parameter_snapshot=None,
            startup_params={},
            inference_params={},
            parameter_version=None,
            startup_param_fingerprint=None,
            plugin_name=None,
            routing_key=next_routing_key,
            execution_generation=context.execution_generation + 1,
        )
    context = replace(context, is_requeued=True)
    context = context.with_reset_delivery_state()
    return task.with_orchestration_context(context)
