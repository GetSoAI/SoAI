"""SoAI - Shared translation submission through durable inference admission [backend/orchestrator/control/translation_admission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import uncancel_then_cleanup
from core.concurrency.context import create_system_cancellation_id
from core.database.task_requests import CreateUnifiedTaskRequest
from core.di.validation import require_dependencies
from core.errors.exceptions import ServiceUnavailableError, SoAIError, StateError, ValidationError
from core.models.model_info_fields import is_model_info_active_and_enabled
from core.openai.text_generation_eligibility import is_instruction_text_execution_permitted
from core.serialization.json import serialize_json_compact_stable_strict
from core.tasks.admission_authority import TaskAdmissionAuthority
from core.tasks.asyncio_task_spawner import spawn_tracked_task
from core.translation.admission import (
    TranslationAdmission,
    TranslationOperationRequest,
    TranslationReceipt,
)
from core.translation.contracts import (
    translation_limits,
)
from core.translation.request_errors import build_translation_request_error
from core.types.json import JSONDict
from orchestrator.control.inference_admission_persistence import (
    build_durable_inference_request,
    notify_created_durable_admission,
)
from orchestrator.control.translation_preparation import prepare_translation_task

if TYPE_CHECKING:
    from core.tasks.protocols import TaskCancellationBinderProtocol, TaskFinalizerTrackerProtocol
    from core.tasks.task import Task
    from core.translation.protocols import (
        TranslationPreparationProtocol,
        TranslationRuntimeContextProtocol,
    )
    from orchestrator.control.internal_protocols import (
        OrchestratorControlInferenceAdmissionProtocol,
    )

__all__ = (
    "TranslationAdmissionDependencies",
    "accept_translation_operation",
    "read_translation_context",
)


@dataclass(frozen=True, slots=True)
class TranslationAdmissionDependencies:
    preparation: TranslationPreparationProtocol
    runtime: TranslationRuntimeContextProtocol
    shutdown_event: asyncio.Event
    quiescent_event: asyncio.Event
    finalizers: TaskFinalizerTrackerProtocol
    cancellation_binder: TaskCancellationBinderProtocol

    def __post_init__(self) -> None:
        require_dependencies(
            owner="TranslationAdmissionDependencies",
            preparation=self.preparation,
            runtime=self.runtime,
            shutdown_event=self.shutdown_event,
            quiescent_event=self.quiescent_event,
            finalizers=self.finalizers,
            cancellation_binder=self.cancellation_binder,
        )


async def accept_translation_operation(
    control: OrchestratorControlInferenceAdmissionProtocol,
    deps: TranslationAdmissionDependencies,
    operation: TranslationOperationRequest,
) -> TranslationReceipt:
    database = control.task_registry.database_tasks
    existing = await database.lookup_translation_submission(operation.user_id, operation.submission)
    if existing is not None:
        return existing
    runtime = await deps.runtime()
    if runtime is None:
        raise build_translation_request_error(
            ServiceUnavailableError(
                "Translation context is unavailable. Refresh after the server is ready."
            )
        )
    authority = TaskAdmissionAuthority(
        runtime.runtime_id, deps.shutdown_event, deps.quiescent_event
    )
    failure: SoAIError | None = None
    prepared: Task | None = None
    try:
        if operation.submission.runtime_id == authority.runtime_id:
            prepared = await prepare_translation_task(control, deps.preparation, operation)
    except SoAIError as exception:
        failure = exception
    except TimeoutError:
        failure = ValidationError(
            "Translation preparation timed out while resolving the selected model. Check the backend and retry."
        )
    inference = None
    task_request = None
    if prepared is not None:
        if prepared.orchestration_context is not None:
            inference = build_durable_inference_request(prepared)
            task_request = inference.task
        else:
            task_request = CreateUnifiedTaskRequest(
                task_id=prepared.task_id,
                task_type=prepared.task_type,
                status=prepared.status.value,
                user_id=prepared.user_id,
                owner_id=prepared.owner_id,
                owner_type=prepared.owner_type,
                ttl_ms=prepared.ttl_ms,
                poll_interval_ms=prepared.poll_interval_ms,
                progress_total=prepared.progress_total,
                metadata=serialize_json_compact_stable_strict(dict(prepared.metadata)),
                cancellation_id=prepared.cancellation_id,
            )
    admission = TranslationAdmission(
        operation.submission,
        operation.user_id,
        authority,
        task_request,
        inference,
        operation.workspace,
    )
    settlement = spawn_tracked_task(
        _commit_translation(control, admission, prepared, failure),
        name="translation-admission-settlement",
        cancellation_binder=deps.cancellation_binder,
        cancellation_id=create_system_cancellation_id("translation-admission-settlement"),
        owner="translation-admission-settlement",
        finalizer_tracker=deps.finalizers,
        owner_observes_result=True,
    )
    return await uncancel_then_cleanup(
        settlement, retain_resources_until_complete=True, propagate_cancellation=True
    )


async def _commit_translation(
    control: OrchestratorControlInferenceAdmissionProtocol,
    admission: TranslationAdmission,
    prepared: Task | None,
    failure: SoAIError | None,
) -> TranslationReceipt:
    receipt = await control.task_registry.database_tasks.accept_translation(
        admission, preflight_failure=failure
    )
    if receipt.created:
        task = (
            prepared
            if admission.inference is not None
            else await control.task_registry.get(receipt.task_id, force_refresh=True)
        )
        if task is None:
            raise StateError("Committed translation task could not be loaded.")
        await notify_created_durable_admission(control, task)
    return receipt


async def read_translation_context(
    control: OrchestratorControlInferenceAdmissionProtocol,
    deps: TranslationAdmissionDependencies,
) -> JSONDict:
    runtime = await deps.runtime()
    if runtime is None:
        raise build_translation_request_error(
            ServiceUnavailableError(
                "Translation context is unavailable. Refresh after the server is ready."
            )
        )
    information = control.deps.model_information_service
    catalog = await information.model_get_formatted_list()
    identities = {
        universal_id
        for group, entries in catalog.items()
        if group not in ("virtual", "orphaned")
        for entry in entries
        if isinstance(universal_id := entry.get("universal_id"), str)
    }
    records = await information.model_get_info_batch(sorted(identities)) if identities else {}
    physical = {
        identity
        for identity in identities
        if (record := records.get(identity)) is not None
        and is_model_info_active_and_enabled(record)
        and is_instruction_text_execution_permitted(record)
    }
    virtual: list[str] = []
    for entry in catalog.get("virtual", []):
        members = entry.get("models")
        identity = entry.get("id")
        if (
            not isinstance(identity, str)
            or not isinstance(members, list)
            or entry.get("is_enabled") is not True
        ):
            continue
        if any(
            isinstance(member, dict)
            and isinstance(member.get("universal_id"), str)
            and member["universal_id"] in physical
            for member in members
        ):
            virtual.append(identity)
    return {
        "runtime_id": runtime.runtime_id,
        "eligible_models": sorted(physical | set(virtual)),
        "limits": translation_limits(),
    }
