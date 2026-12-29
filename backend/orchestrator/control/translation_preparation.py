"""SoAI - Translation source preflight and frozen execution preparation [backend/orchestrator/control/translation_preparation.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from core.errors.exceptions import ServiceUnavailableError, StateError, ValidationError
from core.events.types_models_requests import InferenceRequestReceived
from core.models.model_info_fields import is_model_info_active_and_enabled
from core.models.reference_resolution import collect_virtual_model_universal_ids
from core.openai.text_generation_eligibility import is_instruction_text_execution_permitted
from core.orchestrator.execution_plan import (
    EXECUTION_PLAN_STATUS_AVAILABLE,
    resolve_execution_plan_validation_error,
)
from core.orchestrator.protocols_lifecycle import InferenceAdmissionRequest
from core.runtime.request_sources import REQUEST_SOURCE_SYSTEM
from core.runtime.soai_identifiers import build_soai_id
from core.tasks.task import Task
from core.tasks.type_catalog import TASK_TYPE_TEXT_TRANSLATION
from core.timing.epoch import epoch_ms
from core.translation.admission import (
    TRANSLATION_MANIFEST_KEY,
    TRANSLATION_SUBMISSION_KEY,
    TranslationOperationRequest,
)
from core.translation.checkpoint import TranslationCheckpoint
from core.translation.contracts import (
    TRANSLATION_CAPABILITY,
    TRANSLATION_TTL_MS,
    TranslationRequest,
    decode_translation_request,
)
from core.translation.manifest import translation_fingerprint
from core.translation.request_errors import build_translation_request_error
from core.translation.segments import TranslationSourcePlan
from core.types.dict import freeze_json_dict
from orchestrator.control.inference_admission import prepare_inference_request
from orchestrator.lifecycle.task_tracking.model_context import build_model_context
from orchestrator.queueing.execution_plan_context import apply_execution_plan_context

if TYPE_CHECKING:
    from core.translation.protocols import TranslationPreparationProtocol
    from orchestrator.control.internal_protocols import (
        OrchestratorControlInferenceAdmissionProtocol,
    )

__all__ = ("prepare_translation_task",)


async def prepare_translation_task(
    control: OrchestratorControlInferenceAdmissionProtocol,
    preparation: TranslationPreparationProtocol,
    operation: TranslationOperationRequest,
) -> Task:
    request = decode_translation_request(dict(operation.supplied))
    accepted_at = epoch_ms()
    task_id = operation.submission.task_id(operation.user_id)
    admission = InferenceAdmissionRequest(
        request_context=operation.request_context,
        payload={
            "model": request.model,
            "messages": [{"role": "user", "content": "Translation preparation"}],
        },
        task_type=TASK_TYPE_TEXT_TRANSLATION,
        user_id=operation.user_id,
        owner_type="http_request",
        owner_id=build_soai_id(("translation", str(operation.user_id))),
        cancellation_id=task_id,
        metadata={},
        request_event_class=InferenceRequestReceived,
        request_source=REQUEST_SOURCE_SYSTEM,
        delivery_mode="async",
        required_capabilities=(TRANSLATION_CAPABILITY,),
        task_id=task_id,
        attach_reply_queue=False,
    )
    task = await prepare_inference_request(control, admission)
    source = await preparation.plan_source(request)
    if not source.units:
        return await _prepare_no_inference(control, preparation, task, request, source, operation)
    context = task.require_orchestration_context()
    plan = await control.scheduler.planner.resolve_execution_plan(task, context, None)
    validation = resolve_execution_plan_validation_error(plan)
    if validation is not None:
        raise validation
    if plan["status"] != EXECUTION_PLAN_STATUS_AVAILABLE or not plan["universal_ids_to_try"]:
        raise build_translation_request_error(
            ServiceUnavailableError("The selected translator has no eligible model available.")
        )
    member = plan["universal_ids_to_try"][0]
    plan["universal_ids_to_try"] = [member]
    planned = await apply_execution_plan_context(
        queue=control.queue, task=task, context=context, plan=plan, routing_key=member
    )
    model = planned.resolved_model
    if model is None:
        raise build_translation_request_error(
            ServiceUnavailableError("The selected translation model is unavailable.")
        )
    manifest = await preparation.prepare(
        request,
        model.model_info,
        build_model_context(planned.task, model.model_info),
        source=source,
    )
    manifest = replace(
        manifest,
        binding=replace(manifest.binding, virtual_model_name=planned.context.virtual_model_name),
    )
    frozen = manifest.to_dict()
    metadata = {
        TRANSLATION_SUBMISSION_KEY: operation.submission.to_dict(),
        TRANSLATION_MANIFEST_KEY: frozen,
    }
    task = replace(planned.task, metadata=freeze_json_dict(metadata), ttl_ms=TRANSLATION_TTL_MS)
    if not manifest.batches:
        return replace(task, orchestration_context=None)
    context = task.require_orchestration_context()
    event = context.event
    if event is None:
        raise StateError("Prepared translation task lost its inference event.")
    payload = preparation.build_payload(manifest, manifest.batches[0], repair=False)
    return task.with_orchestration_context(
        replace(
            context,
            request_payload=payload,
            event=replace(event, payload=payload),
            virtual_model_name=None,
            translation_checkpoint=TranslationCheckpoint(
                translation_fingerprint(frozen), accepted_at
            ),
        )
    )


async def _prepare_no_inference(
    control: OrchestratorControlInferenceAdmissionProtocol,
    preparation: TranslationPreparationProtocol,
    task: Task,
    request: TranslationRequest,
    source: TranslationSourcePlan,
    operation: TranslationOperationRequest,
) -> Task:
    context = task.require_orchestration_context()
    virtual_models = await control.lifecycle.startup.get_virtual_model_map()
    virtual = virtual_models.get(request.model)
    candidates = (
        collect_virtual_model_universal_ids(virtual)
        if virtual is not None
        else (context.routing_key,) if context.routing_key is not None else ()
    )
    records = await control.deps.model_information_service.model_get_info_batch(list(candidates))
    for universal_id in candidates:
        record = records.get(universal_id)
        if (
            record is None
            or not is_model_info_active_and_enabled(record)
            or not is_instruction_text_execution_permitted(record)
        ):
            continue
        selected = task.with_orchestration_context(
            replace(context, execution_universal_ids=(universal_id,))
        )
        manifest = await preparation.prepare(
            request, record, build_model_context(selected, record), source=source
        )
        manifest = replace(
            manifest,
            binding=replace(
                manifest.binding, virtual_model_name=request.model if virtual is not None else None
            ),
        )
        return replace(
            task,
            orchestration_context=None,
            ttl_ms=TRANSLATION_TTL_MS,
            metadata=freeze_json_dict(
                {
                    TRANSLATION_SUBMISSION_KEY: operation.submission.to_dict(),
                    TRANSLATION_MANIFEST_KEY: manifest.to_dict(),
                }
            ),
        )
    raise ValidationError("Select an enabled model that follows text translation instructions.")
