"""SoAI - Translation result validation and durable capture [backend/orchestrator/execution/translation_results.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import time
from collections.abc import AsyncIterable
from typing import TYPE_CHECKING, Literal

from core.errors.exceptions import SoAIError, StateError, ValidationError
from core.errors.public_projection import project_public_error
from core.openai.reasoning_effort_sanitization import read_supported_reasoning_levels
from core.openai.stream_transcript.completion_evidence import (
    ObservedCompletion,
    observe_unary_responses_completion,
)
from core.openai.text_generation_endpoint import (
    TextGenerationEndpointAttempts,
)
from core.serialization.bounded_json import require_bounded_json_value
from core.streaming.bounded_stream import bounded_byte_stream
from core.tasks.task import Task
from core.timing.epoch import epoch_ms
from core.translation.admission import TRANSLATION_MANIFEST_KEY
from core.translation.checkpoint import MAX_TRANSPORT_CALLS, TranslationCaptureType
from core.translation.contracts import MAX_RAW_RESPONSE_BYTES
from core.translation.execution_contract import select_translation_batch
from core.translation.manifest import TranslationManifest
from core.translation.provenance import TranslationInvocationProvenance
from core.translation.segments import TranslationBatchResult
from core.types.json import JSONDict
from core.validation.integers import is_non_negative_strict_int
from orchestrator.execution.inference_attempt_failure import rejected_reasoning_effort
from orchestrator.execution.internal_protocols import ResultProcessorProtocol
from orchestrator.execution.invocation_outcome import TranslationInvocationResult
from orchestrator.execution.translation_checkpoints import persist_translation_checkpoint
from orchestrator.execution.translation_dependencies import TranslationExecutionDependencies

if TYPE_CHECKING:
    from core.streaming.stream_chunk import StreamChunk

__all__ = (
    "capture_endpoint_rejection",
    "capture_reasoning_rejection",
    "capture_translation_output",
)


async def capture_reasoning_rejection(
    deps: TranslationExecutionDependencies,
    task: Task,
    endpoints: TextGenerationEndpointAttempts,
    exception: Exception,
) -> TranslationInvocationResult | None:
    if not isinstance(exception, SoAIError) or not rejected_reasoning_effort(endpoints, exception):
        return None
    checkpoint = task.require_orchestration_context().translation_checkpoint
    if checkpoint is None:
        raise StateError("Translation reasoning rejection lost its invocation checkpoint.")
    if checkpoint.omit_reasoning_effort or checkpoint.calls >= MAX_TRANSPORT_CALLS:
        return None
    captured = checkpoint.capture_result(
        TranslationCaptureType.REASONING_PARAMETER_REJECTED,
        TranslationBatchResult((), ()),
        epoch_ms(),
    )
    task = await persist_translation_checkpoint(deps, task, captured)
    return TranslationInvocationResult(task, project_public_error(exception).message)


async def capture_endpoint_rejection(
    deps: TranslationExecutionDependencies, task: Task, endpoints: TextGenerationEndpointAttempts
) -> TranslationInvocationResult:
    checkpoint = task.require_orchestration_context().translation_checkpoint
    if checkpoint is None or endpoints.accepted or endpoints.endpoint != "chat_completions":
        raise StateError("Translation compatibility rejection lost its invocation authority.")
    captured = checkpoint.capture_result(
        TranslationCaptureType.NOT_EXECUTED, TranslationBatchResult((), ()), epoch_ms()
    )
    task = await persist_translation_checkpoint(deps, task, captured)
    await endpoints.choices.remember(endpoints.model_context, "chat_completions")
    return TranslationInvocationResult(
        task,
        "The provider rejected the Responses endpoint and translation exhausted its compatibility attempts. Review the provider settings before submitting again.",
    )


async def capture_translation_output(
    deps: TranslationExecutionDependencies,
    results: ResultProcessorProtocol,
    task: Task,
    model_info: JSONDict,
    result: JSONDict | AsyncIterable[StreamChunk],
    endpoints: TextGenerationEndpointAttempts,
    *,
    plugin_name: str,
    role_policy: str,
    started_at: float,
) -> TranslationInvocationResult:
    context = task.require_orchestration_context()
    checkpoint = context.translation_checkpoint
    if checkpoint is None:
        raise StateError("Translation completion lost its invocation checkpoint.")
    manifest = TranslationManifest.from_dict(task.metadata.get(TRANSLATION_MANIFEST_KEY))
    if isinstance(result, dict):
        require_bounded_json_value(
            result,
            maximum_bytes=MAX_RAW_RESPONSE_BYTES,
            public_message="The translator returned an oversized or invalid JSON response. Split the source or select another model, then retry.",
        )
        projected = endpoints.project_result(result)
        observed = await results.collect_translation_output(
            task,
            model_info,
            projected,
            plugin_name=plugin_name,
            native_response=endpoints.native_response,
        )
    else:
        projected_stream = endpoints.project_stream(
            bounded_byte_stream(result, maximum_bytes=MAX_RAW_RESPONSE_BYTES)
        )
        observed = await results.collect_translation_output(
            task, model_info, projected_stream, plugin_name=plugin_name
        )
        if endpoints.native_response is not None:
            evidence, text = observe_unary_responses_completion(endpoints.native_response)
            observed = ObservedCompletion(evidence, text, observed.payload)
    capture = TranslationCaptureType.INCOMPLETE
    validated = TranslationBatchResult((), ())
    message = "The translator did not return a complete, supported text response. Review the model settings and try again."
    if observed.evidence.finish_reason == "length":
        message = "The translator reached its output token limit before completing the response. Split the source or select another translation model."
    if observed.evidence.settled_empty or (
        observed.evidence.is_normal and not observed.text.strip()
    ):
        capture = TranslationCaptureType.INVALID_ENVELOPE
        message = "The translator completed without visible translation JSON. Select another translation model or review its reasoning settings."
    elif observed.evidence.is_normal:
        try:
            validated = await deps.preparation.validate_output(
                manifest, select_translation_batch(manifest, checkpoint), observed.text
            )
        except ValidationError:
            capture = TranslationCaptureType.INVALID_ENVELOPE
            message = "The translator returned invalid translation JSON. Use another translation model or adjust its settings."
        else:
            capture = (
                TranslationCaptureType.INVALID_SEGMENT
                if validated.failed_ids
                else TranslationCaptureType.VALIDATED
            )
            message = (
                validated.failure_message
                or "The translator returned text that violated the translation requirements. Review failed segments or select another translation model."
            )
    mode: Literal["off", "on", "unknown"] = "on" if checkpoint.repair_requested else "off"
    effort = manifest.reasoning_on if checkpoint.repair_requested else manifest.reasoning_off
    if not manifest.native_thinking_toggle and (
        checkpoint.omit_reasoning_effort
        or effort is None
        or read_supported_reasoning_levels(model_info) is None
    ):
        mode = "unknown"
    usage = observed.payload.get("usage")
    prompt_tokens = usage.get("prompt_tokens") if isinstance(usage, dict) else None
    completion_tokens = usage.get("completion_tokens") if isinstance(usage, dict) else None
    provenance = TranslationInvocationProvenance(
        checkpoint.batch_index,
        mode,
        role_policy,
        observed.evidence.finish_reason,
        prompt_tokens if is_non_negative_strict_int(prompt_tokens) else None,
        completion_tokens if is_non_negative_strict_int(completion_tokens) else None,
        max(0, round((time.monotonic() - started_at) * 1000)),
    )
    updated = checkpoint.capture_result(capture, validated, epoch_ms(), provenance)
    task = await persist_translation_checkpoint(deps, task, updated)
    results.handle_unary_result(
        task,
        model_info,
        observed.payload,
        plugin_name=plugin_name,
        record_completion_delivery=False,
    )
    return TranslationInvocationResult(
        task, None if capture is TranslationCaptureType.VALIDATED else message
    )
