"""SoAI - Unaccepted image execution snapshots without shared task ownership [backend/orchestrator/control/image_submission_preparation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.di.validation import require_dependencies
from core.errors.exceptions import (
    PayloadTooLargeError,
    ServiceUnavailableError,
    SoAIError,
    StateError,
    ValidationError,
)
from core.media.image_capability_inspection import read_image_discovery_variant_evidence
from core.media.image_descriptor_decoding import decode_image_operation
from core.media.image_request_errors import (
    build_image_request_validation_error,
    select_image_candidate_failure,
)
from core.models.image_request_parameters import (
    project_image_role_parameters,
    resolve_image_output_count,
)
from core.models.model_info_fields import coerce_plugin_name
from core.models.source_identifier import require_source_model_id
from core.orchestrator.execution_plan import (
    EXECUTION_PLAN_STATUS_AVAILABLE,
    resolve_execution_plan_validation_error,
)
from core.orchestrator.protocols_queue import OrchestratorQueueProtocol
from core.plugins.protocols import PluginManagerProtocol
from core.studio.accepted_candidate import ImageAcceptedCandidate
from core.studio.execution_preparation import ImagePreparedExecution
from core.studio.follow_up_upscale import StudioFollowUpAdmission, validate_studio_follow_up_upscale
from core.studio.image_execution import (
    ImageExecutionPolicy,
    ImageExecutionRecord,
    ImageExecutionSafety,
)
from core.studio.image_execution_snapshot import ImageExecutionSnapshot
from core.studio.input_assets import ImageTaskAssets
from core.studio.operation_deadline import ImageOperationDeadline
from core.studio.protocols import ImageReceiptReadProtocol, StudioImagePlanningProtocol
from core.studio.resource_budget import ImageResourceBudget
from core.tasks.execution_budget import earliest_execution_budget
from core.tasks.task import Task
from core.timing.epoch import epoch_ms
from core.types.dict import freeze_json_dict
from core.validation.strict_numbers import require_optional_non_negative_int_strict
from orchestrator.execution.retry_policy import DEFAULT_EXECUTION_RETRY_ATTEMPTS
from orchestrator.image_candidate_contracts import resolve_image_candidate_descriptor
from orchestrator.image_execution_qualification import (
    image_discovery_variant_failure,
    require_local_image_execution_declaration,
    resolve_image_backend_variant,
)
from orchestrator.internal_protocols import OrchestratorCapacityProtocol
from orchestrator.queueing.execution_plan_context import apply_execution_plan_fields
from orchestrator.queueing.parameter_snapshot import apply_image_parameter_snapshot_to_context

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.media.image_contracts import ImageGeometry

__all__ = ("ImageSubmissionPreparationDependencies", "prepare_image_submission")


@dataclass(frozen=True, slots=True)
class ImageSubmissionPreparationDependencies:
    queue: OrchestratorQueueProtocol
    planner: StudioImagePlanningProtocol
    plugin_manager: PluginManagerProtocol
    capacity: OrchestratorCapacityProtocol
    read_receipt: ImageReceiptReadProtocol

    def __post_init__(self) -> None:
        require_dependencies(
            owner="ImageSubmissionPreparationDependencies",
            queue=self.queue,
            planner=self.planner,
            plugin_manager=self.plugin_manager,
            capacity=self.capacity,
            read_receipt=self.read_receipt,
        )


async def prepare_image_submission(
    deps: ImageSubmissionPreparationDependencies,
    task: Task,
    assets: ImageTaskAssets,
    *,
    runtime_id: str,
    deadline: ImageOperationDeadline,
    policy: ImageExecutionPolicy,
    resources: ImageResourceBudget,
    follow_up: StudioFollowUpAdmission | None = None,
    pool: BoundedBlockingPool | None = None,
    cancellation: CancellationTokenProtocol | None = None,
) -> ImagePreparedExecution:
    context = task.require_orchestration_context()
    if context.image_execution is not None:
        raise StateError("Image acceptance preparation cannot replace accepted execution state.")
    restored = deadline.restore_execution_budget(now_ms=epoch_ms())
    budget = earliest_execution_budget(context.execution_budget, restored)
    if budget is None:
        raise StateError("Image preparation requires its original finite execution budget.")
    if budget.deadline.expired():
        raise TimeoutError("The image submission deadline expired before planning.")
    resources.validate_inputs(assets.inputs)
    async with asyncio.timeout_at(budget.deadline.deadline_monotonic):
        plan = await deps.planner.resolve_image_submission_plan(
            task, context, assets, execution_policy=policy, resources=resources
        )
        validation_error = resolve_execution_plan_validation_error(plan)
        if validation_error is not None:
            raise validation_error
        selected_ids = plan["universal_ids_to_try"]
        if plan["status"] != EXECUTION_PLAN_STATUS_AVAILABLE or not selected_ids:
            unavailable = ServiceUnavailableError(
                "No qualified local image model is currently available for this operation. Check model and plugin availability, then submit again."
            )
            unavailable.public_message = unavailable.message
            raise unavailable
        snapshots = plan.get("image_parameter_snapshots", {})
        records = await deps.queue.orchestrator_deps.model_information_service.model_get_info_batch(
            selected_ids
        )
        operation = decode_image_operation(context.request_payload.get("_request_type"))
        checked_backends: dict[str, str | SoAIError] = {}
        generations: dict[str, int | None] = {}
        backend_failure: SoAIError | None = None
        candidates: list[ImageAcceptedCandidate] = []
        output_count = 0
        follow_up_failure: SoAIError | None = None
        follow_up_checks: dict[
            tuple[ImageGeometry, ImageGeometry, tuple[str, ...]],
            ValidationError | PayloadTooLargeError | None,
        ] = {}
        for universal_id in selected_ids:
            parameters = snapshots.get(universal_id)
            if parameters is None:
                raise StateError("Image submission planning omitted accepted member parameters.")
            info = records.get(universal_id)
            if info is None or info.get("universal_id") != universal_id:
                raise build_image_request_validation_error(
                    "The selected image model disappeared during preparation. Rediscover models and submit again.",
                    reason="image_contract_changed",
                )
            declaration = require_local_image_execution_declaration(info)
            plugin_name = coerce_plugin_name(info)
            if plugin_name is None:
                raise StateError("Qualified image member has no plugin identity.")
            descriptor = resolve_image_candidate_descriptor(info, operation)
            if descriptor.fingerprint != parameters.binding.descriptor_fingerprint:
                raise build_image_request_validation_error(
                    "The image descriptor changed during preparation. Rediscover the model and submit again.",
                    reason="image_contract_changed",
                )
            variant = await resolve_image_backend_variant(
                deps.plugin_manager, plugin_name, checked_backends
            )
            if not isinstance(variant, str):
                backend_failure = backend_failure or variant
                continue
            if failure := image_discovery_variant_failure(
                read_image_discovery_variant_evidence(info), variant
            ):
                backend_failure = backend_failure or failure
                continue
            if follow_up is not None:
                if pool is None or cancellation is None:
                    raise StateError(
                        "Studio follow-up validation requires bounded admission resources."
                    )

                def cancel_geometry() -> None:
                    cancellation.cancel("Studio follow-up preparation cancelled.")

                geometry = (
                    parameters.execution_geometry,
                    parameters.delivery_geometry,
                    descriptor.operation.outputs.content_types,
                )
                if geometry not in follow_up_checks:
                    try:
                        await run_joined_thread_call(
                            partial(
                                validate_studio_follow_up_upscale,
                                follow_up,
                                *geometry,
                                resources,
                                checkpoint=partial(
                                    check_cancellation_deadline,
                                    cancellation.thread_event,
                                    budget.deadline,
                                    operation="studio.follow_up_geometry",
                                ),
                            ),
                            task_name="studio-follow-up-geometry",
                            pool=pool,
                            admission_deadline=budget.deadline,
                            retain_resources_until_complete=True,
                            on_cancel=cancel_geometry,
                        )
                    except (ValidationError, PayloadTooLargeError) as geometry_rejection:
                        follow_up_checks[geometry] = geometry_rejection
                    else:
                        follow_up_checks[geometry] = None
                if (geometry_failure := follow_up_checks[geometry]) is not None:
                    follow_up_failure = select_image_candidate_failure(
                        follow_up_failure, geometry_failure
                    )
                    continue
            definitions = dict(parameters.parameter_definitions)
            candidate_output_count = resolve_image_output_count(
                descriptor.operation, definitions, parameters.parameters
            )
            if not candidates:
                output_count = candidate_output_count
            elif candidate_output_count != output_count:
                continue
            if plugin_name not in generations:
                ownership = deps.plugin_manager.describe_worker_ownership(plugin_name)
                if "worker_generation" not in ownership:
                    raise StateError("Image lifecycle authority omitted its worker generation.")
                generations[plugin_name] = require_optional_non_negative_int_strict(
                    ownership.get("worker_generation"),
                    error_message="Qualified image runtime has no current lifecycle identity.",
                )
            candidate = ImageAcceptedCandidate(
                ImageExecutionSnapshot(
                    parameters.binding,
                    universal_id,
                    require_source_model_id(info),
                    runtime_id,
                    declaration.artifact_revision,
                    declaration.artifact_checksums,
                    variant,
                    declaration.pipeline_implementation,
                    generations[plugin_name],
                ),
                plugin_name,
                parameters.parameters,
                parameters.parameter_version,
                freeze_json_dict(project_image_role_parameters(definitions, parameters.parameters)),
            )
            candidates.append(candidate)
        if not candidates:
            if follow_up_failure is not None:
                raise follow_up_failure
            if backend_failure is None:
                raise StateError("Image submission lost its selected backend candidates.")
            raise backend_failure
        selected_ids = [candidate.snapshot.universal_id for candidate in candidates]
        plan["universal_ids_to_try"] = selected_ids
        plan["parameter_overrides"] = {
            identity: plan["parameter_overrides"][identity]
            for identity in selected_ids
            if identity in plan["parameter_overrides"]
        }
        primary = candidates[0]
        prepared_context = apply_execution_plan_fields(context, plan, routing_key=selected_ids[0])
        prepared_context = apply_image_parameter_snapshot_to_context(
            prepared_context, snapshots[selected_ids[0]], primary.plugin_name
        )
        prepared_context = replace(
            prepared_context,
            plugin_name=primary.plugin_name,
            image_execution=ImageExecutionRecord(
                policy=policy,
                snapshot=primary.snapshot,
                output_count=output_count,
                maximum_attempts=DEFAULT_EXECUTION_RETRY_ATTEMPTS,
                clock_observed_at_ms=deadline.accepted_at_ms,
                safety=ImageExecutionSafety.UNATTEMPTED,
                attempt_token=None,
            ),
            execution_budget=budget,
            dedup_hash=None,
            dedup_lead_task_id=None,
        )
        return ImagePreparedExecution(
            task.with_orchestration_context(prepared_context), tuple(candidates), assets
        )
