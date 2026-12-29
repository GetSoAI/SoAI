"""SoAI - Inference attempt failure adaptation and retry decisions [backend/orchestrator/execution/inference_attempt_failure.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum
from typing import TYPE_CHECKING

import httpx2

from core.errors.exceptions import ApiError, IpcRemoteRequestError, SoAIError, SoAITimeoutError
from core.errors.external_service_exception import ExternalServiceError
from core.openai.chat_template_role_policy_resolver import is_chat_template_role_policy_rejection
from core.openai.output_token_cap import (
    resolve_alternate_output_token_cap_field,
    resolve_rejected_output_token_cap_field,
    with_output_token_cap_field,
)
from core.openai.provider_error_explanations import (
    UpstreamFailureType,
    resolve_upstream_failure_type,
    resolve_upstream_rejected_parameter,
)
from core.openai.provider_transport import has_upstream_provider_marker
from core.openai.reasoning_effort_sanitization import (
    read_supported_reasoning_levels,
    without_saved_reasoning_effort,
)
from core.openai.text_generation_endpoint import (
    PROVIDER_GENERATION_ACCEPTED_DETAIL,
    TextGenerationEndpointAttempts,
)
from core.runtime.request_sources import REQUEST_SOURCE_SYSTEM
from core.studio.execution_policy import resolve_task_image_execution
from core.tasks.type_catalog import TASK_TYPE_TEXT_TRANSLATION
from orchestrator.execution.retry_policy import resolve_execution_retry_decision
from orchestrator.execution.retry_progress import log_retry_then_backoff

if TYPE_CHECKING:
    from core.logging.protocols import TraceLogger
    from core.metrics.protocols import MetricsManagerProtocol
    from core.models.model_compatibility_choices import ModelCompatibilityChoiceCache
    from core.models.model_context import ModelContext
    from core.openai.chat_template_role_policy_resolver import ChatTemplateRolePolicyResolver
    from core.openai.image_format_attempts import ImageFormatAttempts
    from core.tasks.protocols import TaskRegistryProtocol
    from core.tasks.task import Task
    from core.types.json import JSONDict

__all__ = (
    "InferenceAttemptFailureAction",
    "InferenceAttemptContext",
    "InferenceAttemptPhase",
    "OutputTokenCapFieldAttempts",
    "resolve_inference_attempt_failure_action",
    "rejected_reasoning_effort",
)

INFERENCE_ATTEMPT_EXCEPTIONS: tuple[type[Exception], ...] = (
    ExternalServiceError,
    ApiError,
    IpcRemoteRequestError,
    SoAITimeoutError,
    httpx2.HTTPStatusError,
    httpx2.RequestError,
)


_RETRY_LOG_MESSAGE_BEFORE_STREAMING = (
    "Task %s inference attempt %s/%s failed before streaming began (%s). Retrying."
)
_RETRY_LOG_MESSAGE_BUFFERED_STREAMING = (
    "Task %s inference attempt %s/%s failed during buffered streaming (%s). Retrying."
)


class InferenceAttemptPhase(Enum):
    REQUEST = "backend"
    BUFFERED_STREAM = "buffered stream"
    STREAM_PREFETCH = "stream prefetch"


class InferenceAttemptFailureAction(Enum):
    NEXT_ROLE_POLICY = "next_role_policy"
    ALTERNATE_OUTPUT_TOKEN_CAP_FIELD = "alternate_output_token_cap_field"
    ALTERNATE_ENDPOINT = "alternate_endpoint"
    ALTERNATE_IMAGE_FORMAT = "alternate_image_format"
    OMIT_REASONING = "omit_reasoning"
    RETRY = "retry"


def rejected_reasoning_effort(
    endpoints: TextGenerationEndpointAttempts, exception: Exception
) -> bool:
    if endpoints.accepted or not isinstance(exception, SoAIError):
        return False
    details = exception.details or {}
    rejected_parameter = resolve_upstream_rejected_parameter(details)
    reasoning_parameters = {"reasoning_effort"}
    if endpoints.uses_responses_bridge:
        reasoning_parameters.update(("reasoning", "reasoning.effort"))
    if (
        not has_upstream_provider_marker(exception)
        or details.get(PROVIDER_GENERATION_ACCEPTED_DETAIL) is True
        or details.get("upstream_http_status") not in (None, 400, 422)
        or resolve_upstream_failure_type(details) is not UpstreamFailureType.INVALID_PARAMETER
        or rejected_parameter not in reasoning_parameters
    ):
        return False
    return True


@dataclass(slots=True)
class InferenceAttemptContext:
    metrics: MetricsManagerProtocol
    task_registry: TaskRegistryProtocol
    task: Task
    plugin_name: str
    logger: TraceLogger
    model_context: ModelContext
    role_policy_resolver: ChatTemplateRolePolicyResolver
    output_token_cap_fields: OutputTokenCapFieldAttempts
    endpoint_attempts: TextGenerationEndpointAttempts
    image_format_attempts: ImageFormatAttempts

    omit_title_reasoning: bool = False

    def is_optional_title_reasoning(self, payload: JSONDict) -> bool:
        return (
            self.task.metadata.get("internal_operation") == "conversation_auto_title"
            and self.task.require_orchestration_context().request_source == REQUEST_SOURCE_SYSTEM
            and payload.get("reasoning_effort") == "none"
        )

    def prepare_attempt(
        self, payload: JSONDict, model_info: JSONDict
    ) -> tuple[JSONDict, ModelContext]:
        request, model = self.output_token_cap_fields.apply(payload)
        if self.is_optional_title_reasoning(payload):
            supported = read_supported_reasoning_levels(model_info)
            if supported is not None and "none" not in supported:
                self.omit_title_reasoning = True
            if self.omit_title_reasoning:
                request = without_saved_reasoning_effort(request)
                model = replace(model, parameters=without_saved_reasoning_effort(model.parameters))
        return self.endpoint_attempts.prepare(request, model)

    async def record_success(self, role_policy: str | None) -> None:
        if role_policy is not None:
            await self.role_policy_resolver.record_success(self.model_context, role_policy)
        await self.output_token_cap_fields.record_success()
        await self.endpoint_attempts.record_success()
        await self.image_format_attempts.record_success()


@dataclass(slots=True)
class OutputTokenCapFieldAttempts:
    choices: ModelCompatibilityChoiceCache
    model_context: ModelContext
    field_name: str | None
    rejected_combinations: set[tuple[str, str, str]] = field(
        default_factory=set[tuple[str, str, str]]
    )

    @classmethod
    async def start(
        cls,
        choices: ModelCompatibilityChoiceCache,
        model_context: ModelContext,
    ) -> OutputTokenCapFieldAttempts:
        field_name = await choices.get(model_context)
        return cls(
            choices=choices,
            model_context=model_context,
            field_name=field_name,
        )

    def apply(self, payload: JSONDict) -> tuple[JSONDict, ModelContext]:
        if self.field_name is None:
            return (payload, self.model_context)
        rewritten = with_output_token_cap_field(
            payload,
            self.model_context.parameters,
            self.field_name,
        )
        if rewritten is None:
            return (payload, self.model_context)
        rewritten_payload, rewritten_parameters = rewritten
        return (rewritten_payload, replace(self.model_context, parameters=rewritten_parameters))

    def adopt_alternate(
        self, exception: Exception, payload: JSONDict, *, role_policy: str, endpoint: str
    ) -> tuple[str, str] | None:
        rejected_field_name = resolve_rejected_output_token_cap_field(exception)
        if rejected_field_name is None:
            return None
        if (role_policy, endpoint, rejected_field_name) in self.rejected_combinations:
            return None
        self.rejected_combinations.add((role_policy, endpoint, rejected_field_name))
        alternate_field_name = resolve_alternate_output_token_cap_field(rejected_field_name)
        if (role_policy, endpoint, alternate_field_name) in self.rejected_combinations:
            return None
        rewritten = with_output_token_cap_field(
            payload,
            self.model_context.parameters,
            alternate_field_name,
        )
        current_payload, current_context = self.apply(payload)
        if rewritten is None or rewritten == (current_payload, current_context.parameters):
            return None
        self.field_name = alternate_field_name
        return (rejected_field_name, alternate_field_name)

    async def record_success(self) -> None:
        if self.field_name is not None:
            await self.choices.remember(self.model_context, self.field_name)


async def resolve_inference_attempt_failure_action(
    exception: Exception,
    *,
    context: InferenceAttemptContext,
    phase: InferenceAttemptPhase,
    attempt: int,
    remaining_seconds: float,
    role_policy: str,
    has_next_candidate: bool,
    candidate_payload: JSONDict,
) -> InferenceAttemptFailureAction:
    if resolve_task_image_execution(context.task) is not None:
        raise exception
    translation_request = context.task.task_type == TASK_TYPE_TEXT_TRANSLATION
    exception = context.endpoint_attempts.project_failure(
        exception, source_payload=candidate_payload
    )
    if context.endpoint_attempts.accepted:
        raise exception
    if isinstance(exception, SoAITimeoutError):
        raise exception
    if (
        not context.omit_title_reasoning
        and context.is_optional_title_reasoning(candidate_payload)
        and not context.endpoint_attempts.stream_item_consumed
        and rejected_reasoning_effort(context.endpoint_attempts, exception)
    ):
        context.omit_title_reasoning = True
        return InferenceAttemptFailureAction.OMIT_REASONING
    if not translation_request and is_chat_template_role_policy_rejection(exception):
        if not has_next_candidate:
            raise exception
        context.logger.warning(
            "Task %s %s rejected chat-template role policy '%s'. Retrying with next policy.",
            context.task.task_id,
            phase.value,
            role_policy,
        )
        return InferenceAttemptFailureAction.NEXT_ROLE_POLICY
    if not translation_request and context.endpoint_attempts.adopt_completion_fallback(exception):
        context.logger.info(
            "Task %s provider requires a chat template; retrying with Completions.",
            context.task.task_id,
        )
        return InferenceAttemptFailureAction.ALTERNATE_ENDPOINT
    adopted_fields = (
        context.output_token_cap_fields.adopt_alternate(
            exception, candidate_payload, role_policy=role_policy, endpoint="chat_completions"
        )
        if not translation_request and not context.endpoint_attempts.uses_responses_bridge
        else None
    )
    if adopted_fields is not None:
        context.logger.info(
            "Task %s provider rejected output token cap field '%s'; retrying with '%s'.",
            context.task.task_id,
            *adopted_fields,
        )
        return InferenceAttemptFailureAction.ALTERNATE_OUTPUT_TOKEN_CAP_FIELD
    if context.endpoint_attempts.adopt_alternate(exception):
        context.logger.info(
            "Task %s Responses endpoint rejected the request; retrying with Chat Completions.",
            context.task.task_id,
        )
        return InferenceAttemptFailureAction.ALTERNATE_ENDPOINT
    if translation_request:
        raise exception
    if await context.image_format_attempts.adopt_alternate(
        exception,
        accepted=context.endpoint_attempts.accepted
        or context.endpoint_attempts.stream_item_consumed,
    ):
        context.logger.info(
            "Task %s provider rejected the image encoding; retrying with '%s'.",
            context.task.task_id,
            context.image_format_attempts.current_encoding,
        )
        return InferenceAttemptFailureAction.ALTERNATE_IMAGE_FORMAT
    retry_decision = resolve_execution_retry_decision(
        exception,
        attempt=attempt,
        remaining_seconds=remaining_seconds,
    )
    if not retry_decision.should_retry:
        raise exception
    await log_retry_then_backoff(
        exception,
        attempt=attempt,
        decision=retry_decision,
        metrics=context.metrics,
        task_registry=context.task_registry,
        task=context.task,
        plugin_name=context.plugin_name,
        logger=context.logger,
        retry_message=(
            _RETRY_LOG_MESSAGE_BUFFERED_STREAMING
            if phase is InferenceAttemptPhase.BUFFERED_STREAM
            else _RETRY_LOG_MESSAGE_BEFORE_STREAMING
        ),
    )
    return InferenceAttemptFailureAction.RETRY
