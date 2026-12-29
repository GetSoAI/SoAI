"""SoAI - Bounded per-candidate image input admission over one shortlist [backend/orchestrator/control/image_candidate_admission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.protocols import CancellationTokenProtocol
from core.di.validation import require_dependencies
from core.errors.exceptions import (
    PayloadTooLargeError,
    ServiceUnavailableError,
    SoAIError,
    StateError,
    ValidationError,
)
from core.media.image_request_errors import (
    build_image_request_validation_error,
    is_image_direct_delivery_unreachable,
)
from core.studio.admission_allowance import ImageAdmissionAllowance
from core.studio.admission_inputs import ImageAdmissionInputs
from core.studio.execution_preparation import ImagePreparedExecution
from core.studio.follow_up_upscale import StudioFollowUpAdmission
from core.studio.image_execution import ImageExecutionPolicy
from core.studio.image_file_resources import ImageFileOperationResources
from core.studio.image_storage_paths import ImageStoragePaths
from core.studio.operation_deadline import ImageOperationDeadline
from core.studio.protocols import ImageInputFilesProtocol
from core.studio.resource_budget import ImageResourceBudget
from core.tasks.execution_budget import earliest_execution_budget
from core.tasks.task import Task
from core.timing.epoch import epoch_ms
from orchestrator.control.image_prompt_preflight import preflight_image_prompts
from orchestrator.control.image_submission_preparation import (
    ImageSubmissionPreparationDependencies,
    prepare_image_submission,
)
from orchestrator.image_execution_qualification import IMAGE_BACKEND_AVAILABILITY_REASONS

__all__ = ("ImageCandidateAdmissionDependencies", "prepare_image_candidates")


@dataclass(frozen=True, slots=True)
class _Preparation:
    runtime_id: str
    deadline: ImageOperationDeadline
    policy: ImageExecutionPolicy
    resources: ImageResourceBudget
    admission_deadline: MonotonicDeadline
    follow_up: StudioFollowUpAdmission | None


@dataclass(frozen=True, slots=True)
class ImageCandidateAdmissionDependencies:
    submission: ImageSubmissionPreparationDependencies
    inputs: ImageInputFilesProtocol
    paths: ImageStoragePaths
    resources: ImageFileOperationResources
    preflight: ImageAdmissionAllowance

    def __post_init__(self) -> None:
        require_dependencies(
            owner="ImageCandidateAdmissionDependencies",
            submission=self.submission,
            inputs=self.inputs,
            paths=self.paths,
            resources=self.resources,
            preflight=self.preflight,
        )


async def _replace_inputs(
    deps: ImageCandidateAdmissionDependencies,
    inputs: ImageAdmissionInputs,
    policy: int,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
) -> ValidationError | PayloadTooLargeError | None:
    operation = deps.inputs.start_image_input_preparation(
        inputs.assets,
        inputs.policies[policy],
        paths=deps.paths,
        resources=deps.resources,
        deadline=deadline,
        cancellation=cancellation,
        owner_observes_result=True,
    )
    try:
        result = await asyncio.shield(operation)
    except asyncio.CancelledError:
        cancellation.cancel("Image input replacement cancelled.")
        await uncancel_then_cleanup(operation, retain_resources_until_complete=True)
        if not operation.cancelled() and operation.exception() is None:
            settled = operation.result()
            if settled.failure is None:
                inputs.record_prepared(settled.assets, policy)
            else:
                inputs.record_released(settled.assets)
        raise
    if result.failure is None:
        inputs.record_prepared(result.assets, policy)
        return None
    inputs.record_released(result.assets)
    if not isinstance(result.failure, ValidationError | PayloadTooLargeError):
        raise result.failure
    return result.failure


def _candidate_subset(
    task: Task, inputs: ImageAdmissionInputs, identities: tuple[str, ...]
) -> Task:
    if len(inputs.candidates) == 1:
        return task
    context = task.require_orchestration_context()
    shortlist = tuple(candidate.universal_id for candidate in inputs.candidates)
    if (
        context.execution_universal_ids != shortlist
        or tuple(identity for identity in shortlist if identity in identities) != identities
    ):
        raise StateError("Image admission lost its ordered candidate shortlist.")
    return task.with_orchestration_context(
        replace(
            context,
            execution_universal_ids=identities,
            parameter_overrides={
                universal_id: parameters
                for universal_id, parameters in context.parameter_overrides.items()
                if universal_id in identities
            },
        )
    )


async def _prepare(
    deps: ImageCandidateAdmissionDependencies,
    task: Task,
    inputs: ImageAdmissionInputs,
    identities: tuple[str, ...],
    preparation: _Preparation,
    cancellation: CancellationTokenProtocol,
) -> ImagePreparedExecution:
    return await prepare_image_submission(
        deps.submission,
        _candidate_subset(task, inputs, identities),
        inputs.assets,
        runtime_id=preparation.runtime_id,
        deadline=preparation.deadline,
        policy=preparation.policy,
        resources=preparation.resources,
        follow_up=preparation.follow_up,
        pool=deps.resources.pool if preparation.follow_up is not None else None,
        cancellation=cancellation,
    )


async def _admit_policy(
    deps: ImageCandidateAdmissionDependencies,
    task: Task,
    inputs: ImageAdmissionInputs,
    identities: tuple[str, ...],
    preparation: _Preparation,
    prompt_rejected: set[str],
    cancellation: CancellationTokenProtocol,
) -> ImagePreparedExecution | SoAIError:
    try:
        prepared = await _prepare(deps, task, inputs, identities, preparation, cancellation)
    except ServiceUnavailableError as failure:
        if (failure.public_details or {}).get("reason") not in IMAGE_BACKEND_AVAILABILITY_REASONS:
            raise
        return failure
    except (ValidationError, PayloadTooLargeError) as failure:
        if (failure.public_details or {}).get("reason") in (
            "image_contract_changed",
            "image_contract_invalid",
        ):
            raise
        return failure
    preflight = await preflight_image_prompts(
        deps.submission,
        prepared,
        resources=deps.resources,
        allowance=deps.preflight,
        deadline=preparation.admission_deadline,
        input_budget=preparation.resources,
        cancellation=cancellation,
    )
    prompt_rejected.update(
        candidate.snapshot.universal_id
        for candidate in prepared.accepted_candidates
        if candidate.snapshot.universal_id not in preflight.passing
    )
    if len(preflight.passing) == len(prepared.accepted_candidates):
        return prepared
    if not preflight.passing:
        if preflight.failure is None:
            raise StateError("Image prompt preflight rejected candidates without a cause.")
        return preflight.failure
    replanned = await _prepare(deps, task, inputs, preflight.passing, preparation, cancellation)
    checked = {
        candidate.snapshot.universal_id: candidate for candidate in prepared.accepted_candidates
    }
    if any(
        (earlier := checked.get(candidate.snapshot.universal_id)) is None
        or not candidate.matches_contract(earlier)
        for candidate in replanned.accepted_candidates
    ):
        raise build_image_request_validation_error(
            "The image model changed after its prompt was checked. Rediscover models and submit again.",
            reason="image_contract_changed",
        )
    return replanned


async def prepare_image_candidates(
    deps: ImageCandidateAdmissionDependencies,
    task: Task,
    inputs: ImageAdmissionInputs,
    *,
    runtime_id: str,
    deadline: ImageOperationDeadline,
    policy: ImageExecutionPolicy,
    resources: ImageResourceBudget,
    cancellation: CancellationTokenProtocol,
    follow_up: StudioFollowUpAdmission | None = None,
) -> ImagePreparedExecution:
    budget = earliest_execution_budget(
        task.require_orchestration_context().execution_budget,
        deadline.restore_execution_budget(now_ms=epoch_ms()),
    )
    if budget is None:
        raise StateError("Image candidate admission requires its finite execution budget.")
    preparation = _Preparation(runtime_id, deadline, policy, resources, budget.deadline, follow_up)
    prompt_rejected: set[str] = set()
    delivery_rejected: set[int] = set()
    rejection: SoAIError | None = None
    for index, candidate in enumerate(inputs.candidates):
        input_policy = inputs.policy_index(index)
        if (
            inputs.is_rejected(input_policy)
            or input_policy in delivery_rejected
            or candidate.universal_id in prompt_rejected
        ):
            continue
        cancellation.raise_if_cancelled()
        if inputs.needs_preparation(input_policy):
            input_failure = await _replace_inputs(
                deps, inputs, input_policy, budget.deadline, cancellation
            )
            if input_failure is not None:
                rejection = rejection or input_failure
                inputs.reject(input_policy)
                continue
        identities = tuple(
            candidate.universal_id
            for candidate in inputs.candidates[index:]
            if candidate.universal_id not in prompt_rejected
        )
        result = await _admit_policy(
            deps, task, inputs, identities, preparation, prompt_rejected, cancellation
        )
        if not isinstance(result, SoAIError):
            return result
        rejection = rejection or result
        if candidate.universal_id not in prompt_rejected:
            if is_image_direct_delivery_unreachable(result):
                delivery_rejected.add(input_policy)
            else:
                inputs.reject(input_policy)
    if rejection is None:
        raise StateError("Every image candidate was rejected without a recorded cause.")
    raise rejection
