"""SoAI - Inference budget admission and accepted image deadlines [backend/orchestrator/execution/execution_budget_admission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace

from core.errors.exceptions import StateError
from core.logging.trace import get_logger
from core.studio.execution_policy import resolve_task_image_budget, resolve_task_image_execution
from core.tasks.execution_budget import (
    ExecutionBudget,
    ExecutionBudgetPhase,
    ExecutionLimit,
    earliest_execution_budget,
)
from core.tasks.orchestration_authority import (
    is_current_routing_binding,
    is_current_routing_context,
)
from core.tasks.orchestration_context import OrchestrationContext
from core.tasks.orchestration_context_cache import update_orchestration_context_from_current
from core.tasks.protocols import TaskRegistryProtocol
from core.tasks.task import Task
from core.timing.epoch import epoch_ms
from core.types.json import JSONDict
from orchestrator.execution.internal_protocols import ActiveInferenceRegistryProtocol

__all__ = ("admit_inference_execution_budget",)

LOGGER_NAME = "SoAI.orchestrator.execution.execution_budget_admission"


async def admit_inference_execution_budget(
    *,
    task_registry: TaskRegistryProtocol,
    active_inferences: ActiveInferenceRegistryProtocol,
    task: Task,
    limit: ExecutionLimit,
    health_check_config: JSONDict | None,
    phase: ExecutionBudgetPhase = ExecutionBudgetPhase.INFERENCE,
) -> tuple[Task, ExecutionBudget | None]:
    current_task = await update_orchestration_context_from_current(
        task_registry,
        task.task_id,
        lambda context: (
            replace(
                context,
                execution_budget=_resolve_admitted_budget(
                    task, context, limit, health_check_config, phase
                ),
            )
            if is_current_routing_context(task.require_orchestration_context(), context)
            else context
        ),
    )
    if (
        current_task is None
        or current_task.status.is_terminal()
        or not is_current_routing_binding(task, current_task)
    ):
        return (current_task or task, None)
    context = current_task.orchestration_context
    if context is None or context.execution_budget is None:
        raise StateError("Inference execution budget was not established.")
    budget = context.execution_budget
    get_logger(LOGGER_NAME).debug(
        "Inference budget admitted. task_id=%s source=%s budget_seconds=%.3f deadline_monotonic=%.3f",
        task.task_id,
        budget.source.value,
        budget.budget_seconds,
        budget.deadline.deadline_monotonic,
    )
    if budget.phase == phase:
        await active_inferences.set_execution_limits(
            context.tracking_id,
            request_timeout=budget.budget_seconds,
            health_watchdog=limit.health_seconds,
            execution_budget=budget,
        )
    return (current_task, budget)


def _resolve_admitted_budget(
    task: Task,
    context: OrchestrationContext,
    limit: ExecutionLimit,
    health_check_config: JSONDict | None,
    phase: ExecutionBudgetPhase,
) -> ExecutionBudget:
    accepted = resolve_task_image_budget(
        task.with_orchestration_context(context, mark_updated=False),
        now_ms=epoch_ms(),
    )
    if accepted is not None:
        accepted = replace(accepted, generation=context.execution_generation)
        previous = (
            replace(context.execution_budget, generation=context.execution_generation)
            if context.execution_budget is not None
            else None
        )
        resolved = earliest_execution_budget(previous, accepted)
        if resolved is None:
            raise StateError("Accepted image execution requires a finite operation budget.")
        return resolved
    if resolve_task_image_execution(task) is not None:
        raise StateError("Image execution budget requires its committed execution start.")
    if (
        context.execution_budget is not None
        and context.execution_budget.generation == context.execution_generation
        and context.execution_budget.phase >= phase
    ):
        return context.execution_budget
    return ExecutionBudget.start(
        limit,
        health_check_config=health_check_config,
        generation=context.execution_generation,
        previous=context.execution_budget,
        phase=phase,
    )
