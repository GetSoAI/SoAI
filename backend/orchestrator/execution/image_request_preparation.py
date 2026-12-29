"""SoAI - Verified owned inputs and exact image prompt budgets [backend/orchestrator/execution/image_request_preparation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, replace

from core.concurrency.bounded_blocking import run_bounded_blocking_call
from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.protocols import CancellationTokenProtocol
from core.errors.exceptions import StateError
from core.media.built_in_image_execution import BUILT_IN_LOSSLESS_INTERMEDIATE_FIELD
from core.media.built_in_image_identity import is_built_in_image_universal_id
from core.media.image_contracts import (
    ImageGeometry,
    ImageOperationDescriptor,
)
from core.media.image_delivery_geometry import padding_for_image_upscale
from core.media.image_input_validation import validate_image_input_constraints
from core.media.image_request_delivery import (
    plan_studio_edit_canvas,
    uses_studio_edit_canvas,
)
from core.models.image_request_parameters import (
    advance_image_seed,
    project_image_role_parameters,
    validate_image_operation_parameters,
)
from core.models.model_context import ModelContext
from core.plugins.protocols_instance import PluginInstanceProtocol
from core.runtime.request_context import RequestContext
from core.studio.execution_policy import resolve_task_image_assets, resolve_task_image_execution
from core.studio.image_attempt_authority import ImageAttemptAuthority
from core.studio.image_file_resources import ImageFileOperationResources
from core.studio.image_recipe import ImageRecipeRecord
from core.tasks.execution_budget import ExecutionBudget
from core.tasks.task import Task
from core.types.json import JSONDict, is_json_dict
from orchestrator.execution.execution_phase_timeouts import (
    ExecutionPhase,
    await_within_execution_budget,
)
from orchestrator.execution.image_prompt_budgets import (
    build_image_prompt_counts,
    validate_image_prompt_count,
)
from orchestrator.execution.image_result_dependencies import ImageResultDependencies
from orchestrator.execution.image_runtime_call import (
    ImageRuntimeCallState,
    await_image_runtime_call,
)
from orchestrator.image_candidate_contracts import resolve_image_candidate_descriptor
from orchestrator.image_request_payload import build_image_role_payload, prepare_image_input_payload
from orchestrator.image_request_resolution import resolve_candidate_image_request
from orchestrator.queueing.internal_protocols import QueueServiceView

__all__ = ("PreparedQualifiedImageRequest", "prepare_qualified_image_request")


@dataclass(frozen=True, slots=True)
class PreparedQualifiedImageRequest:
    payload: JSONDict
    operation: ImageOperationDescriptor
    expected_geometry: ImageGeometry
    crop_box: tuple[int, int, int, int] | None
    model_context: ModelContext


async def prepare_qualified_image_request(
    files: ImageResultDependencies,
    task: Task,
    plugin: PluginInstanceProtocol,
    model_info: JSONDict,
    *,
    queue: QueueServiceView,
    model_context: ModelContext,
    request_context: RequestContext,
    budget: ExecutionBudget,
    cancellation: CancellationTokenProtocol,
    runtime: ImageRuntimeCallState,
    runtime_authority: ImageAttemptAuthority,
) -> PreparedQualifiedImageRequest:
    deadline = budget.deadline
    execution = resolve_task_image_execution(task)
    assets = resolve_task_image_assets(task)
    if execution is None or assets is None or not execution.can_authorize_attempt:
        raise StateError("Image payload preparation requires its unexecuted accepted authority.")
    context = task.require_orchestration_context()
    recipe = ImageRecipeRecord.from_dict(task.metadata["image_recipe"])
    resolved = await resolve_candidate_image_request(
        queue,
        execution.snapshot.universal_id,
        model_info,
        context,
        context.parameter_overrides.get(execution.snapshot.universal_id, {}),
        captured_inputs=assets.inputs,
        image_recipe=recipe,
    )
    if resolved is None or resolved.binding != execution.snapshot.binding:
        raise StateError("Image payload preparation lost its accepted parameter binding.")
    operation = resolve_image_candidate_descriptor(
        model_info, execution.snapshot.binding.operation
    ).operation
    geometry = validate_image_operation_parameters(
        operation,
        dict(resolved.parameter_definitions),
        dict(resolved.parameters),
        source_geometry=validate_image_input_constraints(
            operation, assets.inputs, recipe.effective_request
        ),
        expected_output_count=execution.output_count,
        masked=any(snapshot.role == "mask" for snapshot in assets.inputs),
    )
    definitions = dict(resolved.parameter_definitions)
    output_index = execution.global_output_index(0)
    parameters = project_image_role_parameters(
        definitions, advance_image_seed(definitions, resolved.parameters, output_index)
    )
    model_context = replace(
        model_context,
        parameters=advance_image_seed(definitions, model_context.parameters, output_index),
    )
    payload = build_image_role_payload(
        dict(recipe.effective_request), parameters, execution.snapshot.source_model_id
    )
    encoding = recipe.delivery_encoding
    if (
        is_built_in_image_universal_id(execution.snapshot.universal_id)
        and encoding is not None
        and encoding.quality is not None
    ):
        payload[BUILT_IN_LOSSLESS_INTERMEDIATE_FIELD] = True
    edit_canvas = plan_studio_edit_canvas(
        operation,
        recipe.effective_request,
        geometry,
        sum(snapshot.role == "reference" for snapshot in assets.inputs),
        recipe.resources.maximum_pixels,
    )
    payload.update(
        await prepare_image_input_payload(
            files.read_receipt,
            assets,
            resources=ImageFileOperationResources(
                files.pool, files.finalizers, files.cancellation_binder
            ),
            budget=recipe.resources,
            deadline=deadline,
            cancellation=cancellation,
            operation=operation,
            edit_canvas=edit_canvas.reference if edit_canvas is not None else None,
            edit_geometry=(
                geometry if uses_studio_edit_canvas(operation, recipe.effective_request) else None
            ),
        )
    )
    await await_within_execution_budget(
        run_bounded_blocking_call(
            files.pool,
            runtime.ownership.validate_request_size,
            {**payload, "_image_execution": runtime_authority.to_dict()},
            request_context,
            model_context,
        ),
        budget=budget,
        phase=ExecutionPhase.RESPONSE,
        task_registry=files.registry,
        task=task,
    )
    await _validate_prompt_budgets(
        files,
        task,
        plugin,
        payload,
        operation,
        model_context,
        request_context,
        budget,
        cancellation,
        runtime,
    )
    check_cancellation_deadline(
        cancellation.thread_event, deadline, operation="image-runtime-preparation"
    )
    padding = (
        padding_for_image_upscale(assets.inputs[0].execution_geometry, operation)
        if operation.upscale is not None
        else None
    )
    crop_box = (
        padding.scaled_box(padding.execution_factor(geometry)) if padding is not None else None
    )
    if edit_canvas is not None:
        crop_box = edit_canvas.output_box
    return PreparedQualifiedImageRequest(payload, operation, geometry, crop_box, model_context)


async def _validate_prompt_budgets(
    files: ImageResultDependencies,
    task: Task,
    plugin: PluginInstanceProtocol,
    payload: JSONDict,
    operation: ImageOperationDescriptor,
    model_context: ModelContext,
    request_context: RequestContext,
    budget: ExecutionBudget,
    cancellation: CancellationTokenProtocol,
    runtime: ImageRuntimeCallState,
) -> None:
    for count in build_image_prompt_counts(operation, payload):
        check_cancellation_deadline(
            cancellation.thread_event, budget.deadline, operation="image-prompt-token-count"
        )
        response = await await_image_runtime_call(
            files,
            runtime,
            plugin.count_prompt_tokens(
                count.to_payload(
                    operation, model_context.source_model_id, runtime="warm", inputs=payload
                ),
                request_context,
                model_context,
            ),
            task=task,
            budget=budget,
        )
        runtime.unsettled = False
        validate_image_prompt_count(count, response if is_json_dict(response) else None)
