"""SoAI - Accepted image routing authority transfer [backend/core/studio/routing_transition.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace

from core.errors.exceptions import StateError
from core.studio.accepted_parameters import require_accepted_image_parameters
from core.studio.image_execution import ImageExecutionSafety
from core.studio.image_recipe import ImageRecipeRecord
from core.tasks.orchestration_context import OrchestrationContext

__all__ = ("prepare_image_routing_context",)


def prepare_image_routing_context(
    current: OrchestrationContext,
    proposed: OrchestrationContext,
    recipe: ImageRecipeRecord,
) -> OrchestrationContext:
    execution = current.image_execution
    if execution is None or not execution.can_replay:
        raise StateError("Image routing requires an owner without an ambiguous execution.")
    if proposed.priority_assignment != current.priority_assignment:
        raise StateError("Image routing cannot refresh its original queue priority.")
    if (
        proposed.execution_generation != current.execution_generation + 1
        or proposed.tracking_id == current.tracking_id
    ):
        raise StateError("Image routing differs from its current owner generation.")
    if (
        proposed.virtual_model_name != current.virtual_model_name
        or proposed.parameter_overrides != current.parameter_overrides
    ):
        raise StateError("Image routing cannot replace its accepted pool parameters.")
    if proposed.request_payload != current.request_payload or proposed.request_payload != dict(
        recipe.effective_request
    ):
        raise StateError("Image routing cannot replace its immutable accepted request.")
    if (
        proposed.request_event_type != current.request_event_type
        or proposed.request_context_data != current.request_context_data
        or proposed.required_capabilities != current.required_capabilities
        or proposed.required_modalities != current.required_modalities
    ):
        raise StateError("Image routing cannot replace its accepted request identity.")
    if (
        proposed.request_source != current.request_source
        or proposed.delivery_mode != current.delivery_mode
    ):
        raise StateError("Image routing cannot replace its accepted delivery policy.")
    selected = proposed
    if not selected.execution_universal_ids:
        selected = replace(
            proposed,
            execution_universal_ids=current.execution_universal_ids,
            routing_key=current.routing_key,
            plugin_name=current.plugin_name,
            image_binding=current.image_binding,
            parameter_snapshot=current.parameter_snapshot,
            startup_params=current.startup_params,
            inference_params=current.inference_params,
            parameter_version=current.parameter_version,
            startup_param_fingerprint=current.startup_param_fingerprint,
        )
    accepted_ids = {candidate.snapshot.universal_id for candidate in recipe.accepted_candidates}
    if any(identity not in accepted_ids for identity in selected.execution_universal_ids):
        raise StateError("Image routing cannot select a member outside its accepted recipe.")
    candidate = next(
        candidate
        for candidate in recipe.accepted_candidates
        if candidate.snapshot.universal_id == selected.execution_universal_ids[0]
    )
    if (
        selected.plugin_name != candidate.plugin_name
        or selected.routing_key != candidate.snapshot.universal_id
    ):
        raise StateError("Image routing differs from its accepted plugin and model.")
    if execution.safety is ImageExecutionSafety.OUTPUTS_STAGED:
        if not candidate.snapshot.matches_artifact_binding(execution.snapshot):
            raise StateError("Staged image outputs cannot move to another inference binding.")
        checkpoint = replace(execution, update_sequence=execution.update_sequence + 1)
    else:
        checkpoint = replace(
            execution,
            snapshot=candidate.snapshot,
            safety=ImageExecutionSafety.UNATTEMPTED,
            attempt_token=None,
            update_sequence=execution.update_sequence + 1,
        )
    updated = replace(
        selected,
        image_execution=checkpoint,
        dedup_hash=None,
        dedup_lead_task_id=None,
        execution_budget=(
            replace(current.execution_budget, generation=selected.execution_generation)
            if current.execution_budget is not None
            else None
        ),
    )
    require_accepted_image_parameters(updated, accepted=candidate)
    return updated
