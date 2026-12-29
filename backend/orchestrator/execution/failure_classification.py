"""SoAI - Execution failure classification for task outcomes [backend/orchestrator/execution/failure_classification.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import replace

import httpx2

from core.errors.backend_lifecycle import IpcCancellationCleanupError
from core.errors.error_types import ErrorType
from core.errors.exceptions import (
    ApiError,
    ConfigurationError,
    InsufficientDiskSpaceError,
    IpcRemoteRequestError,
    ModelOutputContractError,
    PayloadTooLargeError,
    SoAIError,
    SoAITimeoutError,
    ValidationError,
)
from core.errors.external_service_exception import ExternalServiceError
from core.errors.memory_exhaustion import resolve_memory_exhaustion_message
from core.errors.public_projection import project_public_error, project_specific_public_error
from core.events.publication_errors import PublicationDeadlineExceededError
from core.ipc.remote_error_metadata import REMOTE_ERROR_CODE_KEY
from core.openai.chat_template_role_policy_resolver import is_chat_template_role_policy_rejection
from core.openai.context_overflow_validation import extract_context_overflow_validation
from core.openai.provider_transport import has_upstream_provider_marker
from core.studio.image_outcome_classification import ImageOutcomeFailure
from orchestrator.execution.execution_phase_timeouts import (
    ExecutionPhaseTimeoutError,
    build_execution_phase_timeout_failure,
)
from orchestrator.execution.failure_classification_models import ExecutionFailureDetails
from orchestrator.execution.http_status_failure_classification import (
    build_chat_template_role_rejection_execution_failure,
    classify_http_error_execution_failure,
    classify_http_status_execution_failure,
)
from orchestrator.execution.requirement_failure_classification import (
    classify_configuration_execution_failure,
    classify_image_tokenizer_execution_failure,
    classify_requirement_execution_failure,
    classify_validation_execution_failure,
)
from orchestrator.execution.result_processing_error import ResultProcessingError
from orchestrator.execution.streaming import (
    ChunkDeliveryTimeoutError,
    InvalidStreamingChunk,
    StreamingIdleTimeoutError,
    StreamingSourceTimeoutError,
)
from orchestrator.execution.upstream_failure_classification import (
    build_model_output_contract_failure_details,
    build_upstream_provider_failure_details,
)

__all__ = (
    "ExecutionFailureDetails",
    "classify_execution_failure",
    "resolve_remote_error_code",
)


def resolve_remote_error_code(exception: IpcRemoteRequestError) -> str | None:
    details = exception.details
    if not isinstance(details, dict):
        return None
    code_value = details.get(REMOTE_ERROR_CODE_KEY)
    if not isinstance(code_value, str):
        return None
    normalized_code = code_value.strip()
    return normalized_code or None


def _is_remote_model_output_contract_error(exception: IpcRemoteRequestError) -> bool:
    remote_error_code = resolve_remote_error_code(exception)
    return remote_error_code == ErrorType.MODEL_OUTPUT_CONTRACT.value


def _is_remote_invalid_request_error(exception: IpcRemoteRequestError) -> bool:
    remote_error_code = resolve_remote_error_code(exception)
    return remote_error_code == ErrorType.INVALID_REQUEST.value


def _classify_memory_exhaustion_failure(
    task_id: str,
    exception: SoAIError,
) -> ExecutionFailureDetails | None:
    code = (
        resolve_remote_error_code(exception)
        if isinstance(exception, IpcRemoteRequestError)
        else exception.code
    )
    message = resolve_memory_exhaustion_message(code)
    if message is None:
        return None
    error_type = ErrorType(code)
    public_error = project_public_error(exception) if exception.public_message is not None else None
    resource = "accelerator" if error_type is ErrorType.ACCELERATOR_MEMORY_EXHAUSTED else "system"
    return ExecutionFailureDetails(
        user_message=public_error.message if public_error is not None else message,
        state_reason=f"Task {task_id} failed: {resource} memory exhausted",
        log_stack=False,
        error_type=error_type,
        affects_plugin_health=False,
        allow_failover=True,
        public_error=public_error,
    )


def classify_execution_failure(
    task_id: str,
    exception: Exception,
    request_timeout: float,
) -> ExecutionFailureDetails:
    root_exception: Exception = exception
    if isinstance(exception, SoAIError) and (exception.__class__ is SoAIError):
        cause_exception = exception.cause
        if isinstance(cause_exception, Exception):
            root_exception = cause_exception
    if isinstance(root_exception, PayloadTooLargeError | InsufficientDiskSpaceError):
        public_error = project_public_error(root_exception)
        storage_full = isinstance(root_exception, InsufficientDiskSpaceError)
        return ExecutionFailureDetails(
            user_message=public_error.message,
            state_reason=f"Task {task_id} failed: {public_error.code}",
            log_stack=False,
            error_type=ErrorType.SERVICE_UNAVAILABLE if storage_full else ErrorType.INVALID_REQUEST,
            affects_plugin_health=False,
            allow_failover=False,
            public_error=public_error,
        )
    if isinstance(root_exception, ChunkDeliveryTimeoutError):
        public_error = project_public_error(root_exception)
        return ExecutionFailureDetails(
            user_message=public_error.message,
            state_reason=f"Task {task_id} failed: chunk delivery backpressure",
            log_stack=False,
            error_type=ErrorType.TIMEOUT_ERROR,
            affects_plugin_health=False,
            allow_failover=False,
            public_error=public_error,
        )
    if isinstance(root_exception, StreamingIdleTimeoutError | StreamingSourceTimeoutError):
        idle = isinstance(root_exception, StreamingIdleTimeoutError)
        public_error = project_public_error(root_exception)
        return ExecutionFailureDetails(
            user_message=public_error.message,
            state_reason=f"Task {task_id} failed: streaming {'idle' if idle else 'source'} timeout",
            log_stack=False,
            error_type=ErrorType.TIMEOUT_ERROR,
            affects_plugin_health=True,
            allow_failover=True,
            public_error=public_error,
        )
    if isinstance(root_exception, ExecutionPhaseTimeoutError):
        return build_execution_phase_timeout_failure(task_id, root_exception)
    if isinstance(root_exception, IpcCancellationCleanupError):
        return ExecutionFailureDetails(
            user_message=root_exception.public_message or root_exception.message,
            state_reason=f"Task {task_id} failed: worker cancellation cleanup did not settle",
            log_stack=False,
            error_type=ErrorType.PLUGIN_UNAVAILABLE,
            affects_plugin_health=True,
            allow_failover=False,
            public_error=project_specific_public_error(root_exception),
        )
    if isinstance(root_exception, asyncio.TimeoutError):
        return ExecutionFailureDetails(
            user_message=f"Request timed out after {request_timeout}s.",
            state_reason=f"Task {task_id} failed: request timeout",
            log_stack=False,
            error_type=ErrorType.TIMEOUT_ERROR,
            affects_plugin_health=True,
            allow_failover=True,
        )
    if isinstance(root_exception, httpx2.TimeoutException):
        return ExecutionFailureDetails(
            user_message="The plugin backend transport timed out.",
            state_reason=f"Task {task_id} failed: upstream timeout",
            log_stack=False,
            error_type=ErrorType.TIMEOUT_ERROR,
            affects_plugin_health=True,
            allow_failover=True,
        )
    if isinstance(root_exception, httpx2.ConnectError):
        return ExecutionFailureDetails(
            user_message="Plugin backend service is unreachable.",
            state_reason=f"Task {task_id} failed: backend unreachable",
            log_stack=False,
            error_type=ErrorType.PLUGIN_UNAVAILABLE,
            affects_plugin_health=True,
            allow_failover=True,
        )
    if isinstance(root_exception, httpx2.RemoteProtocolError):
        return ExecutionFailureDetails(
            user_message="Plugin backend disconnected unexpectedly.",
            state_reason=f"Task {task_id} failed: backend protocol error",
            log_stack=False,
            error_type=ErrorType.PLUGIN_UNAVAILABLE,
            affects_plugin_health=True,
            allow_failover=True,
        )
    if isinstance(root_exception, httpx2.RequestError):
        return ExecutionFailureDetails(
            user_message="Plugin backend transport failed.",
            state_reason=f"Task {task_id} failed: backend transport error",
            log_stack=False,
            error_type=ErrorType.PLUGIN_UNAVAILABLE,
            affects_plugin_health=True,
            allow_failover=True,
        )
    if isinstance(root_exception, InvalidStreamingChunk):
        return ExecutionFailureDetails(
            user_message="Plugin returned an invalid streaming payload.",
            state_reason=f"Task {task_id} failed: invalid streaming payload",
            log_stack=True,
            error_type=ErrorType.INFERENCE_ERROR,
            affects_plugin_health=True,
            allow_failover=True,
        )
    if isinstance(root_exception, httpx2.HTTPStatusError) and root_exception.response is not None:
        return classify_http_status_execution_failure(task_id, root_exception)
    if isinstance(root_exception, SoAITimeoutError):
        publication_timeout = isinstance(root_exception, PublicationDeadlineExceededError)
        failure_label = "orchestration publication timeout" if publication_timeout else "timeout"
        return ExecutionFailureDetails(
            user_message="Request timed out.",
            state_reason=f"Task {task_id} failed: {failure_label}",
            log_stack=False,
            error_type=ErrorType.TIMEOUT_ERROR,
            affects_plugin_health=not publication_timeout,
            allow_failover=not publication_timeout,
        )
    if isinstance(root_exception, SoAIError):
        memory_failure = _classify_memory_exhaustion_failure(task_id, root_exception)
        if memory_failure is not None:
            return memory_failure
    if isinstance(root_exception, ModelOutputContractError) or (
        isinstance(root_exception, IpcRemoteRequestError)
        and _is_remote_model_output_contract_error(root_exception)
    ):
        return build_model_output_contract_failure_details(task_id, root_exception)
    if isinstance(root_exception, SoAIError) and has_upstream_provider_marker(root_exception):
        if is_chat_template_role_policy_rejection(root_exception):
            return build_chat_template_role_rejection_execution_failure(task_id)
        return build_upstream_provider_failure_details(task_id, root_exception)
    if isinstance(root_exception, SoAIError):
        tokenizer_failure = classify_image_tokenizer_execution_failure(task_id, root_exception)
        if tokenizer_failure is not None:
            return tokenizer_failure
    if isinstance(root_exception, ApiError):
        return classify_http_error_execution_failure(task_id, root_exception)
    if isinstance(root_exception, ImageOutcomeFailure):
        return replace(
            classify_http_error_execution_failure(task_id, root_exception), log_stack=False
        )
    if isinstance(root_exception, IpcRemoteRequestError) and _is_remote_invalid_request_error(
        root_exception,
    ):
        context_overflow = extract_context_overflow_validation(
            str(root_exception),
            root_exception.details,
        )
        if context_overflow is not None:
            return ExecutionFailureDetails(
                user_message=context_overflow.message,
                state_reason=f"Task {task_id} failed: remote context window exceeded.",
                log_stack=False,
                error_type=ErrorType.INVALID_REQUEST,
                affects_plugin_health=False,
                allow_failover=False,
            )
        requirement_failure = classify_requirement_execution_failure(task_id, root_exception)
        if requirement_failure is not None:
            return requirement_failure
        return ExecutionFailureDetails(
            user_message=project_public_error(root_exception).message,
            state_reason=f"Task {task_id} failed: remote request validation error.",
            log_stack=False,
            error_type=ErrorType.INVALID_REQUEST,
            affects_plugin_health=False,
            allow_failover=False,
            public_error=project_specific_public_error(root_exception),
        )
    if isinstance(root_exception, IpcRemoteRequestError) and is_chat_template_role_policy_rejection(
        root_exception,
    ):
        return build_chat_template_role_rejection_execution_failure(task_id)
    if isinstance(root_exception, ConfigurationError) or (
        isinstance(root_exception, IpcRemoteRequestError)
        and root_exception.code == ConfigurationError.code
    ):
        return classify_configuration_execution_failure(task_id, root_exception)
    if isinstance(root_exception, IpcRemoteRequestError):
        if root_exception.public_message is not None:
            return classify_http_error_execution_failure(task_id, root_exception)
        return ExecutionFailureDetails(
            user_message="Plugin backend became unavailable.",
            state_reason=f"Task {task_id} failed: plugin worker request failed",
            log_stack=True,
            error_type=ErrorType.PLUGIN_UNAVAILABLE,
            affects_plugin_health=True,
            allow_failover=True,
        )
    if isinstance(root_exception, ValidationError):
        return classify_validation_execution_failure(task_id, root_exception)
    if isinstance(root_exception, ExternalServiceError) and is_chat_template_role_policy_rejection(
        root_exception,
    ):
        return build_chat_template_role_rejection_execution_failure(task_id)
    if isinstance(root_exception, ExternalServiceError):
        return ExecutionFailureDetails(
            user_message="Upstream service request failed.",
            state_reason=f"Task {task_id} failed: upstream service error",
            log_stack=True,
            error_type=ErrorType.SERVER_ERROR,
            affects_plugin_health=True,
            allow_failover=True,
        )
    if isinstance(root_exception, ResultProcessingError):
        return ExecutionFailureDetails(
            user_message="Internal result processing failed.",
            state_reason=f"Task {task_id} failed: internal result processing error",
            log_stack=True,
            error_type=ErrorType.SERVER_ERROR,
            affects_plugin_health=False,
            allow_failover=False,
        )
    return ExecutionFailureDetails(
        user_message="Request execution failed.",
        state_reason=f"Task {task_id} failed: unexpected execution error",
        log_stack=True,
        error_type=ErrorType.SERVER_ERROR,
        affects_plugin_health=True,
        allow_failover=True,
    )
