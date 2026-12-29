"""SoAI - Failover handling for task outcomes [backend/orchestrator/execution/outcome_failover.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace

from core.errors.exceptions import ConflictError, ValidationError
from core.logging.trace import get_logger
from core.models.provider_backing import get_model_provider_id
from core.studio.execution_policy import resolve_task_image_execution
from core.tasks.orchestration_context import OrchestrationContext
from core.tasks.protocols import TaskRegistryProtocol
from core.tasks.task import Task
from core.tasks.type_catalog import TASK_TYPE_TEXT_TRANSLATION
from orchestrator.internal_protocols import TransientFailureCooldownsProtocol
from orchestrator.lifecycle.service_interfaces.internal_protocols import (
    OrchestratorLifecycleCoordinatorProtocol,
)
from orchestrator.model_info_resolution import resolve_orchestrator_model
from orchestrator.queueing.execution_plan_context import apply_primary_model_context
from orchestrator.queueing.execution_reservations import change_execution_reservation
from orchestrator.queueing.internal_protocols import QueueServiceView
from orchestrator.queueing.routing_transition import (
    CandidateRevalidationDecision,
    commit_routing_transition,
)
from orchestrator.requeue_attempts import RequeueAttemptSpec, execute_requeue_attempt
from orchestrator.requeue_ownership import release_task_execution_ownership
from orchestrator.requeue_preparation import (
    RequeueAttemptResult,
    is_requeue_blocked_by_delivery,
    prepare_task_for_requeue,
    resolve_current_requeue_task,
)
from orchestrator.scheduling.model_eligibility import ModelEligibilityEvaluator
from orchestrator.scheduling.model_eligibility_result import ModelEligibilityResult

__all__ = (
    "requeue_failover_task",
    "try_failover_task",
)

LOGGER_NAME = "SoAI.orchestrator.execution.outcome_failover"


async def try_failover_task(
    queue: QueueServiceView,
    lifecycle: OrchestratorLifecycleCoordinatorProtocol,
    transient_failures: TransientFailureCooldownsProtocol,
    task: Task,
    *,
    eligibility: ModelEligibilityEvaluator,
    billing_failure: bool = False,
) -> tuple[Task, bool]:
    logger = get_logger(LOGGER_NAME)
    if task.task_type == TASK_TYPE_TEXT_TRANSLATION:
        return task, False
    image_execution = resolve_task_image_execution(task)
    if image_execution is not None and not image_execution.can_authorize_attempt:
        return (task, False)
    context = queue.require_orchestration_context(task)
    if is_requeue_blocked_by_delivery(context):
        return (task, False)
    virtual_model_name = context.virtual_model_name
    if not virtual_model_name:
        return (task, False)
    if not context.execution_universal_ids:
        await change_execution_reservation(queue, task, None)
        return (task, False)
    virtual_model_map = await lifecycle.startup.get_virtual_model_map()
    virtual_model_config = virtual_model_map.get(virtual_model_name)
    if not (
        virtual_model_config
        and virtual_model_config.strategy in {"failover", "load_balancing"}
        and virtual_model_config.is_enabled
    ):
        return (task, False)
    expected_task = task
    current_members = {member.universal_id for member in virtual_model_config.models}
    failed_universal_id: str | None = None
    if context.execution_universal_ids:
        failed_universal_id = context.execution_universal_ids[0]
        remaining_universal_ids = tuple(
            universal_id
            for universal_id in context.execution_universal_ids[1:]
            if universal_id in current_members
        )
        excluded_universal_ids = set(context.excluded_universal_ids) | {failed_universal_id}
        excluded_universal_ids.update(set(context.execution_universal_ids) - current_members)
        if billing_failure:
            failed_model, _ = await resolve_orchestrator_model(
                queue.orchestrator_deps.model_information_service,
                failed_universal_id,
                require_canonical_universal_id=False,
            )
            provider_id = (
                get_model_provider_id(failed_model.model_info) if failed_model is not None else None
            )
            if provider_id is None:
                return (task, False)
            independent_universal_ids: list[str] = []
            for universal_id in remaining_universal_ids:
                candidate, _ = await resolve_orchestrator_model(
                    queue.orchestrator_deps.model_information_service,
                    universal_id,
                    require_canonical_universal_id=False,
                )
                if candidate is None or get_model_provider_id(candidate.model_info) == provider_id:
                    excluded_universal_ids.add(universal_id)
                else:
                    independent_universal_ids.append(universal_id)
            remaining_universal_ids = tuple(independent_universal_ids)
        context = replace(
            context,
            execution_universal_ids=remaining_universal_ids,
            excluded_universal_ids=frozenset(excluded_universal_ids),
        )
    task = await _prepare_next_failover_task(queue, eligibility, task, context)
    prepared_context = task.require_orchestration_context()
    transition = await commit_routing_transition(
        queue,
        CandidateRevalidationDecision(
            expected_task=expected_task,
            prepared_context=prepared_context,
            eligibility=ModelEligibilityResult(
                "eligible" if prepared_context.execution_universal_ids else "unavailable"
            ),
        ),
    )
    if transition.status == "stale":
        return (transition.task if transition.task.status.is_terminal() else expected_task, False)
    if transition.status == "persistence_failed":
        return (expected_task, False)
    task = transition.task
    if failed_universal_id is not None and not billing_failure:
        transient_failures.record(failed_universal_id)
        logger.warning(
            "Task [%s] failed on model [%s], marking transient failure.",
            task.task_id,
            failed_universal_id,
        )
    if task.status.is_terminal():
        return (task, False)
    context = queue.require_orchestration_context(task)
    if prepared_context.execution_universal_ids and context.execution_universal_ids:
        logger.warning(
            "Task [%s] failed, attempting immediate failover. New plan: %s",
            task.task_id,
            list(context.execution_universal_ids),
        )
        return (task, True)
    return (task, False)


async def _prepare_next_failover_task(
    queue: QueueServiceView,
    eligibility: ModelEligibilityEvaluator,
    task: Task,
    context: OrchestrationContext,
) -> Task:
    while True:
        if task.status.is_terminal():
            return task
        if not context.execution_universal_ids:
            return task.with_orchestration_context(context)
        next_universal_id = context.execution_universal_ids[0]
        requirements = context.request_requirements
        decision = await eligibility.evaluate(
            next_universal_id, set(context.excluded_universal_ids), requirements
        )
        if decision.status != "eligible":
            context = replace(
                context,
                execution_universal_ids=context.execution_universal_ids[1:],
                excluded_universal_ids=context.excluded_universal_ids
                | frozenset({next_universal_id}),
            )
            continue
        resolved_model, _ = await resolve_orchestrator_model(
            queue.orchestrator_deps.model_information_service,
            next_universal_id,
            require_canonical_universal_id=False,
        )
        if resolved_model is not None:
            prepared_task = prepare_task_for_requeue(
                task.with_orchestration_context(context), clear_parameter_snapshot=True
            )
            prepared_context = queue.require_orchestration_context(prepared_task)
            try:
                prepared_task, _ = await apply_primary_model_context(
                    queue, task, prepared_context, resolved_model
                )
            except (ConflictError, ValidationError):
                payload = context.event.payload if context.event else context.request_payload
                if payload.get("_request_type") not in (
                    "image_generation",
                    "image_edit",
                    "image_upscale",
                ):
                    raise
            else:
                return prepared_task
        context = replace(
            context,
            execution_universal_ids=context.execution_universal_ids[1:],
            excluded_universal_ids=context.excluded_universal_ids | frozenset({next_universal_id}),
        )


async def requeue_failover_task(
    queue: QueueServiceView,
    task_registry: TaskRegistryProtocol,
    task: Task,
) -> RequeueAttemptResult:
    logger = get_logger(LOGGER_NAME)
    resolution = await resolve_current_requeue_task(task_registry, task)
    if resolution.rejection is not None:
        return resolution.rejection
    task = resolution.task
    context = task.orchestration_context
    if context is not None and is_requeue_blocked_by_delivery(context):
        task = await release_task_execution_ownership(
            queue,
            task_registry,
            task,
            close_priority_cycle=True,
            close_plugin_cycle=True,
        )
        return RequeueAttemptResult(task=task, requeued=False, blocked_by_delivery=True)
    requeue_result = await execute_requeue_attempt(
        queue,
        task_registry,
        task,
        spec=RequeueAttemptSpec(
            logger=logger,
            operation="orchestrator.failover_requeue",
            close_priority_cycle=True,
            close_plugin_cycle=True,
        ),
    )
    return requeue_result
