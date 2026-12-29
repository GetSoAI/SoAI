"""SoAI - Execution result handling helpers [backend/orchestrator/execution/result_handlers.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import AsyncIterable
from dataclasses import replace
from functools import partial
from typing import TYPE_CHECKING

import httpx2

from core.errors.exceptions import (
    ApiError,
    ConfigurationError,
    IpcRemoteRequestError,
    ModelOutputContractError,
    SecurityError,
    SoAITimeoutError,
    ValidationError,
)
from core.errors.external_service_exception import ExternalServiceError
from core.errors.http_recoverable import HTTP_RECOVERABLE_EXCEPTIONS
from core.openai.openai_sse_error_escalation import OpenAIStreamError
from core.tasks.type_catalog import TASK_TYPE_TEXT_TO_SPEECH
from orchestrator.execution.result_processing_error import ResultProcessingError
from orchestrator.execution.streaming import InvalidStreamingChunk
from orchestrator.execution.streaming_completion import (
    StreamingCompletion,
    coerce_streaming_completion,
)

if TYPE_CHECKING:
    from contextlib import AsyncExitStack

    from core.openai.text_generation_endpoint import TextGenerationEndpointAttempts
    from core.streaming.stream_chunk import StreamChunk
    from core.tasks.task import Task
    from core.types.json import JSONDict
    from orchestrator.execution.internal_protocols import (
        OutcomeManagerProtocol,
        ResultProcessorProtocol,
    )

__all__ = (
    "buffer_stream_to_result",
    "handle_streaming_result",
    "handle_unary_result",
    "complete_streaming_inference",
)

_RESULT_EXCEPTION_PASSTHROUGH_TYPES: tuple[type[BaseException], ...] = (
    httpx2.HTTPError,
    ApiError,
    ExternalServiceError,
    IpcRemoteRequestError,
    ModelOutputContractError,
    SecurityError,
    SoAITimeoutError,
    ValidationError,
    ConfigurationError,
    InvalidStreamingChunk,
)
_STREAM_RESULT_EXCEPTIONS: tuple[type[Exception], ...] = (
    OpenAIStreamError,
    *HTTP_RECOVERABLE_EXCEPTIONS,
)


def _should_passthrough_result_exception(exception: BaseException) -> bool:
    return isinstance(exception, _RESULT_EXCEPTION_PASSTHROUGH_TYPES)


def handle_unary_result(
    results: ResultProcessorProtocol,
    task: Task,
    model_info: JSONDict,
    result_payload: JSONDict,
    *,
    plugin_name: str = "",
) -> JSONDict:
    try:
        return results.handle_unary_result(
            task,
            model_info,
            result_payload,
            plugin_name=plugin_name,
        )
    except HTTP_RECOVERABLE_EXCEPTIONS as exception:
        if _should_passthrough_result_exception(exception):
            raise
        raise ResultProcessingError(
            f"Failed to process unary result: {exception}",
            cause=exception,
            operation="orchestrator.result_processing.unary",
            details={"task_id": task.task_id},
        ) from exception


async def handle_streaming_result(
    results: ResultProcessorProtocol,
    task: Task,
    model_info: JSONDict,
    result: AsyncIterable[StreamChunk],
    *,
    endpoint_attempts: TextGenerationEndpointAttempts,
    source_payload: JSONDict,
    usage_reporting_requested: bool,
    plugin_name: str = "",
    replay_cleanup: AsyncExitStack | None = None,
) -> StreamingCompletion | JSONDict | None:
    process_result = results.handle_streaming_result
    if task.task_type == TASK_TYPE_TEXT_TO_SPEECH:
        process_result = partial(process_result, replay_cleanup=replay_cleanup)
    try:
        return await process_result(
            task,
            model_info,
            result,
            usage_reporting_requested=usage_reporting_requested,
            plugin_name=plugin_name,
        )
    except _STREAM_RESULT_EXCEPTIONS as exception:
        failure = (
            exception
            if _should_passthrough_result_exception(exception)
            else ResultProcessingError(
                f"Failed to process streaming result: {exception}",
                cause=exception,
                operation="orchestrator.result_processing.streaming",
                details={"task_id": task.task_id},
            )
        )
        if endpoint_attempts.accepted:
            failure = endpoint_attempts.project_failure(failure, source_payload=source_payload)
        if failure is not exception:
            raise failure from exception
        raise


async def buffer_stream_to_result(
    results: ResultProcessorProtocol,
    task: Task,
    model_info: JSONDict,
    result: AsyncIterable[StreamChunk],
    *,
    plugin_name: str = "",
) -> JSONDict:
    try:
        return await results.buffer_stream_to_result(
            task,
            model_info,
            result,
            plugin_name=plugin_name,
        )
    except HTTP_RECOVERABLE_EXCEPTIONS as exception:
        if _should_passthrough_result_exception(exception):
            raise
        raise ResultProcessingError(
            f"Failed to buffer stream result: {exception}",
            cause=exception,
            operation="orchestrator.result_processing.buffer",
            details={"task_id": task.task_id},
        ) from exception


async def complete_streaming_inference(
    outcomes: OutcomeManagerProtocol,
    task: Task,
    completion: StreamingCompletion | JSONDict | None,
    endpoints: TextGenerationEndpointAttempts,
) -> None:
    normalized = coerce_streaming_completion(completion)
    if normalized.final_result is not None:
        normalized = replace(
            normalized, final_result=endpoints.finalize_result(normalized.final_result)
        )
    await outcomes.succeed_task(task, is_streaming=True, streaming_completion=normalized)
