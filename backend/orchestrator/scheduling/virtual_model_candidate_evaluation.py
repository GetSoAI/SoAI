"""SoAI - Typed virtual model candidate qualification [backend/orchestrator/scheduling/virtual_model_candidate_evaluation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.errors.exceptions import ConflictError, PayloadTooLargeError, ValidationError
from core.media.image_request_errors import select_image_candidate_failure
from orchestrator.image_request_resolution import resolve_candidate_image_request
from orchestrator.scheduling.virtual_model_candidate_scoring import EligibleVirtualModelCandidate

if TYPE_CHECKING:
    from core.errors.exceptions import SoAIError
    from core.media.image_execution_binding import ImageRequestParameterSnapshot
    from core.orchestrator.protocols_queue import OrchestratorQueueProtocol
    from core.orchestrator.routing_config import ConstituentModelConfig
    from core.studio.image_execution import ImageExecutionPolicy
    from core.studio.image_recipe import ImageRecipeRecord
    from core.studio.input_assets import ImageTaskAssets
    from core.studio.resource_budget import ImageResourceBudget
    from core.tasks.orchestration_context import OrchestrationContext
    from orchestrator.scheduling.model_eligibility import ModelEligibilityEvaluator
    from orchestrator.scheduling.plugin_requirements import RequirementEvaluation

__all__ = ("VirtualModelCandidateEvaluation", "evaluate_virtual_model_candidates")


@dataclass(frozen=True, slots=True)
class VirtualModelCandidateEvaluation:
    eligible: list[EligibleVirtualModelCandidate]
    on_cooldown: bool
    unsupported: list[RequirementEvaluation]
    image_failure: SoAIError | None
    image_snapshots: dict[str, ImageRequestParameterSnapshot]
    operationally_exhausted: bool


async def evaluate_virtual_model_candidates(
    queue: OrchestratorQueueProtocol,
    eligibility: ModelEligibilityEvaluator,
    context: OrchestrationContext,
    candidates: list[ConstituentModelConfig],
    excluded: set[str],
    *,
    image_policy: ImageExecutionPolicy | None,
    assets: ImageTaskAssets | None,
    image_recipe: ImageRecipeRecord | None,
    resources: ImageResourceBudget | None,
) -> VirtualModelCandidateEvaluation:
    decisions = await eligibility.evaluate_batch(
        [member.universal_id for member in candidates], excluded, context.request_requirements
    )
    eligible: list[EligibleVirtualModelCandidate] = []
    unsupported: list[RequirementEvaluation] = []
    image_snapshots: dict[str, ImageRequestParameterSnapshot] = {}
    image_failure: SoAIError | None = None
    on_cooldown = False
    capacity_waiting = False
    for index, (candidate, decision) in enumerate(zip(candidates, decisions, strict=True)):
        if decision.status == "on_cooldown":
            on_cooldown = True
        if decision.request_error is not None:
            image_failure = select_image_candidate_failure(image_failure, decision.request_error)
        if decision.status == "unsupported" and decision.requirements is not None:
            unsupported.append(decision.requirements)
        if decision.status != "eligible" or not decision.model_info:
            continue
        try:
            image_snapshot = await resolve_candidate_image_request(
                queue,
                candidate.universal_id,
                decision.model_info,
                context,
                candidate.parameters,
                captured_inputs=assets.inputs if assets is not None else None,
                execution_policy=image_policy,
                image_recipe=image_recipe,
                resources=resources,
            )
        except ConflictError:
            on_cooldown = True
            capacity_waiting = True
            continue
        except (ValidationError, PayloadTooLargeError) as exception:
            image_failure = select_image_candidate_failure(image_failure, exception)
            continue
        if image_snapshot is not None:
            image_snapshots[candidate.universal_id] = image_snapshot
        eligible.append(EligibleVirtualModelCandidate(candidate, decision.model_info, index))
    ordinary_waiting = capacity_waiting or any(
        decision.status == "on_cooldown" and not decision.unavailable_due_to_failure
        for decision in decisions
    )
    operationally_exhausted = (
        not eligible
        and not ordinary_waiting
        and image_failure is None
        and any(decision.unavailable_due_to_failure for decision in decisions)
    )
    return VirtualModelCandidateEvaluation(
        eligible, on_cooldown, unsupported, image_failure, image_snapshots, operationally_exhausted
    )
