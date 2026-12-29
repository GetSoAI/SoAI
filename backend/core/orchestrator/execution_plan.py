"""SoAI - Execution plan payload types for orchestrator scheduling [backend/core/orchestrator/execution_plan.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Final, Literal, NotRequired, TypedDict

from core.errors.error_types import ErrorType
from core.errors.exceptions import ServiceUnavailableError, SoAIError, ValidationError
from core.errors.model_reference_error import ModelReferenceNotFoundError
from core.errors.public_projection import apply_public_error_payload, project_public_error
from core.openai.request_requirement_failures import (
    OpenAIRequestRequirementMismatch,
    build_openai_request_requirement_public_error,
)

if TYPE_CHECKING:
    from core.errors.payload import ErrorPublicPayload
    from core.media.image_execution_binding import ImageRequestParameterSnapshot
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "DEFAULT_NO_VALID_MODELS_REASON",
    "DEFAULT_NO_VIRTUAL_MODELS_REASON",
    "EXECUTION_PLAN_FAILURE_INVALID_REQUEST",
    "EXECUTION_PLAN_STATUS_AVAILABLE",
    "EXECUTION_PLAN_STATUS_ON_COOLDOWN",
    "EXECUTION_PLAN_STATUS_UNAVAILABLE",
    "ExecutionPlan",
    "ExecutionRequirements",
    "resolve_execution_plan_failure_reason",
    "resolve_execution_plan_public_error",
    "resolve_execution_plan_validation_error",
    "set_execution_plan_validation_failure",
)

EXECUTION_PLAN_STATUS_AVAILABLE: Final = "AVAILABLE"
EXECUTION_PLAN_STATUS_ON_COOLDOWN: Final = "ON_COOLDOWN"
EXECUTION_PLAN_STATUS_UNAVAILABLE: Final = "UNAVAILABLE"
EXECUTION_PLAN_FAILURE_INVALID_REQUEST: Final = "invalid_request"
DEFAULT_NO_VALID_MODELS_REASON: Final[str] = "No valid, active models found for task"
DEFAULT_NO_VIRTUAL_MODELS_REASON: Final[str] = "No models available for virtual model."


class ExecutionRequirements(TypedDict):
    capabilities: tuple[str, ...]
    modalities: tuple[str, ...]
    image_request: NotRequired[JSONDict]


class ExecutionPlan(TypedDict):
    universal_ids_to_try: list[str]
    parameter_overrides: dict[str, dict[str, JSONValue]]
    virtual_model_name: str | None
    deferral_key: str | None
    status: Literal["AVAILABLE", "ON_COOLDOWN", "UNAVAILABLE"]
    failure_reason: NotRequired[str]
    failure_error_type: NotRequired[Literal["invalid_request", "server_error"]]
    image_parameter_snapshots: NotRequired[dict[str, ImageRequestParameterSnapshot]]
    requirement_mismatch: NotRequired[OpenAIRequestRequirementMismatch]
    failure_public_error: NotRequired[ErrorPublicPayload]


def set_execution_plan_validation_failure(plan: ExecutionPlan, error: SoAIError) -> None:
    plan["status"] = EXECUTION_PLAN_STATUS_UNAVAILABLE
    plan["failure_error_type"] = EXECUTION_PLAN_FAILURE_INVALID_REQUEST
    plan["failure_reason"] = error.message
    plan["failure_public_error"] = project_public_error(error)


def resolve_execution_plan_validation_error(
    plan: ExecutionPlan, *, unbound_reference: bool = False
) -> ValidationError | None:
    if plan["status"] != EXECUTION_PLAN_STATUS_UNAVAILABLE:
        return None
    public_error = plan.get("failure_public_error")
    failure_type = plan.get("failure_error_type")
    if (
        unbound_reference
        and failure_type is None
        and public_error is not None
        and public_error.code == ErrorType.MODEL_DELETED.value
        and plan["virtual_model_name"] is None
    ):
        return ModelReferenceNotFoundError("Unknown model.", details={"param": "model"})
    if failure_type != EXECUTION_PLAN_FAILURE_INVALID_REQUEST:
        return None
    failure_reason = plan.get("failure_reason")
    if not isinstance(failure_reason, str) or not failure_reason:
        return None
    error = ValidationError(failure_reason, details={"param": "model"})
    mismatch = plan.get("requirement_mismatch")
    if public_error is not None:
        apply_public_error_payload(error, public_error)
    elif mismatch is not None:
        apply_public_error_payload(error, build_openai_request_requirement_public_error(mismatch))
    return error


def resolve_execution_plan_failure_reason(
    plan: ExecutionPlan,
    *,
    default_reason: str,
) -> str:
    public_error = plan.get("failure_public_error")
    if public_error is not None:
        return public_error.message
    failure_reason = plan.get("failure_reason")
    failure_error_type = plan.get("failure_error_type")
    if (
        failure_error_type == EXECUTION_PLAN_FAILURE_INVALID_REQUEST
        and isinstance(failure_reason, str)
        and failure_reason
    ):
        return failure_reason
    return default_reason


def resolve_execution_plan_public_error(
    plan: ExecutionPlan,
    *,
    established_pool_plan: bool,
    trace_id: str | None = None,
) -> ErrorPublicPayload | None:
    validation_error = resolve_execution_plan_validation_error(plan)
    if validation_error is not None:
        return project_public_error(validation_error, trace_id=trace_id)
    public_error = plan.get("failure_public_error")
    if plan["status"] == EXECUTION_PLAN_STATUS_UNAVAILABLE and public_error is not None:
        return replace(public_error, trace_id=trace_id or public_error.trace_id)
    if plan["status"] == EXECUTION_PLAN_STATUS_UNAVAILABLE and (
        established_pool_plan or plan.get("virtual_model_name")
    ):
        unavailable = ServiceUnavailableError(DEFAULT_NO_VIRTUAL_MODELS_REASON)
        unavailable.public_message = DEFAULT_NO_VIRTUAL_MODELS_REASON
        return project_public_error(unavailable, trace_id=trace_id)
    return None
