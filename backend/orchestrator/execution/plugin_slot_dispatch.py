"""SoAI - Plugin slot inference dispatch and requeue handling [backend/orchestrator/execution/plugin_slot_dispatch.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from core.config.numeric import coerce_positive_float
from core.errors.error_types import ErrorType
from core.errors.exceptions import ModelOutputContractError, ValidationError
from core.errors.public_projection import project_public_error
from core.events.publication_errors import PublicationDeadlineExceededError
from core.events.types_models_requests import (
    EmbeddingRequestReceived,
    InferenceRequestReceived,
)
from core.logging.protocols import TraceLogger
from core.metrics.protocols import MetricsManagerProtocol
from core.models.provider_backing import is_provider_backed_model
from core.openai.request_features import (
    coerce_stream_requested,
    extract_usage_reporting_requested,
    prepare_buffered_chat_request,
)
from core.openai.request_requirement_failures import (
    build_openai_request_requirement_failure_message,
    classify_openai_request_requirement_mismatch,
)
from core.plugins.protocols_instance import PluginInstanceProtocol
from core.state.protocols import StateAggregatorProtocol
from core.state.provider_backed_availability import PROVIDER_BACKED_IGNORED_PLUGIN_STATES
from core.state.state_names import ORCH_STATE_PROCESSING
from core.studio.execution_policy import resolve_task_image_execution
from core.tasks.execution_budget import ExecutionBudget, ExecutionLimit, resolve_execution_limit
from core.tasks.orchestration_authority import is_current_translation_invocation
from core.tasks.protocols import TaskFinalizerTrackerProtocol, TaskRegistryProtocol
from core.tasks.streaming_prefill_timeout import resolve_streaming_first_chunk_timeout
from core.tasks.task import Task
from core.tasks.type_catalog import TASK_TYPE_TEXT_TO_SPEECH, TASK_TYPE_TEXT_TRANSLATION
from core.timing.constants import INTERACTIVE_TIMEOUT_SEC
from orchestrator.execution.demand_backend_start import start_demand_backend_for_inference
from orchestrator.execution.execution_phase_timeouts import (
    ExecutionPhase,
    await_within_execution_budget,
)
from orchestrator.execution.image_invocation_dependencies import ImageInvocationDependencies
from orchestrator.execution.internal_protocols import (
    ActiveInferenceRegistryProtocol,
    InferencePayloadPreparerProtocol,
    InvocationAdmissionCallable,
    OutcomeManagerProtocol,
    ResultProcessorProtocol,
)
from orchestrator.execution.invocation_outcome import DeferredExecutionFailure, RoutingRejection
from orchestrator.execution.plugin_slot_inference import (
    execute_plugin_inference_request,
)
from orchestrator.execution.qualified_image_invocation import execute_qualified_image_request
from orchestrator.execution.result_handlers import handle_unary_result
from orchestrator.execution.retry_policy import resolve_max_execution_attempts
from orchestrator.execution.translation_checkpoints import translation_dispatch_model_context
from orchestrator.execution.translation_dependencies import TranslationExecutionDependencies
from orchestrator.lifecycle.state_transition_publication import (
    publish_runtime_state_change_and_wait,
)
from orchestrator.lifecycle.task_tracking.model_context import build_model_context
from orchestrator.scheduling.model_eligibility_result import ModelEligibilityResult
from orchestrator.scheduling.plugin_warning_throttles import (
    format_suppressed_warning_suffix,
    get_plugin_warning_throttle,
)

if TYPE_CHECKING:
    from core.logging.rate_limited_logger import RateLimitedLogger
    from core.models.model_compatibility_choices import ModelCompatibilityChoiceCache
    from core.openai.chat_template_role_policy_resolver import (
        ChatTemplateRolePolicyResolver,
    )
    from core.openai.image_format_compatibility import ImageFormatCompatibilityResources
    from core.orchestrator.protocols_lifecycle import OrchestratorLifecyclePublisherProtocol
    from core.types.json import JSONDict, JSONValue
    from orchestrator.execution.invocation_outcome import InferenceExecutionOutcome
    from orchestrator.lifecycle.service_interfaces.internal_protocols import (
        OrchestratorLifecycleCoordinatorProtocol,
    )

__all__ = ("execute_task_within_plugin_slot",)


async def _ensure_processing_state_for_inference(
    *,
    publisher: OrchestratorLifecyclePublisherProtocol,
    state_aggregator: StateAggregatorProtocol,
    warning_throttles: dict[str, RateLimitedLogger],
    plugin_name: str,
    task_id: str,
    universal_id: JSONValue,
    provider_backed: bool,
    logger: TraceLogger,
) -> None:
    current_plugin_status = await state_aggregator.get_plugin_status(plugin_name)
    if provider_backed and current_plugin_status in PROVIDER_BACKED_IGNORED_PLUGIN_STATES:
        return
    if current_plugin_status == ORCH_STATE_PROCESSING:
        return
    try:
        await publish_runtime_state_change_and_wait(
            publisher=publisher,
            plugin_name=plugin_name,
            new_state=ORCH_STATE_PROCESSING,
            reason=f"Processing task {task_id}",
            details={"universal_id": universal_id},
        )
    except PublicationDeadlineExceededError:
        authoritative_status = await state_aggregator.get_plugin_status(plugin_name)
        if authoritative_status != ORCH_STATE_PROCESSING:
            raise
        warning_throttle = get_plugin_warning_throttle(
            warning_throttles,
            f"processing-publication:{plugin_name}",
            interval_seconds=INTERACTIVE_TIMEOUT_SEC,
        )
        should_emit, suppressed = warning_throttle.should_emit()
        if should_emit:
            logger.warning(
                "Continuing task %s on plugin '%s' after the PROCESSING publication receipt timed out; authoritative state is PROCESSING.%s",
                task_id,
                plugin_name,
                format_suppressed_warning_suffix(suppressed),
            )


def prepare_inference_payload(
    prepared_payload: JSONDict,
    *,
    request_timeout: float,
    raw_timeout: JSONValue,
    logger: TraceLogger,
) -> tuple[JSONDict, ExecutionLimit]:
    caller_timeout: float | None = None
    if (
        isinstance(raw_timeout, int | float)
        and (not isinstance(raw_timeout, bool))
        and float(raw_timeout) > 0
    ):
        caller_timeout = coerce_positive_float(
            raw_timeout,
            default=request_timeout,
            label="request.timeout",
            logger=logger,
        )
    normalized_payload = prepare_buffered_chat_request(prepared_payload)
    return (normalized_payload, resolve_execution_limit(request_timeout, caller_timeout))


async def execute_task_within_plugin_slot(
    admit_invocation: InvocationAdmissionCallable,
    task_registry: TaskRegistryProtocol,
    state_aggregator: StateAggregatorProtocol,
    active_inferences: ActiveInferenceRegistryProtocol,
    payload_preparer: InferencePayloadPreparerProtocol,
    results: ResultProcessorProtocol,
    outcomes: OutcomeManagerProtocol,
    metrics: MetricsManagerProtocol,
    role_policy_resolver: ChatTemplateRolePolicyResolver,
    output_token_cap_field_choices: ModelCompatibilityChoiceCache,
    *,
    endpoint_choices: ModelCompatibilityChoiceCache,
    image_format_compatibility: ImageFormatCompatibilityResources,
    image_invocation: ImageInvocationDependencies,
    translation: TranslationExecutionDependencies,
    lifecycle: OrchestratorLifecycleCoordinatorProtocol,
    finalizer_tracker: TaskFinalizerTrackerProtocol,
    requeue_inside_slot_warners: dict[str, RateLimitedLogger],
    admission_registered: bool,
    task: Task,
    plugin_instance: PluginInstanceProtocol,
    plugin_name: str,
    tracking_id: str,
    request_timeout: float,
    health_check_config: JSONDict,
    model_info: JSONDict,
    event: InferenceRequestReceived,
    logger: TraceLogger,
) -> tuple[Task, InferenceExecutionOutcome]:
    if not admission_registered:
        return (task, RoutingRejection(task, ModelEligibilityResult("on_cooldown")))
    await _ensure_processing_state_for_inference(
        publisher=lifecycle.publisher,
        state_aggregator=state_aggregator,
        warning_throttles=requeue_inside_slot_warners,
        plugin_name=plugin_name,
        task_id=task.task_id,
        universal_id=model_info.get("universal_id"),
        provider_backed=is_provider_backed_model(model_info),
        logger=logger,
    )
    await active_inferences.set_dispatch_time(tracking_id, time.monotonic())
    logger.trace(
        "Task %s acquired concurrency slot on plugin '%s'.",
        task.task_id,
        plugin_name,
    )
    model_context = build_model_context(task, model_info)
    if task.task_type == TASK_TYPE_TEXT_TRANSLATION:
        model_context = translation_dispatch_model_context(task, model_context)
    if resolve_task_image_execution(task) is not None:
        return await execute_qualified_image_request(
            image_invocation,
            task,
            plugin_instance,
            model_info,
            model_context,
            event,
            request_limit=resolve_execution_limit(request_timeout, None),
            health_check_config=health_check_config,
        )
    if isinstance(event, EmbeddingRequestReceived):
        rejection = await admit_invocation(task, plugin_instance, model_info)
        if rejection is not None:
            return (task, rejection)
        embedding_result = await await_within_execution_budget(
            plugin_instance.handle_embedding_request(
                event.payload,
                event.context,
                model_context,
            ),
            budget=ExecutionBudget.start(resolve_execution_limit(request_timeout, None)),
            phase=ExecutionPhase.RESPONSE,
            task_registry=task_registry,
            task=task,
        )
        unary_result = handle_unary_result(
            results,
            task,
            model_info,
            embedding_result,
            plugin_name=plugin_name,
        )
        await outcomes.succeed_task(task, result=unary_result)
        return (task, True)
    try:
        prepared_payload = await payload_preparer.prepare_inference_payload_for_plugin(
            task,
            plugin_name,
            model_info,
        )
    except ValidationError as exception:
        mismatch = classify_openai_request_requirement_mismatch(
            message=str(exception),
            details=exception.details,
        )
        await outcomes.fail_task(
            task,
            (
                build_openai_request_requirement_failure_message(mismatch)
                if mismatch is not None
                else str(exception)
            ),
            allow_failover=False,
            error_type=ErrorType.INVALID_REQUEST,
        )
        return (task, False)
    raw_timeout = event.payload.get("timeout")
    prepared_payload, request_limit = prepare_inference_payload(
        prepared_payload,
        request_timeout=request_timeout,
        raw_timeout=raw_timeout,
        logger=logger,
    )
    requested_stream = coerce_stream_requested(
        event.payload,
        logger=logger,
        operation="orchestrator.execution.engine.coerce_payload_bool",
        default=False,
    )
    first_chunk_limit = resolve_streaming_first_chunk_timeout(
        task=task,
        health_check_config=health_check_config,
    )
    delivery_to_user = requested_stream or task.task_type == TASK_TYPE_TEXT_TO_SPEECH
    if plugin_instance.STARTS_BACKEND_ON_DEMAND is True:
        rejection = await admit_invocation(task, plugin_instance, model_info)
        if rejection is not None:
            return task, rejection
        task, ready = await start_demand_backend_for_inference(
            task=task,
            plugin=plugin_instance,
            task_registry=task_registry,
            active_inferences=active_inferences,
            request_limit=request_limit,
            health_check_config=health_check_config,
        )
        if not ready:
            return task, False
    try:
        return await execute_plugin_inference_request(
            results,
            admit_invocation,
            outcomes,
            metrics=metrics,
            task_registry=task_registry,
            finalizer_tracker=finalizer_tracker,
            task=task,
            plugin_instance=plugin_instance,
            prepared_payload=prepared_payload,
            model_context=model_context,
            request_limit=request_limit,
            first_chunk_limit=first_chunk_limit,
            event=event,
            logger=logger,
            delivery_to_user=delivery_to_user,
            requested_stream=requested_stream,
            max_execution_retries=resolve_max_execution_attempts(),
            model_info=model_info,
            usage_reporting_requested=extract_usage_reporting_requested(event.payload),
            plugin_name=plugin_name,
            role_policy_resolver=role_policy_resolver,
            translation=translation,
            output_token_cap_field_choices=output_token_cap_field_choices,
            endpoint_choices=endpoint_choices,
            image_format_compatibility=image_format_compatibility,
            health_check_config=health_check_config,
            active_inferences=active_inferences,
        )
    except ModelOutputContractError as exception:
        public_error = project_public_error(exception)
        if task.task_type == TASK_TYPE_TEXT_TRANSLATION:
            current = await task_registry.get(task.task_id, force_refresh=True)
            if current is not None and is_current_translation_invocation(task, current):
                task = current
            return task, DeferredExecutionFailure(
                task,
                exception.message,
                allow_failover=False,
                error_type=ErrorType.MODEL_OUTPUT_CONTRACT,
                public_error=public_error,
            )
        await outcomes.fail_task(
            task,
            exception.message,
            allow_failover=False,
            error_type=ErrorType.MODEL_OUTPUT_CONTRACT,
            public_error=public_error,
        )
        return (task, False)
