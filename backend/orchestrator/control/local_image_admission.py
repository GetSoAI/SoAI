"""SoAI - Qualified local image admission for public requests [backend/orchestrator/control/local_image_admission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable
from contextlib import AsyncExitStack
from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.cancellation import CancellationToken
from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.context import create_system_cancellation_id
from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import ServiceUnavailableError, SoAIError, StateError, ValidationError
from core.files.path_policy import ensure_path_within_base
from core.media.image_contracts import IMAGE_REQUEST_PARAMETER_ROLES
from core.media.image_request_codec import decode_image_request
from core.media.image_request_errors import build_image_request_validation_error
from core.media.image_request_sources import read_image_request_sources
from core.models.image_request_parameters import project_image_role_parameters
from core.orchestrator.protocols_lifecycle import InferenceAdmissionReceipt
from core.state.errors import DatabaseTimeoutError, DatabaseWriteAcceptanceUnresolvedError
from core.studio.admission_inputs import ImageAdmissionInputs, await_image_input_capture
from core.studio.execution_policy import build_accepted_image_task
from core.studio.image_capture import (
    ImageInputCaptureRequest,
    ImageInputCaptureSource,
)
from core.studio.image_execution import ImageExecutionPolicy
from core.studio.image_recipe import ImageRecipeRecord
from core.studio.input_assets import ImageTaskAssets
from core.studio.operation_policy import (
    resolve_image_admission_deadline,
    resolve_image_execution_duration_ms,
)
from core.studio.resource_budget import ImageResourceBudget, resolve_image_input_ipc_byte_limit
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.tasks.enums import TaskStatus
from core.tasks.task import Task
from core.timing.constants import LOCAL_IO_TIMEOUT_SEC
from core.timing.epoch import epoch_ms
from core.types.dict import freeze_json_dict
from core.types.json import JSONDict, JSONValue
from orchestrator.control.image_candidate_admission import (
    ImageCandidateAdmissionDependencies,
    prepare_image_candidates,
)
from orchestrator.control.image_submission_preparation import (
    ImageSubmissionPreparationDependencies,
)
from orchestrator.control.inference_admission_persistence import (
    notify_created_durable_admission,
    persist_local_image_admission,
)
from orchestrator.image_candidate_contracts import resolve_image_candidate_profile

if TYPE_CHECKING:
    from orchestrator.control.internal_protocols import (
        OrchestratorControlInferenceAdmissionProtocol,
    )
    from orchestrator.control.local_image_resources import LocalImageAdmissionDependencies

__all__ = ("accept_local_image_request",)


async def accept_local_image_request(
    control: OrchestratorControlInferenceAdmissionProtocol,
    deps: LocalImageAdmissionDependencies,
    task: Task,
    retain_reservation: Callable[[], None],
    existing_task: Task | None = None,
) -> InferenceAdmissionReceipt:
    deadline = resolve_image_admission_deadline(deps.config)
    cancellation = CancellationToken(task.cancellation_id)
    resources = ImageResourceBudget.from_config(deps.config)
    assets = ImageTaskAssets(())
    inputs: ImageAdmissionInputs | None = None
    adopted = False
    uncertain = False
    async with AsyncExitStack() as admission:
        try:
            budget = deadline.restore_execution_budget(now_ms=epoch_ms())
            context = task.require_orchestration_context()
            payload = dict(context.request_payload)
            sources = read_image_request_sources(payload)
            mask = payload.get("mask_temp_path")
            if "images" in payload or payload.get("mask") is not None:
                raise build_image_request_validation_error(
                    "Local image API edits require multipart image and mask uploads. Upload the source bytes instead of JSON image references.",
                    param="image",
                )
            capture_sources: list[ImageInputCaptureSource] = []
            references: list[JSONValue] = []
            if sources or mask is not None:
                if deps.temporary_directory is None:
                    raise build_image_request_validation_error(
                        "The image upload directory is unavailable. Ask an administrator to configure temporary storage.",
                        param="image",
                    )
                scope = deps.inputs.create_workspace_scope(deps.temporary_directory)
                for index, source in enumerate((*sources, *((mask,) if mask is not None else ()))):
                    if not isinstance(source, str):
                        raise build_image_request_validation_error(
                            "Image uploads require valid staged files.", param="image"
                        )
                    confined = await run_joined_thread_call(
                        partial(
                            ensure_path_within_base,
                            deps.temporary_directory,
                            source,
                            description="image upload",
                            error_cls=ValidationError,
                        ),
                        task_name="local-image-upload-path",
                        pool=deps.resources.pool,
                        admission_deadline=budget.deadline,
                        retain_resources_until_complete=True,
                    )
                    relative_path = os.path.relpath(confined, deps.temporary_directory).replace(
                        os.sep, "/"
                    )
                    virtual_path = f"/{relative_path}"
                    is_mask = index == len(sources)
                    capture_sources.append(
                        ImageInputCaptureSource(
                            scope,
                            virtual_path,
                            "mask" if is_mask else "reference",
                            0 if is_mask else index,
                        )
                    )
                    if not is_mask:
                        references.append({"workspace_path": virtual_path})
                lease = await deps.admission.acquire(budget.deadline)
                admission.callback(lease.release)
            async with asyncio.timeout_at(budget.deadline.deadline_monotonic):
                runtime = await deps.runtime()
                if runtime is None:
                    raise ServiceUnavailableError(
                        "The image runtime context is unavailable. Retry after startup."
                    )
                preparation = await control.scheduler.planner.resolve_image_capture_preparation(
                    task, context
                )
                context = preparation.context
                task = task.with_orchestration_context(context)
                policies = resources.capture_policies(
                    preparation.policies,
                    transport_bytes=resolve_image_input_ipc_byte_limit(deps.config),
                    has_mask=mask is not None,
                )
                if capture_sources:
                    capture = deps.inputs.start_image_input_capture(
                        ImageInputCaptureRequest(tuple(capture_sources), policies),
                        paths=deps.paths,
                        resources=deps.resources,
                        deadline=budget.deadline,
                        cancellation=cancellation,
                        owner_observes_result=True,
                    )
                    outcome, interruption = await await_image_input_capture(capture, cancellation)
                    inputs = ImageAdmissionInputs.from_capture(
                        preparation.candidates,
                        policies,
                        outcome,
                        deps.inputs.defer_image_capture_recovery,
                    )
                    if interruption is not None:
                        raise interruption
                else:
                    inputs = ImageAdmissionInputs(preparation.candidates, policies, assets, 0)
                payload.pop("image_temp_paths", None)
                payload.pop("image_temp_path", None)
                payload.pop("mask_temp_path", None)
                if references:
                    payload["images"] = [
                        {"owned_input_index": index} for index in range(len(references))
                    ]
                if mask is not None:
                    payload["mask"] = {"owned_input_index": 0}
                event = context.event
                if event is None:
                    raise StateError("Public image admission requires its inference event.")
                task = task.with_orchestration_context(
                    replace(
                        context,
                        request_payload=payload,
                        event=replace(event, payload=payload),
                        dedup_hash=None,
                        dedup_lead_task_id=None,
                    )
                )
                prepared = await prepare_image_candidates(
                    ImageCandidateAdmissionDependencies(
                        ImageSubmissionPreparationDependencies(
                            control.queue,
                            control.scheduler.planner,
                            control.deps.plugin_manager,
                            deps.capacity,
                            deps.read_receipt,
                        ),
                        deps.inputs,
                        deps.paths,
                        deps.resources,
                        deps.preflight,
                    ),
                    task,
                    inputs,
                    runtime_id=runtime.runtime_id,
                    deadline=deadline,
                    policy=ImageExecutionPolicy.LOCAL_OPENAI,
                    resources=resources,
                    cancellation=cancellation,
                )
                selected = prepared.accepted_candidates[0]
                operation = next(
                    candidate.operation
                    for candidate in preparation.candidates
                    if candidate.universal_id == selected.snapshot.universal_id
                )
                profile = await resolve_image_candidate_profile(
                    control.queue, selected.plugin_name, operation
                )
                roles = project_image_role_parameters(
                    dict(profile.definitions), selected.parameters
                )
                requested_parameters = {
                    role: roles[role]
                    for field, role in IMAGE_REQUEST_PARAMETER_ROLES
                    if field in context.request_payload and role in roles
                }
                if "size" in context.request_payload:
                    requested_parameters.update(width=roles["width"], height=roles["height"])
                requested: JSONDict = {
                    "operation": operation.operation,
                    "model": context.request_payload.get("model"),
                    "parameters": requested_parameters,
                    "overrides": {},
                    "prompt": payload.get("prompt"),
                }
                if operation.operation == "image_edit":
                    requested.update(
                        references=references,
                        mask=(
                            {"workspace_path": capture_sources[-1].virtual_path}
                            if mask is not None
                            else None
                        ),
                    )
                recipe = ImageRecipeRecord(
                    decode_image_request(requested),
                    freeze_json_dict(payload),
                    prepared.accepted_candidates,
                    resources,
                )
                task = build_accepted_image_task(
                    prepared.task,
                    recipe,
                    prepared.assets,
                    deadline,
                    execution_duration_ms=resolve_image_execution_duration_ms(deps.config),
                    metadata=task.metadata,
                )

            if existing_task is not None:
                task = replace(task, status=TaskStatus.QUEUED)

            async def commit() -> InferenceAdmissionReceipt:
                nonlocal adopted, uncertain
                async with AsyncExitStack() as lease:
                    try:
                        if inputs is not None and inputs.assets.inputs:
                            async with asyncio.timeout_at(budget.deadline.deadline_monotonic):
                                await lease.enter_async_context(deps.lease())
                    except TimeoutError:
                        deadline.require_open_for_acceptance(
                            now_ms=epoch_ms(), admission_deadline=budget.deadline
                        )
                        raise
                    deadline.require_open_for_acceptance(
                        now_ms=epoch_ms(), admission_deadline=budget.deadline
                    )
                    cancellation.raise_if_cancelled()
                    try:
                        await persist_local_image_admission(
                            control,
                            task,
                            existing_task=existing_task,
                            admission_deadline=budget.deadline,
                            cancellation=cancellation,
                        )
                    except (DatabaseTimeoutError, DatabaseWriteAcceptanceUnresolvedError):
                        uncertain = True
                        retain_reservation()
                        raise
                    adopted = True
                    retain_reservation()
                try:
                    await notify_created_durable_admission(
                        control, task, publish_created=existing_task is None
                    )
                finally:
                    await deps.acknowledge_capture(inputs)
                return InferenceAdmissionReceipt(task, task.reply_queue)

            writer = spawn_tracked_task(
                commit(),
                name="local-image-admission",
                cancellation_binder=deps.resources.cancellation_binder,
                cancellation_id=create_system_cancellation_id("local-image-admission"),
                owner="local-image-admission",
                finalizer_tracker=deps.resources.finalizers,
                owner_observes_result=True,
            )
            return await uncancel_then_cleanup(
                writer, retain_resources_until_complete=True, propagate_cancellation=True
            )
        finally:
            if inputs is not None:
                assets = inputs.assets
            if assets.inputs and uncertain:
                deps.inputs.defer_image_capture_recovery(assets)
            elif assets.inputs and not adopted:
                cleanup = deps.cleanup(
                    assets,
                    pool=deps.resources.pool,
                    deadline=deadline_after(LOCAL_IO_TIMEOUT_SEC),
                    cancellation=CancellationToken(
                        create_system_cancellation_id("local-image-input-rollback")
                    ),
                )
                try:
                    result = await uncancel_then_cleanup(
                        cleanup, retain_resources_until_complete=True
                    )
                    if result.failure is not None:
                        raise result.failure
                except (SoAIError, OSError, asyncio.CancelledError):
                    deps.inputs.defer_image_capture_recovery(assets)
                    raise
