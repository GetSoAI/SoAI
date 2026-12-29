"""SoAI - Deferred task orchestration context repair [backend/orchestrator/queueing/deferred_task_context_repair.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, replace

from core.logging.protocols import TraceLogger
from core.orchestrator.protocols_queue import OrchestratorQueueProtocol
from core.tasks.orchestration_context import (
    OrchestrationContext,
)
from core.tasks.task import Task
from orchestrator.model_info_resolution import resolve_orchestrator_model
from orchestrator.queueing.execution_plan_context import (
    apply_primary_model_context,
)
from orchestrator.queueing.routing_transition import (
    CandidateRevalidationDecision,
    commit_routing_transition,
)
from orchestrator.scheduling.model_eligibility_result import ModelEligibilityResult

__all__ = (
    "DeferredTaskContextRepairResult",
    "try_repair_deferred_task_context",
)


@dataclass(frozen=True, slots=True)
class DeferredTaskContextRepairResult:
    task: Task
    context: OrchestrationContext
    persisted: bool
    plugin_matches: bool


async def try_repair_deferred_task_context(
    queue: OrchestratorQueueProtocol,
    task: Task,
    context: OrchestrationContext,
    *,
    deferral_key: str,
    logger: TraceLogger,
    operation: str,
    expected_plugin_name: str | None = None,
) -> DeferredTaskContextRepairResult:
    if context.virtual_model_name is not None:
        return DeferredTaskContextRepairResult(
            task=task, context=context, persisted=False, plugin_matches=False
        )
    resolved_model, _ = await resolve_orchestrator_model(
        queue.orchestrator_deps.model_information_service,
        deferral_key,
        require_canonical_universal_id=False,
    )
    if resolved_model is None:
        return DeferredTaskContextRepairResult(
            task=task,
            context=context,
            persisted=False,
            plugin_matches=False,
        )
    if expected_plugin_name is not None and resolved_model.plugin_name != expected_plugin_name:
        return DeferredTaskContextRepairResult(
            task=task,
            context=context,
            persisted=False,
            plugin_matches=False,
        )
    updated_context = replace(
        context,
        execution_universal_ids=(resolved_model.universal_id,),
    )
    updated_task = task.with_orchestration_context(updated_context)
    updated_task, updated_context = await apply_primary_model_context(
        queue,
        updated_task,
        updated_context,
        resolved_model,
    )
    transition = await commit_routing_transition(
        queue,
        CandidateRevalidationDecision(
            task, updated_context, ModelEligibilityResult("unavailable", resolved_model.model_info)
        ),
    )
    if transition.status == "stale":
        return DeferredTaskContextRepairResult(transition.task, context, False, False)
    updated_task = transition.task
    updated_context = updated_task.require_orchestration_context()
    persisted = transition.status == "applied"
    if not persisted:
        logger.warning("Failed to persist repaired orchestration context: %s", operation)
        await queue.tracking.set_deferral_reason(
            deferral_key,
            "Could not persist repaired orchestration context while deferring task.",
        )
    return DeferredTaskContextRepairResult(
        task=updated_task,
        context=updated_context,
        persisted=bool(persisted),
        plugin_matches=True,
    )
