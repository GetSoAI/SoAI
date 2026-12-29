"""SoAI - Plugin slot inference execution [backend/orchestrator/execution/plugin_slot_inference.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import time
from collections.abc import AsyncIterable, AsyncIterator
from contextlib import AsyncExitStack
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.async_iterators import close_async_iterator_if_supported
from core.concurrency.cancellation import CancellationToken
from core.errors.exceptions import StateError
from core.events.types_models_requests import InferenceRequestReceived
from core.logging.protocols import TraceLogger
from core.metrics.protocols import MetricsManagerProtocol
from core.models.model_compatibility_choices import ModelCompatibilityChoiceCache
from core.models.model_context import ModelContext
from core.openai.chat_template_role_policy_resolver import ChatTemplateRolePolicyResolver
from core.openai.endpoint_request_contracts import resolve_openai_request_endpoint
from core.openai.image_format_attempts import ImageFormatAttempts
from core.openai.image_format_compatibility import ImageFormatCompatibilityResources
from core.openai.text_generation_endpoint import TextGenerationEndpointAttempts
from core.plugins.protocols_instance import PluginInstanceProtocol
from core.tasks.execution_budget import ExecutionLimit
from core.tasks.protocols import TaskFinalizerTrackerProtocol, TaskRegistryProtocol
from core.tasks.task import Task
from core.tasks.type_catalog import TASK_TYPE_TEXT_TRANSLATION
from core.types.json import JSONDict
from orchestrator.execution.execution_budget_admission import admit_inference_execution_budget
from orchestrator.execution.execution_phase_timeouts import (
    ExecutionPhase,
    await_within_execution_budget,
    execution_phase_timeout_error,
)
from orchestrator.execution.inference_attempt_failure import (
    INFERENCE_ATTEMPT_EXCEPTIONS,
    InferenceAttemptContext,
    InferenceAttemptFailureAction,
    InferenceAttemptPhase,
    OutputTokenCapFieldAttempts,
    resolve_inference_attempt_failure_action,
)
from orchestrator.execution.internal_protocols import (
    ActiveInferenceRegistryProtocol,
    InvocationAdmissionCallable,
    OutcomeManagerProtocol,
    ResultProcessorProtocol,
)
from orchestrator.execution.plugin_slot_streaming import (
    buffer_stream_within_execution_budget,
    prefetch_stream_within_execution_budget,
    yield_prefetched_then_iterate,
)
from orchestrator.execution.result_handlers import (
    complete_streaming_inference,
    handle_streaming_result,
    handle_unary_result,
)
from orchestrator.execution.translation_checkpoints import authorize_translation_invocation
from orchestrator.execution.translation_dependencies import TranslationExecutionDependencies
from orchestrator.execution.translation_results import (
    capture_endpoint_rejection,
    capture_reasoning_rejection,
    capture_translation_output,
)

if TYPE_CHECKING:
    from core.streaming.stream_chunk import StreamChunk
    from orchestrator.execution.invocation_outcome import InferenceExecutionOutcome

__all__ = ("execute_plugin_inference_request",)


async def execute_plugin_inference_request(
    results: ResultProcessorProtocol,
    admit_invocation: InvocationAdmissionCallable,
    outcomes: OutcomeManagerProtocol,
    *,
    metrics: MetricsManagerProtocol,
    task_registry: TaskRegistryProtocol,
    finalizer_tracker: TaskFinalizerTrackerProtocol,
    task: Task,
    plugin_instance: PluginInstanceProtocol,
    prepared_payload: JSONDict,
    model_info: JSONDict,
    plugin_name: str,
    model_context: ModelContext,
    request_limit: ExecutionLimit,
    first_chunk_limit: ExecutionLimit,
    event: InferenceRequestReceived,
    logger: TraceLogger,
    delivery_to_user: bool,
    requested_stream: bool,
    max_execution_retries: int,
    usage_reporting_requested: bool,
    role_policy_resolver: ChatTemplateRolePolicyResolver,
    output_token_cap_field_choices: ModelCompatibilityChoiceCache,
    endpoint_choices: ModelCompatibilityChoiceCache,
    image_format_compatibility: ImageFormatCompatibilityResources,
    translation: TranslationExecutionDependencies,
    active_inferences: ActiveInferenceRegistryProtocol,
    health_check_config: JSONDict | None = None,
) -> tuple[Task, InferenceExecutionOutcome]:
    task, execution_budget = await admit_inference_execution_budget(
        task_registry=task_registry,
        active_inferences=active_inferences,
        task=task,
        limit=first_chunk_limit if requested_stream else request_limit,
        health_check_config=health_check_config,
    )
    if execution_budget is None:
        return (task, False)
    execution_deadline = execution_budget.deadline
    request_phase = ExecutionPhase.INITIAL_RESPONSE if requested_stream else ExecutionPhase.RESPONSE
    prefetched_result: tuple[AsyncIterator[StreamChunk], str | None] | None = None
    last_attempt_exception: Exception | None = None
    translation_request = task.task_type == TASK_TYPE_TEXT_TRANSLATION
    candidate_payloads = await role_policy_resolver.build_candidate_payloads(
        prepared_payload,
        model_context,
    )
    output_token_cap_fields = await OutputTokenCapFieldAttempts.start(
        output_token_cap_field_choices,
        model_context,
    )
    endpoint_attempts = await TextGenerationEndpointAttempts.start(
        endpoint_choices, model_context, model_info, task
    )
    image_formats = await ImageFormatAttempts.start(
        image_format_compatibility,
        model_context,
        prepared_payload,
        tuple(event.context.vision_image_policies),
        deadline=execution_deadline,
        cancellation=CancellationToken(task.cancellation_id, owner="image-format-adaptation"),
        encoded_allowances=tuple(event.context.vision_encoded_allowances),
    )
    try:
        failure_context = InferenceAttemptContext(
            metrics=metrics,
            task_registry=task_registry,
            task=task,
            plugin_name=plugin_name,
            logger=logger,
            model_context=model_context,
            role_policy_resolver=role_policy_resolver,
            output_token_cap_fields=output_token_cap_fields,
            endpoint_attempts=endpoint_attempts,
            image_format_attempts=image_formats,
        )
        attempt = 1
        for candidate_index, candidate in enumerate(candidate_payloads):
            role_policy = candidate.policy
            candidate_payload = candidate.payload
            has_next_candidate = candidate_index + 1 < len(candidate_payloads)
            resolve_failure_action = partial(
                resolve_inference_attempt_failure_action,
                context=failure_context,
                role_policy=role_policy,
                has_next_candidate=has_next_candidate,
                candidate_payload=candidate_payload,
            )
            while attempt <= max_execution_retries:
                current_task = await task_registry.get(task.task_id)
                if current_task is None or current_task.status.is_terminal():
                    return (current_task or task, False)
                if execution_deadline.remaining_seconds() <= 0:
                    raise execution_phase_timeout_error(
                        execution_budget,
                        request_phase,
                        wait_started_monotonic=time.monotonic(),
                        limit_seconds=0.0,
                    ) from last_attempt_exception
                attempt_payload, attempt_model_context = failure_context.prepare_attempt(
                    candidate_payload, model_info
                )
                endpoint = resolve_openai_request_endpoint(
                    attempt_payload, responses_bridge=endpoint_attempts.uses_responses_bridge
                ).value
                attempt_payload = await image_formats.apply(attempt_payload, endpoint=endpoint)
                rejection = await admit_invocation(task, plugin_instance, model_info)
                if rejection is not None:
                    return (task, rejection)
                if translation_request:
                    task = await authorize_translation_invocation(
                        translation,
                        task,
                        payload=attempt_payload,
                        context=model_context,
                        dispatch_context=attempt_model_context,
                        role_policy=role_policy,
                        responses=endpoint_attempts.uses_responses_bridge,
                    )
                started_at = time.monotonic()
                try:
                    result = await await_within_execution_budget(
                        plugin_instance.handle_request(
                            attempt_payload,
                            event.context,
                            attempt_model_context,
                        ),
                        budget=execution_budget,
                        phase=request_phase,
                        task_registry=task_registry,
                        task=task,
                    )
                    if translation_request:
                        captured = await capture_translation_output(
                            translation,
                            results,
                            task,
                            model_info,
                            result,
                            endpoint_attempts,
                            plugin_name=plugin_name,
                            role_policy=role_policy,
                            started_at=started_at,
                        )
                        return captured.task, captured
                    if isinstance(result, dict):
                        result = endpoint_attempts.project_result(result)
                        result = handle_unary_result(
                            results,
                            task,
                            model_info,
                            result,
                            plugin_name=plugin_name,
                        )
                except INFERENCE_ATTEMPT_EXCEPTIONS as exception:
                    last_attempt_exception = exception
                    if (
                        translation_request
                        and candidate_payload.get("reasoning_effort") is not None
                    ):
                        reasoning_rejection = await capture_reasoning_rejection(
                            translation, task, endpoint_attempts, exception
                        )
                        if reasoning_rejection is not None:
                            return reasoning_rejection.task, reasoning_rejection
                    action = await resolve_failure_action(
                        exception,
                        phase=InferenceAttemptPhase.REQUEST,
                        attempt=attempt,
                        remaining_seconds=execution_deadline.remaining_seconds(),
                    )
                    if translation_request:
                        outcome = await capture_endpoint_rejection(
                            translation, task, endpoint_attempts
                        )
                        return outcome.task, outcome
                    if action is InferenceAttemptFailureAction.NEXT_ROLE_POLICY:
                        break
                    if action is InferenceAttemptFailureAction.RETRY:
                        attempt += 1
                    continue
                if isinstance(result, AsyncIterable):
                    result = endpoint_attempts.project_stream(result)
                    if not delivery_to_user:
                        try:
                            result = await buffer_stream_within_execution_budget(
                                results,
                                task,
                                model_info,
                                result,
                                plugin_name=plugin_name,
                                budget=execution_budget,
                                task_registry=task_registry,
                            )
                        except INFERENCE_ATTEMPT_EXCEPTIONS as exception:
                            last_attempt_exception = exception
                            action = await resolve_failure_action(
                                exception,
                                phase=InferenceAttemptPhase.BUFFERED_STREAM,
                                attempt=attempt,
                                remaining_seconds=execution_deadline.remaining_seconds(),
                            )
                            if action is InferenceAttemptFailureAction.NEXT_ROLE_POLICY:
                                break
                            if action is InferenceAttemptFailureAction.RETRY:
                                attempt += 1
                            continue
                    else:
                        try:
                            first_item, iterator = await prefetch_stream_within_execution_budget(
                                result,
                                budget=execution_budget,
                                limit=first_chunk_limit,
                                task_registry=task_registry,
                                task=task,
                            )
                        except INFERENCE_ATTEMPT_EXCEPTIONS as exception:
                            last_attempt_exception = exception
                            action = await resolve_failure_action(
                                exception,
                                phase=InferenceAttemptPhase.STREAM_PREFETCH,
                                attempt=attempt,
                                remaining_seconds=execution_deadline.remaining_seconds(),
                            )
                            if action is InferenceAttemptFailureAction.NEXT_ROLE_POLICY:
                                break
                            if action is InferenceAttemptFailureAction.RETRY:
                                attempt += 1
                            continue
                        prefetched_result = (
                            yield_prefetched_then_iterate(
                                first_item, iterator, finalizer_tracker=finalizer_tracker
                            ),
                            role_policy if candidate.cacheable else None,
                        )
                        break
                if not isinstance(result, dict):
                    raise StateError("Plugin returned an unsupported inference result type.")
                await failure_context.record_success(role_policy if candidate.cacheable else None)
                await outcomes.succeed_task(task, result=endpoint_attempts.finalize_result(result))
                return (task, True)
            if prefetched_result is not None:
                break
        if prefetched_result is None:
            if last_attempt_exception is not None:
                raise last_attempt_exception
            raise StateError("Execution retry loop exited unexpectedly.")
        replayable_stream, stream_role_policy = prefetched_result
        async with AsyncExitStack() as replay_cleanup:
            replay_cleanup.push_async_callback(close_async_iterator_if_supported, replayable_stream)
            streaming_completion = await handle_streaming_result(
                results,
                task,
                model_info,
                replayable_stream,
                endpoint_attempts=endpoint_attempts,
                source_payload=prepared_payload,
                usage_reporting_requested=usage_reporting_requested,
                plugin_name=plugin_name,
                replay_cleanup=replay_cleanup,
            )
            current_task = await task_registry.get(task.task_id)
            if current_task is not None and current_task.status.is_terminal():
                return (current_task, False)
            await failure_context.record_success(stream_role_policy)
            await complete_streaming_inference(
                outcomes, task, streaming_completion, endpoint_attempts
            )
            return (task, True)
    finally:
        image_formats.close()
