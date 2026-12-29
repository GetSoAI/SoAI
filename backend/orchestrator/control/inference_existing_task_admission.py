"""SoAI - Durable admission for pre-created inference tasks [backend/orchestrator/control/inference_existing_task_admission.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import cancellation_cleanup
from core.errors.error_types import ErrorType
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.exceptions import ValidationError
from core.errors.public_projection import project_public_error
from core.errors.unexpected_exceptions import HANDLED_RUNTIME_EXCEPTIONS
from core.events.types_models_requests import InferenceRequestReceived
from core.licensing.admission import LicensingOperationClass
from core.licensing.enforcement import LICENSING_RESTRICTED_MESSAGE
from core.licensing.protocols import LicensingStatusProtocol
from core.logging.trace import get_logger
from core.openai.request_fields import require_model_name
from core.orchestrator.execution_plan import resolve_execution_plan_validation_error
from core.orchestrator.protocols_scheduler import SchedulerPlanningProtocol
from core.runtime.shutdown_errors import SERVER_SHUTTING_DOWN_MESSAGE
from core.tasks.errors import TASK_STATE_PERSISTENCE_FAILED_MESSAGE
from core.tasks.failure_events import send_error_event, send_error_event_and_finalize
from core.tasks.orchestration_context import OrchestrationContext
from core.tasks.task import Task
from core.tasks.task_cancellation import cancel
from orchestrator.control.inference_request_primitives import (
    serialize_request_context_payload,
)
from orchestrator.durable_requeue import durably_requeue_task
from orchestrator.queueing.execution_plan_context import (
    apply_execution_plan_context,
    resolve_execution_plan_routing_key,
)
from orchestrator.queueing.execution_plan_error_handling import (
    settle_execution_plan_preparation_failure,
)
from orchestrator.queueing.execution_reservations import change_execution_reservation
from orchestrator.queueing.internal_protocols import QueueServiceView
from orchestrator.queueing.routing_transition import (
    CandidateRevalidationDecision,
    commit_routing_transition,
)
from orchestrator.scheduling.model_eligibility_result import ModelEligibilityResult

if TYPE_CHECKING:
    from orchestrator.control.local_image_resources import LocalImageAdmission

__all__ = ("admit_existing_inference_task_event",)

LOGGER_NAME = "SoAI.orchestrator.control.inference_existing_task_admission"
OPERATION = "orchestrator.control.inference_existing.plan"
OPERATION_REQUEUE_TASK = "orchestrator.control.inference_existing.requeue"


async def admit_existing_inference_task_event(
    *,
    queue: QueueServiceView,
    planner: SchedulerPlanningProtocol,
    licensing_status: LicensingStatusProtocol,
    accept_local_image: LocalImageAdmission,
    event: InferenceRequestReceived,
) -> None:
    logger = get_logger(LOGGER_NAME)
    if queue.is_quiescent.is_set():
        await send_error_event(
            event.reply_channel,
            SERVER_SHUTTING_DOWN_MESSAGE,
            ErrorType.SERVICE_UNAVAILABLE,
            context=event.context,
        )
        if isinstance(event.task_id, str) and event.task_id.strip():
            await cancel(
                queue.task_registry,
                event.task_id,
                reason=SERVER_SHUTTING_DOWN_MESSAGE,
                context=event.context,
            )
        return
    task_id = event.task_id
    if not isinstance(task_id, str) or not task_id.strip():
        await send_error_event(
            event.reply_channel,
            "Task ID is required.",
            ErrorType.INVALID_REQUEST,
            context=event.context,
        )
        return
    registry = queue.task_registry
    task = await registry.attach_reply_queue(task_id, event.reply_channel)
    if task is None:
        await send_error_event(
            event.reply_channel,
            "Task not found.",
            ErrorType.INVALID_REQUEST,
            context=event.context,
        )
        return
    if task.status.is_terminal():
        await send_error_event(
            event.reply_channel,
            "Task is already terminal.",
            ErrorType.INVALID_REQUEST,
            context=event.context,
        )
        return
    if (
        task.orchestration_context is not None
        and task.orchestration_context.image_execution is not None
    ):
        return
    licensing_admission = await licensing_status.admission(LicensingOperationClass.ORDINARY)
    if not licensing_admission.allowed:
        await send_error_event_and_finalize(
            event.reply_channel,
            LICENSING_RESTRICTED_MESSAGE,
            ErrorType.FORBIDDEN,
            registry=registry,
            task_id=task_id,
            expected_task=task,
        )
        return
    cancel_decision = await queue.cancel_if_cancelled(
        task,
        reason="Task cancelled before processing.",
    )
    if cancel_decision is not None:
        return
    try:
        model_name = require_model_name(event.payload)
    except ValidationError as exception:
        await send_error_event_and_finalize(
            event.reply_channel,
            str(exception) or "Request validation failed.",
            ErrorType.INVALID_REQUEST,
            registry=registry,
            task_id=task_id,
            expected_task=task,
        )
        return
    expected_task = task
    context = task.orchestration_context or OrchestrationContext()
    request_source_value = context.request_source
    if request_source_value is None:
        await send_error_event_and_finalize(
            event.reply_channel,
            "Task orchestration context is missing request_source.",
            ErrorType.SERVER_ERROR,
            registry=registry,
            task_id=task_id,
            expected_task=task,
        )
        return
    delivery_mode_value = context.delivery_mode
    delivery_mode = delivery_mode_value.strip() if isinstance(delivery_mode_value, str) else ""
    if not delivery_mode:
        await send_error_event_and_finalize(
            event.reply_channel,
            "Task orchestration context is missing delivery_mode.",
            ErrorType.SERVER_ERROR,
            registry=registry,
            task_id=task_id,
            expected_task=task,
        )
        return
    excluded_universal_ids = (
        set(context.excluded_universal_ids) if context.excluded_universal_ids else None
    )
    try:
        request_context = replace(
            context,
            priority_assignment=await queue.assign_request_priority(event.payload),
            event=event,
            request_payload=dict(event.payload),
            request_event_type=event.__class__.__name__,
            request_context_data=serialize_request_context_payload(event.context),
            required_capabilities=tuple(event.required_capabilities or ()),
            required_modalities=tuple(event.required_modalities or ()),
            request_source=request_source_value,
            delivery_mode=delivery_mode,
        )
        plan = await planner.resolve_execution_plan(task, request_context, excluded_universal_ids)
    except asyncio.CancelledError:
        await _release_execution_reservation(queue, task)
        raise
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        await settle_execution_plan_preparation_failure(
            queue=queue,
            event=event,
            task_id=task_id,
            task=task,
            exception=exception,
            operation=OPERATION,
            logger=logger,
        )
        return
    validation_error = resolve_execution_plan_validation_error(
        plan, unbound_reference=context.routing_key is None
    )
    if validation_error is not None:
        await _release_execution_reservation(queue, task)
        public_error = project_public_error(
            validation_error,
            trace_id=event.context.trace_id if event.context is not None else None,
        )
        await send_error_event_and_finalize(
            event.reply_channel,
            public_error.message,
            ErrorType.INVALID_REQUEST,
            registry=registry,
            task_id=task_id,
            expected_task=task,
            public_error=public_error,
        )
        return
    try:
        plan_context = await apply_execution_plan_context(
            queue=queue,
            task=task,
            context=request_context,
            plan=plan,
            routing_key=resolve_execution_plan_routing_key(
                request_context,
                plan,
                requested_model_name=model_name,
            ),
        )
    except asyncio.CancelledError:
        await _release_execution_reservation(queue, task)
        raise
    except HANDLED_RUNTIME_EXCEPTIONS as exception:
        await settle_execution_plan_preparation_failure(
            queue=queue,
            event=event,
            task_id=task_id,
            task=task,
            exception=exception,
            operation=OPERATION,
            logger=logger,
        )
        return
    prepared = plan_context.context
    if prepared.image_binding is not None and prepared.execution_universal_ids:
        selected = await queue.orchestrator_deps.model_information_service.model_get_info(
            prepared.execution_universal_ids[0]
        )
        if selected is not None and "local_image_execution" in selected:
            retained = False

            def retain_reservation() -> None:
                nonlocal retained
                retained = True

            try:
                await accept_local_image(
                    plan_context.task.with_orchestration_context(prepared),
                    retain_reservation,
                    expected_task,
                )
            except asyncio.CancelledError:
                if not retained:
                    await _release_execution_reservation(queue, task)
                raise
            except HANDLED_RUNTIME_EXCEPTIONS as exception:
                if retained:
                    raise
                await settle_execution_plan_preparation_failure(
                    queue=queue,
                    event=event,
                    task_id=task_id,
                    task=task,
                    exception=exception,
                    operation=OPERATION,
                    logger=logger,
                )
            return
    task = plan_context.task
    handoff_started = False
    try:
        transition = await commit_routing_transition(
            queue,
            CandidateRevalidationDecision(
                expected_task,
                plan_context.context,
                ModelEligibilityResult(
                    "eligible" if plan_context.resolved_model else "unavailable"
                ),
            ),
        )
        if transition.status == "stale":
            return
        task = transition.task
        if transition.status == "persistence_failed":
            await _release_execution_reservation(queue, task)
            await send_error_event_and_finalize(
                event.reply_channel,
                TASK_STATE_PERSISTENCE_FAILED_MESSAGE,
                ErrorType.SERVER_ERROR,
                registry=registry,
                task_id=task_id,
                expected_task=task,
            )
            return
        handoff_started = True
        requeued = await durably_requeue_task(
            queue,
            registry,
            task,
            logger=logger,
            operation=OPERATION_REQUEUE_TASK,
            failure_message="Failed to enqueue pre-created task for orchestration.",
        )
        if not requeued:
            await _release_execution_reservation(queue, task)
            await send_error_event_and_finalize(
                event.reply_channel,
                "Failed to enqueue task for orchestration.",
                ErrorType.SERVER_ERROR,
                registry=registry,
                task_id=task_id,
                expected_task=task,
            )
            return
    except asyncio.CancelledError:
        if not handoff_started:
            await _release_execution_reservation(queue, task)
        raise
    except Exception as exception:
        coerced = coerce_to_soai_error(exception, operation=OPERATION)
        log_exception(
            logger,
            coerced,
            message="Failed to admit pre-created inference task.",
            operation=OPERATION,
            details={"task_id": task_id},
        )
        if not handoff_started:
            await _release_execution_reservation(queue, task)
        raise
    refreshed = await registry.get(task.task_id, force_refresh=True)
    if refreshed is not None:
        await registry.update_task_cache(refreshed)


async def _release_execution_reservation(queue: QueueServiceView, task: Task) -> None:
    await cancellation_cleanup(change_execution_reservation(queue, task, None))
