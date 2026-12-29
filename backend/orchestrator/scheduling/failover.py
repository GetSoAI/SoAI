"""SoAI - Failover-aware scheduler planning and model eligibility [backend/orchestrator/scheduling/failover.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from core.concurrency.lock_registry import (
    TTLAsyncLockRegistry,
    TTLAsyncLockRegistryDependencies,
)
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.exceptions import ConflictError, PayloadTooLargeError, StateError, ValidationError
from core.logging.trace import get_logger
from core.media.image_contracts import is_image_operation
from core.orchestrator.execution_plan import (
    EXECUTION_PLAN_FAILURE_INVALID_REQUEST,
    EXECUTION_PLAN_STATUS_AVAILABLE,
    EXECUTION_PLAN_STATUS_ON_COOLDOWN,
    EXECUTION_PLAN_STATUS_UNAVAILABLE,
    ExecutionPlan,
    set_execution_plan_validation_failure,
)
from core.orchestrator.routing_config import ConstituentModelConfig
from core.studio.execution_policy import resolve_task_image_assets, resolve_task_image_execution
from core.studio.execution_preparation import ImageCapturePreparation
from core.studio.image_execution import ImageExecutionPolicy
from core.studio.image_recipe import ImageRecipeRecord
from core.studio.image_tool_capability import StudioImageToolCapability
from core.studio.input_assets import ImageTaskAssets
from core.studio.resource_budget import ImageResourceBudget
from core.tasks.orchestration_context import OrchestrationContext
from orchestrator.image_request_resolution import resolve_candidate_image_request
from orchestrator.queueing.execution_reservations import (
    change_execution_reservation,
    reserve_execution_plan_primary,
)
from orchestrator.scheduling.dependencies import SchedulerPlanningDependencies
from orchestrator.scheduling.image_capture_preparation import resolve_image_capture_preparation
from orchestrator.scheduling.requirement_failure_reasons import (
    format_virtual_model_requirements_failure_reason,
    resolve_virtual_model_requirement_mismatch,
)
from orchestrator.scheduling.single_model_plan_resolution import (
    resolve_single_model_execution_plan,
)
from orchestrator.scheduling.studio_image_candidates import StudioImageCandidates
from orchestrator.scheduling.virtual_model_candidate_evaluation import (
    evaluate_virtual_model_candidates,
)
from orchestrator.scheduling.virtual_model_candidate_scoring import (
    apply_ordered_virtual_model_candidates,
    order_load_balanced_virtual_model_candidates,
)

if TYPE_CHECKING:
    from core.tasks.task import Task
    from core.types.json import JSONDict

__all__ = ("SchedulerPlanning",)

LOGGER_NAME = "SoAI.orchestrator.scheduling.failover"
OPERATION_RESOLVE_EXECUTION_PLAN = "orchestrator.scheduler.resolve_execution_plan"


class SchedulerPlanning:
    def __init__(self, deps: SchedulerPlanningDependencies) -> None:
        self._deps = deps
        self._eligibility = deps.eligibility
        self._studio_image_candidates = StudioImageCandidates(deps)
        self._virtual_model_selection_locks: TTLAsyncLockRegistry[str] = TTLAsyncLockRegistry(
            TTLAsyncLockRegistryDependencies(
                ttl_seconds=3600.0,
                max_size=2000,
                cleanup_interval_seconds=300.0,
            ),
        )

    async def resolve_execution_plan(
        self,
        task: Task,
        context: OrchestrationContext,
        excluded_universal_ids: set[str] | None = None,
    ) -> ExecutionPlan:
        try:
            task_context = task.orchestration_context
            if task_context is not None and task_context.tracking_id != context.tracking_id:
                raise StateError("Execution planning context does not match task tracking_id.")
            if task_context is None:
                task = task.with_orchestration_context(context)
            execution = resolve_task_image_execution(task)
            return await self._resolve_execution_plan(
                context,
                excluded_universal_ids,
                reservation_owner=task,
                image_policy=execution.policy if execution is not None else None,
                assets=resolve_task_image_assets(task),
                image_recipe=(
                    ImageRecipeRecord.from_dict(task.metadata["image_recipe"])
                    if execution
                    else None
                ),
                resources=None,
            )
        except asyncio.CancelledError:
            await change_execution_reservation(self._deps.queue, task, None)
            raise
        except Exception as exception:
            logger = get_logger(LOGGER_NAME)
            coerced = coerce_to_soai_error(
                exception,
                operation=OPERATION_RESOLVE_EXECUTION_PLAN,
            )
            log_exception(
                logger,
                coerced,
                message="Failed to resolve execution plan.",
                operation=OPERATION_RESOLVE_EXECUTION_PLAN,
                details={"tracking_id": context.tracking_id},
            )
            await change_execution_reservation(self._deps.queue, task, None)
            raise

    async def resolve_image_capture_preparation(
        self, task: Task, context: OrchestrationContext
    ) -> ImageCapturePreparation:
        if task.orchestration_context != context or context.image_execution is not None:
            raise StateError("Capture preparation requires its unaccepted request context.")
        return await resolve_image_capture_preparation(
            self._deps, context, self._virtual_model_selection_locks
        )

    async def project_studio_image_candidates(self) -> JSONDict:
        return await self._studio_image_candidates.project_studio_image_candidates()

    async def resolve_studio_image_tool_capabilities(
        self, *, upscale_model: str | None = None
    ) -> tuple[StudioImageToolCapability, ...]:
        return await self._studio_image_candidates.resolve_studio_image_tool_capabilities(
            upscale_model=upscale_model
        )

    async def resolve_image_submission_plan(
        self,
        task: Task,
        context: OrchestrationContext,
        assets: ImageTaskAssets,
        *,
        execution_policy: ImageExecutionPolicy,
        resources: ImageResourceBudget,
    ) -> ExecutionPlan:
        if task.orchestration_context != context or context.image_execution is not None:
            raise StateError("Submission planning requires its unaccepted request context.")
        if assets.released_originals or assets.released_execution_copies:
            raise StateError("Submission planning cannot use released input content.")
        return await self._resolve_execution_plan(
            context,
            None,
            reservation_owner=None,
            image_policy=execution_policy,
            assets=assets,
            image_recipe=None,
            resources=resources,
        )

    async def _resolve_execution_plan(
        self,
        context: OrchestrationContext,
        excluded_universal_ids: set[str] | None = None,
        *,
        reservation_owner: Task | None,
        image_policy: ImageExecutionPolicy | None,
        assets: ImageTaskAssets | None,
        image_recipe: ImageRecipeRecord | None,
        resources: ImageResourceBudget | None,
    ) -> ExecutionPlan:
        event = context.event
        if event is None:
            raise StateError("Execution planning requires an inference event.")
        model_name_value = event.payload.get("model", "")
        model_name = model_name_value if isinstance(model_name_value, str) else ""
        plan: ExecutionPlan = {
            "universal_ids_to_try": [],
            "parameter_overrides": {},
            "virtual_model_name": None,
            "deferral_key": None,
            "status": EXECUTION_PLAN_STATUS_UNAVAILABLE,
        }
        excluded = set(context.excluded_universal_ids) | (excluded_universal_ids or set())
        requirements = context.request_requirements
        established_pool_plan = context.has_established_pool_plan
        model_name = context.virtual_model_name or model_name
        virtual_model_map = await self._deps.lifecycle.startup.get_virtual_model_map()
        virtual_model_config = virtual_model_map.get(model_name)
        if context.virtual_model_name and (
            virtual_model_config is None or not virtual_model_config.is_enabled
        ):
            plan["virtual_model_name"] = context.virtual_model_name
            plan["parameter_overrides"] = context.parameter_overrides
            return plan
        if virtual_model_config is not None:
            await self._deps.virtual_model_health.prepare_pool_notifications()
            plan["virtual_model_name"] = model_name
            if image_policy is None and await self._deps.virtual_model_health.in_stale_cooldown(
                model_name
            ):
                plan["status"] = EXECUTION_PLAN_STATUS_ON_COOLDOWN
                plan["deferral_key"] = model_name
                await self._deps.queue.tracking.set_deferral_reason(
                    model_name,
                    f"Virtual model '{model_name}' is waiting to recover after repeated failures.",
                )
                await change_execution_reservation(self._deps.queue, reservation_owner, None)
                return plan
            candidates = virtual_model_config.models
            if established_pool_plan:
                current_members = {model.universal_id for model in candidates}
                candidates = [
                    ConstituentModelConfig(
                        universal_id, context.parameter_overrides.get(universal_id, {})
                    )
                    for universal_id in context.execution_universal_ids
                    if universal_id in current_members
                ]
                plan["parameter_overrides"] = context.parameter_overrides
            observation = (
                self._deps.virtual_model_health.capture_pool_routing_observation(model_name)
                if image_policy is None
                else None
            )
            evaluation = await evaluate_virtual_model_candidates(
                self._deps.queue,
                self._eligibility,
                context,
                candidates,
                excluded,
                image_policy=image_policy,
                assets=assets,
                image_recipe=image_recipe,
                resources=resources,
            )
            eligible_candidates = evaluation.eligible
            on_cooldown = evaluation.on_cooldown
            unsupported_evaluations = evaluation.unsupported
            image_failure = evaluation.image_failure
            image_snapshots = evaluation.image_snapshots
            if evaluation.operationally_exhausted and observation is not None:
                await self._deps.virtual_model_health.record_pool_routing_observation(observation)
            if image_snapshots:
                plan["image_parameter_snapshots"] = image_snapshots
            if not eligible_candidates:
                plan["status"] = (
                    EXECUTION_PLAN_STATUS_ON_COOLDOWN
                    if on_cooldown
                    else EXECUTION_PLAN_STATUS_UNAVAILABLE
                )
                if on_cooldown:
                    plan["deferral_key"] = model_name
                elif (
                    (requirements["capabilities"] or requirements["modalities"])
                    and unsupported_evaluations
                    and len(unsupported_evaluations) == len(candidates)
                ):
                    plan["failure_error_type"] = EXECUTION_PLAN_FAILURE_INVALID_REQUEST
                    plan["requirement_mismatch"] = resolve_virtual_model_requirement_mismatch(
                        required_capabilities=requirements["capabilities"],
                        required_modalities=requirements["modalities"],
                        evaluation_results=unsupported_evaluations,
                    )
                    plan["failure_reason"] = format_virtual_model_requirements_failure_reason(
                        virtual_model_name=model_name,
                        required_capabilities=requirements["capabilities"],
                        required_modalities=requirements["modalities"],
                        evaluation_results=unsupported_evaluations,
                    )
                if image_failure is not None and not on_cooldown:
                    set_execution_plan_validation_failure(plan, image_failure)
                await change_execution_reservation(self._deps.queue, reservation_owner, None)
                return plan
            if established_pool_plan:
                plan["universal_ids_to_try"] = [
                    candidate.model_config.universal_id for candidate in eligible_candidates
                ]
                plan["status"] = EXECUTION_PLAN_STATUS_AVAILABLE
            elif virtual_model_config.strategy == "load_balancing":
                async with self._virtual_model_selection_locks.lock(model_name):
                    all_models_ordered = await order_load_balanced_virtual_model_candidates(
                        self._deps,
                        model_name,
                        eligible_candidates,
                    )
                    apply_ordered_virtual_model_candidates(plan, all_models_ordered)
                    await reserve_execution_plan_primary(self._deps.queue, reservation_owner, plan)
            else:
                async with self._virtual_model_selection_locks.lock(model_name):
                    all_models_ordered = [
                        candidate.model_config for candidate in eligible_candidates
                    ]
                    apply_ordered_virtual_model_candidates(plan, all_models_ordered)
                    await reserve_execution_plan_primary(self._deps.queue, reservation_owner, plan)
        else:
            plan = await resolve_single_model_execution_plan(
                deps=self._deps,
                eligibility=self._eligibility,
                model_name=model_name,
                excluded=excluded,
                requirements=requirements,
            )
            if (
                is_image_operation(event.payload.get("_request_type"))
                and plan["status"] == EXECUTION_PLAN_STATUS_AVAILABLE
                and plan["universal_ids_to_try"]
            ):
                selected_id = plan["universal_ids_to_try"][0]
                info = await self._deps.model_information_service.model_get_info(selected_id)
                if info is not None:
                    try:
                        image_snapshot = await resolve_candidate_image_request(
                            self._deps.queue,
                            selected_id,
                            info,
                            context,
                            {},
                            captured_inputs=assets.inputs if assets is not None else None,
                            execution_policy=image_policy,
                            image_recipe=image_recipe,
                            resources=resources,
                        )
                    except ConflictError:
                        plan["status"] = EXECUTION_PLAN_STATUS_ON_COOLDOWN
                        plan["deferral_key"] = selected_id
                    except (ValidationError, PayloadTooLargeError) as exception:
                        set_execution_plan_validation_failure(plan, exception)
                    else:
                        if image_snapshot is not None:
                            plan["image_parameter_snapshots"] = {selected_id: image_snapshot}
            await change_execution_reservation(self._deps.queue, reservation_owner, None)
        return plan
