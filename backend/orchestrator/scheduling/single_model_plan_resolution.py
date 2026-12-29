"""SoAI - Single-model scheduler plan resolution [backend/orchestrator/scheduling/single_model_plan_resolution.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.errors.error_types import ErrorType
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exceptions import SoAIError
from core.errors.public_projection import project_specific_public_error
from core.errors.status_mapping import error_type_to_status_code
from core.models.model_info_fields import coerce_plugin_name
from core.openai.request_requirement_failures import OpenAIRequestRequirementMismatch
from core.orchestrator.execution_plan import (
    EXECUTION_PLAN_FAILURE_INVALID_REQUEST,
    EXECUTION_PLAN_STATUS_AVAILABLE,
    EXECUTION_PLAN_STATUS_ON_COOLDOWN,
    EXECUTION_PLAN_STATUS_UNAVAILABLE,
    ExecutionPlan,
    set_execution_plan_validation_failure,
)
from orchestrator.scheduling.requirement_failure_reasons import (
    format_requirements_failure_reason,
)

if TYPE_CHECKING:
    from core.errors.exceptions import ValidationError
    from core.orchestrator.execution_plan import ExecutionRequirements
    from core.types.json import JSONValue
    from orchestrator.scheduling.dependencies import SchedulerPlanningDependencies
    from orchestrator.scheduling.model_eligibility import ModelEligibilityEvaluator
    from orchestrator.scheduling.plugin_action_failure import PluginActionFailure
    from orchestrator.scheduling.plugin_requirements import RequirementEvaluation

__all__ = ("resolve_single_model_execution_plan",)

MODEL_NO_LONGER_EXISTS_REASON = "The requested model no longer exists."


async def resolve_single_model_execution_plan(
    *,
    deps: SchedulerPlanningDependencies,
    eligibility: ModelEligibilityEvaluator,
    model_name: str,
    excluded: set[str],
    requirements: ExecutionRequirements,
) -> ExecutionPlan:
    decision = await eligibility.evaluate(
        model_name,
        excluded,
        requirements,
    )
    status, model_info, evaluation = decision.status, decision.model_info, decision.requirements
    if status == "eligible" and model_info:
        universal_id_value = model_info.get("universal_id")
        universal_id = (
            universal_id_value
            if isinstance(universal_id_value, str) and universal_id_value
            else model_name
        )
        return _build_available_plan(universal_id)
    if status == "on_cooldown":
        resolved_universal_id = await deps.model_resolution_service.model_resolve_to_universal_id(
            model_name,
        )
        return _build_cooldown_plan(resolved_universal_id or model_name)
    if status == "unsupported":
        return _build_unsupported_plan(
            model_label=model_name,
            model_info=model_info,
            evaluation=evaluation,
            request_error=decision.request_error,
            requirements=requirements,
        )
    resolved_universal_id = await deps.model_resolution_service.model_resolve_to_universal_id(
        model_name,
    )
    if resolved_universal_id:
        return await _resolve_universal_id_plan(
            eligibility=eligibility,
            resolved_universal_id=resolved_universal_id,
            excluded=excluded,
            requirements=requirements,
        )
    if decision.missing_from_catalog:
        return _build_deleted_model_plan()
    return _build_unavailable_plan(decision.failure)


async def _resolve_universal_id_plan(
    *,
    eligibility: ModelEligibilityEvaluator,
    resolved_universal_id: str,
    excluded: set[str],
    requirements: ExecutionRequirements,
) -> ExecutionPlan:
    decision = await eligibility.evaluate(
        resolved_universal_id,
        excluded,
        requirements,
    )
    status, model_info, evaluation = decision.status, decision.model_info, decision.requirements
    if status == "eligible" and model_info:
        return _build_available_plan(resolved_universal_id)
    if status == "on_cooldown":
        return _build_cooldown_plan(resolved_universal_id)
    if status == "unsupported":
        return _build_unsupported_plan(
            model_label=resolved_universal_id,
            model_info=model_info,
            evaluation=evaluation,
            request_error=decision.request_error,
            requirements=requirements,
        )
    return _build_unavailable_plan(decision.failure)


def _build_unavailable_plan(failure: PluginActionFailure | None = None) -> ExecutionPlan:
    plan: ExecutionPlan = {
        "universal_ids_to_try": [],
        "parameter_overrides": {},
        "virtual_model_name": None,
        "deferral_key": None,
        "status": EXECUTION_PLAN_STATUS_UNAVAILABLE,
    }
    if failure is not None and failure.public_error is not None:
        plan["failure_reason"] = failure.public_error.message
        plan["failure_public_error"] = failure.public_error
    return plan


def _build_deleted_model_plan() -> ExecutionPlan:
    plan = _build_unavailable_plan()
    public_error = project_specific_public_error(
        coerce_to_soai_error(
            SoAIError(MODEL_NO_LONGER_EXISTS_REASON),
            code=ErrorType.MODEL_DELETED.value,
            http_status=error_type_to_status_code(ErrorType.MODEL_DELETED),
        ),
        trace_id=None,
    )
    if public_error is not None:
        plan["failure_reason"] = public_error.message
        plan["failure_public_error"] = public_error
    return plan


def _build_available_plan(universal_id: str) -> ExecutionPlan:
    plan = _build_unavailable_plan()
    plan["universal_ids_to_try"] = [universal_id]
    plan["status"] = EXECUTION_PLAN_STATUS_AVAILABLE
    return plan


def _build_cooldown_plan(deferral_key: str) -> ExecutionPlan:
    plan = _build_unavailable_plan()
    plan["deferral_key"] = deferral_key
    plan["status"] = EXECUTION_PLAN_STATUS_ON_COOLDOWN
    return plan


def _build_unsupported_plan(
    *,
    model_label: str,
    model_info: dict[str, JSONValue] | None,
    evaluation: RequirementEvaluation | None,
    request_error: ValidationError | None,
    requirements: ExecutionRequirements,
) -> ExecutionPlan:
    plugin_name = coerce_plugin_name(model_info if isinstance(model_info, dict) else None)
    plan = _build_unavailable_plan()
    if request_error is not None:
        set_execution_plan_validation_failure(plan, request_error)
        return plan
    plan["failure_error_type"] = EXECUTION_PLAN_FAILURE_INVALID_REQUEST
    plan["requirement_mismatch"] = OpenAIRequestRequirementMismatch(
        missing_capabilities=evaluation.missing_capabilities if evaluation else (),
        missing_modalities=evaluation.missing_modalities if evaluation else (),
    )
    plan["failure_reason"] = format_requirements_failure_reason(
        model_label=model_label,
        plugin_name=plugin_name,
        missing_capabilities=evaluation.missing_capabilities if evaluation else (),
        missing_modalities=evaluation.missing_modalities if evaluation else (),
        required_capabilities=requirements["capabilities"],
        required_modalities=requirements["modalities"],
    )
    return plan
