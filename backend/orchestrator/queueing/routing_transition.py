"""SoAI - Conditional task routing transitions [backend/orchestrator/queueing/routing_transition.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.orchestrator.protocols_queue import OrchestratorQueueProtocol
from core.runtime.soai_identifiers import create_prefixed_hex_id
from core.studio.image_recipe import ImageRecipeRecord
from core.studio.routing_transition import prepare_image_routing_context
from core.tasks.enums import TaskStatus
from core.tasks.orchestration_authority import (
    is_current_routing_binding,
    is_current_routing_context,
)
from core.tasks.orchestration_context import OrchestrationContext
from core.tasks.orchestration_persistence import persist_orchestration_snapshot_under_lock
from core.tasks.task import Task
from core.tasks.task_lock_control import load_task_with_drop_control, task_lock_control
from core.tasks.translation_orchestration import select_translation_orchestration_context
from orchestrator.requeue_preparation import is_requeue_blocked_by_delivery
from orchestrator.scheduling.model_eligibility_result import ModelEligibilityResult

__all__ = ("CandidateRevalidationDecision", "RoutingTransitionResult", "commit_routing_transition")


@dataclass(frozen=True, slots=True)
class CandidateRevalidationDecision:
    expected_task: Task
    prepared_context: OrchestrationContext
    eligibility: ModelEligibilityResult
    pending_from_key: str | None = None

    def preserves_pending_plan(self, context: OrchestrationContext) -> bool:
        if (
            self.eligibility.status != "eligible"
            or context.virtual_model_name is None
            or context.parameter_snapshot is None
            or not context.execution_universal_ids
        ):
            return False
        prepared = self.prepared_context
        return (
            self.pending_from_key == context.routing_key == context.execution_universal_ids[0]
            and context.is_requeued == prepared.is_requeued
            and context.dedup_hash == prepared.dedup_hash
            and is_current_routing_context(context, prepared)
        )


@dataclass(frozen=True, slots=True)
class RoutingTransitionResult:
    task: Task
    status: Literal["applied", "stale", "persistence_failed"]
    moved: bool = False
    superseded_dedup_hash: str | None = None


async def commit_routing_transition(
    queue: OrchestratorQueueProtocol, decision: CandidateRevalidationDecision
) -> RoutingTransitionResult:
    expected = decision.expected_task
    registry = queue.task_registry
    async with task_lock_control(registry, expected.task_id) as lock_control:
        current = await load_task_with_drop_control(registry, lock_control, expected.task_id)
        if (
            current is None
            or current.status.is_terminal()
            or current.status != expected.status
            or current.cancellation_requested_at_ms is not None
            or not is_current_routing_binding(expected, current)
        ):
            return RoutingTransitionResult(current or expected, "stale")
        prepared = decision.prepared_context
        context = current.orchestration_context or OrchestrationContext(
            tracking_id=prepared.tracking_id
        )
        if (
            context.execution_timeout_claim is not None
            or is_requeue_blocked_by_delivery(context)
            or await queue.is_task_cancelled(current)
        ):
            return RoutingTransitionResult(current, "stale")
        if context.image_execution is not None and not context.image_execution.can_replay:
            return RoutingTransitionResult(current, "stale")
        checkpoint = context.translation_checkpoint
        if checkpoint is not None and not checkpoint.can_replay:
            return RoutingTransitionResult(current, "stale")
        pending_key = decision.pending_from_key
        if (
            current.status is TaskStatus.AWAITING_SCHEDULER
            and pending_key is not None
            and decision.preserves_pending_plan(context)
        ):
            head, _, status = await queue.tracking.peek_pending_task(pending_key)
            if (
                head is None
                or status is not TaskStatus.AWAITING_SCHEDULER
                or head.cancellation_requested_at_ms is not None
                or not is_current_routing_binding(current, head)
            ):
                return RoutingTransitionResult(current, "stale")
            await queue.execution_reservations.reserve(context.tracking_id, pending_key)
            return RoutingTransitionResult(current, "applied")
        generation = (
            checkpoint.generation if checkpoint is not None else context.execution_generation + 1
        )
        request_context = (
            prepared if context.event is None and prepared.event is not None else context
        )
        selected_changed = (
            context.execution_universal_ids[:1] != prepared.execution_universal_ids[:1]
        )
        initialize_parameter_snapshot = selected_changed or context.parameter_snapshot is None
        updated_context = replace(
            context,
            event=request_context.event,
            priority_assignment=request_context.priority_assignment,
            request_payload=request_context.request_payload,
            request_event_type=request_context.request_event_type,
            request_context_data=request_context.request_context_data,
            required_capabilities=request_context.required_capabilities,
            required_modalities=request_context.required_modalities,
            request_source=request_context.request_source,
            delivery_mode=request_context.delivery_mode,
            virtual_model_name=prepared.virtual_model_name,
            execution_universal_ids=prepared.execution_universal_ids,
            excluded_universal_ids=prepared.excluded_universal_ids,
            parameter_overrides=prepared.parameter_overrides,
            routing_key=prepared.routing_key,
            plugin_name=prepared.plugin_name,
            image_binding=(
                prepared.image_binding if initialize_parameter_snapshot else context.image_binding
            ),
            parameter_snapshot=(
                prepared.parameter_snapshot
                if initialize_parameter_snapshot
                else context.parameter_snapshot
            ),
            startup_params=(
                prepared.startup_params if initialize_parameter_snapshot else context.startup_params
            ),
            inference_params=(
                prepared.inference_params
                if initialize_parameter_snapshot
                else context.inference_params
            ),
            parameter_version=(
                prepared.parameter_version
                if initialize_parameter_snapshot
                else context.parameter_version
            ),
            startup_param_fingerprint=(
                prepared.startup_param_fingerprint
                if initialize_parameter_snapshot
                else context.startup_param_fingerprint
            ),
            execution_generation=generation,
            execution_budget=(
                replace(context.execution_budget, generation=generation)
                if context.execution_budget is not None and not selected_changed
                else context.execution_budget
            ),
            is_requeued=prepared.is_requeued,
            dedup_hash=(
                prepared.dedup_hash
                if expected.orchestration_context is None
                or context.dedup_hash == expected.orchestration_context.dedup_hash
                else context.dedup_hash
            ),
        )
        if not updated_context.execution_universal_ids:
            updated_context = replace(
                updated_context,
                parameter_snapshot=None,
                image_binding=None,
                startup_params={},
                inference_params={},
                parameter_version=None,
                startup_param_fingerprint=None,
                plugin_name=None,
                routing_key=(
                    updated_context.virtual_model_name
                    if updated_context.virtual_model_name is not None
                    else updated_context.routing_key
                ),
            )
        if context.image_execution is not None:
            updated_context = replace(
                updated_context, tracking_id=create_prefixed_hex_id("image-owner")
            )
            updated_context = prepare_image_routing_context(
                context,
                updated_context,
                ImageRecipeRecord.from_dict(current.metadata["image_recipe"]),
            )
        if checkpoint is not None:
            updated_context = select_translation_orchestration_context(context, updated_context)
        updated = current.with_orchestration_context(updated_context)
        return await uncancel_then_cleanup(
            _persist_routing_transition(queue, current, updated, decision),
            retain_resources_until_complete=True,
            propagate_cancellation=True,
        )


async def _persist_routing_transition(
    queue: OrchestratorQueueProtocol,
    previous: Task,
    updated: Task,
    decision: CandidateRevalidationDecision,
) -> RoutingTransitionResult:
    previous_context = previous.orchestration_context
    persisted = await persist_orchestration_snapshot_under_lock(
        queue.task_registry,
        updated,
        reject_cancelled=True,
        expected_image_state=(
            previous_context.to_persistable_dict()
            if previous_context is not None and previous_context.image_execution is not None
            else None
        ),
    )
    if not persisted:
        current = await queue.task_registry.get(previous.task_id, force_refresh=True)
        if current is None or current.status.is_terminal():
            return RoutingTransitionResult(current or previous, "stale")
        if not is_current_routing_binding(previous, current) or await queue.is_task_cancelled(
            current
        ):
            return RoutingTransitionResult(current, "stale")
        return RoutingTransitionResult(previous, "persistence_failed")
    image_handoff = previous_context is not None and previous_context.image_execution is not None
    if image_handoff:
        updated = queue.priority.transfer_prompt_slot(previous, updated)
        await queue.tracking.transfer_routing_owner(previous, updated)
        await queue.execution_reservations.release(
            previous.require_orchestration_context().tracking_id
        )
    await queue.task_registry.update_task_cache(updated)
    context = updated.require_orchestration_context()
    if context.execution_universal_ids and decision.eligibility.status == "eligible":
        await queue.execution_reservations.reserve(
            context.tracking_id, context.execution_universal_ids[0]
        )
    else:
        await queue.execution_reservations.release(context.tracking_id)
    moved = False
    if decision.pending_from_key is not None and context.execution_universal_ids:
        selected = context.execution_universal_ids[0]
        moved = not image_handoff and await queue.tracking.move_pending_task(
            updated, decision.pending_from_key, selected, insert_left=True
        )
        if not moved:
            await queue.tracking.register_pending_task(
                updated, selected, plugin_name=context.plugin_name, insert_left=True
            )
            moved = True
    previous_hash = previous_context.dedup_hash if previous_context is not None else None
    return RoutingTransitionResult(
        updated,
        "applied",
        moved=moved,
        superseded_dedup_hash=previous_hash if previous_hash != context.dedup_hash else None,
    )
