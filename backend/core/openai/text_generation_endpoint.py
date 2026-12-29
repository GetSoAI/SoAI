"""SoAI - Bounded text-generation endpoint attempts [backend/core/openai/text_generation_endpoint.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import AsyncIterable, AsyncIterator
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from core.concurrency.async_iterators import close_async_iterator_if_supported
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exceptions import SoAIError, ValidationError
from core.errors.public_projection import apply_public_error_payload, project_specific_public_error
from core.models.model_compatibility_choices import ModelCompatibilityChoiceCache
from core.models.model_context import ModelContext, snapshot_model_context
from core.models.provider_backing import get_model_provider_id
from core.openai.chat_responses_translation import (
    ChatResponsesTranslation,
)
from core.openai.chat_template_role_policy import (
    SOAI_CHAT_TEMPLATE_MAX_ROLE_PARAMETER,
    prepare_openai_request_for_chat_template_role_policy,
)
from core.openai.completion_chat_projection import CompletionChatProjection
from core.openai.endpoint_request_contracts import (
    OpenAIRequestBodyOperation,
    is_chat_completions_request_payload,
)
from core.openai.output_token_cap import (
    prepare_chat_with_output_token_cap,
    resolve_output_token_cap,
)
from core.openai.provider_http_errors import build_openai_provider_http_error
from core.openai.provider_replay import (
    PROVIDER_REPLAY_FIELD,
    ProviderReplay,
    extract_provider_replays,
)
from core.openai.responses_chat_projection import ResponsesChatProjection
from core.openai.responses_chat_result import project_responses_result_to_chat
from core.openai.stream_chunk_bytes import coerce_stream_chunk_to_bytes
from core.openai.text_generation_eligibility import (
    TextGenerationExecutionEligibility,
    resolve_text_generation_execution_eligibility,
)
from core.openai.text_generation_endpoint_rejection import (
    should_retry_chat_after_responses_rejection,
)
from core.openai.upstream_request_customization import SOAI_EXECUTION_ORIGIN_REQUEST_KEY
from core.openai.upstream_request_payloads import shape_openai_upstream_request_body
from core.runtime.request_sources import REQUEST_SOURCE_WEBUI_WS
from core.serialization.json import serialize_json_compact_stable_strict
from core.tasks.type_catalog import TASK_TYPE_CHAT_COMPLETION
from core.types.json import JSONDict
from core.types.json_value import copy_json_dict

if TYPE_CHECKING:
    from core.streaming.stream_chunk import StreamChunk
    from core.tasks.task import Task

__all__ = ("PROVIDER_GENERATION_ACCEPTED_DETAIL", "TextGenerationEndpointAttempts")

PROVIDER_GENERATION_ACCEPTED_DETAIL = "_soai_provider_generation_accepted"
_OPENAI_RESPONSES_MIN_OUTPUT_TOKENS = 16
_CHAT_SEMANTICS_REQUIRED_MESSAGE = "This request requires Chat Completions semantics. Select a Chat-capable model or remove the incompatible parameters."


@dataclass(slots=True)
class TextGenerationEndpointAttempts:
    choices: ModelCompatibilityChoiceCache
    model_context: ModelContext
    eligibility: TextGenerationExecutionEligibility
    hint: str | None
    conversation_commentary: bool = False
    endpoint: str | None = None
    projection: ResponsesChatProjection | None = None
    native_response: JSONDict | None = None
    translation: ChatResponsesTranslation | None = None
    completion_chat: CompletionChatProjection = field(default_factory=CompletionChatProjection)
    _bridged: bool = False
    _cacheable: bool = False
    _adapted: bool = False
    _accepted: bool = False
    stream_item_consumed: bool = False
    _logical_chat: bool = False

    @classmethod
    async def start(
        cls,
        choices: ModelCompatibilityChoiceCache,
        model_context: ModelContext,
        model_info: JSONDict,
        task: Task | None = None,
    ) -> TextGenerationEndpointAttempts:
        snapshot = snapshot_model_context(model_context)
        return cls(
            choices=choices,
            model_context=snapshot,
            eligibility=resolve_text_generation_execution_eligibility(model_info),
            hint=await choices.get(snapshot),
            conversation_commentary=(
                task is not None
                and task.task_type == TASK_TYPE_CHAT_COMPLETION
                and task.owner_type == "conversation"
                and task.reply_queue is not None
                and task.metadata.get("webui") is True
                and task.metadata.get("internal_status_preview") is not True
                and task.require_orchestration_context().request_source == REQUEST_SOURCE_WEBUI_WS
            ),
        )

    @property
    def uses_responses_bridge(self) -> bool:
        return self._bridged

    @property
    def accepted(self) -> bool:
        return (
            self._accepted
            or (self.projection is not None and self.projection.accepted)
            or self.completion_chat.accepted
        )

    def prepare(
        self, payload: JSONDict, model_context: ModelContext
    ) -> tuple[JSONDict, ModelContext]:
        payload, replays = extract_provider_replays(payload)
        model_context = replace(model_context, parameters=copy_json_dict(model_context.parameters))
        self._bridged = False
        self._cacheable = False
        self.projection = None
        self.native_response = None
        self.translation = None
        self._logical_chat = is_chat_completions_request_payload(payload)
        if not self._logical_chat:
            return (payload, model_context)
        completion_attempt = self.completion_chat.prepare(
            payload,
            model_context,
            eligibility=self.eligibility,
        )
        if completion_attempt is not None:
            return completion_attempt
        native_chat_required = self.completion_chat.native_chat_required
        if native_chat_required and not self.eligibility.chat_template_attempt_permitted:
            raise ValidationError(_CHAT_SEMANTICS_REQUIRED_MESSAGE, details={"param": "model"})
        if not self.eligibility.responses_attempt_permitted and not native_chat_required:
            return (payload, model_context)
        request, parameters = prepare_openai_request_for_chat_template_role_policy(
            request_json=payload, model_parameters=model_context.parameters
        )
        body = shape_openai_upstream_request_body(
            operation=OpenAIRequestBodyOperation.CHAT_COMPLETIONS_CREATE,
            source_model_id=model_context.source_model_id,
            request_json=request,
            model_parameters=parameters,
        )
        cap = resolve_output_token_cap(body.payload)
        if not self.eligibility.chat_supported and not native_chat_required:
            cap = None
        if native_chat_required or (cap is not None and cap < _OPENAI_RESPONSES_MIN_OUTPUT_TOKENS):
            return prepare_chat_with_output_token_cap(payload, model_context, cap)
        source_messages = body.payload.get("messages")
        matching_replays: dict[int, ProviderReplay] = {}
        if isinstance(source_messages, list):
            for index, replay in replays.items():
                if index < len(source_messages):
                    message = source_messages[index]
                    if isinstance(message, dict) and replay.matches(model_context, message):
                        matching_replays[index] = replay
        self.translation = body.translate_chat(request, parameters, matching_replays)
        translated = self.translation.body if self.translation is not None else None
        if translated is None:
            if not self.eligibility.chat_supported:
                raise ValidationError(
                    _CHAT_SEMANTICS_REQUIRED_MESSAGE,
                    details={"param": "model"},
                )
            return (payload, model_context)
        self._cacheable = True
        if self.endpoint is None:
            prefer_chat = self.hint == "chat_completions" and self.eligibility.chat_supported
            self.endpoint = "chat_completions" if prefer_chat else "responses"
        if self.endpoint == "chat_completions":
            return prepare_chat_with_output_token_cap(payload, model_context, cap)
        self._bridged = True
        body.report_dropped_fields()
        if payload.get(SOAI_CHAT_TEMPLATE_MAX_ROLE_PARAMETER) == "auto":
            translated[SOAI_CHAT_TEMPLATE_MAX_ROLE_PARAMETER] = "auto"
        translated[SOAI_EXECUTION_ORIGIN_REQUEST_KEY] = "bridged_chat"
        conversation_commentary = self.conversation_commentary and translated.get("stream") is True
        self.projection = ResponsesChatProjection(
            model=model_context.source_model_id,
            provider_id=get_model_provider_id(model_context.provider_details or {}),
            conversation_commentary=conversation_commentary,
        )
        return (translated, replace(model_context, parameters={}))

    def project_failure(self, exception: Exception, *, source_payload: JSONDict) -> Exception:
        if self.accepted:
            exception = coerce_to_soai_error(
                exception, details={PROVIDER_GENERATION_ACCEPTED_DETAIL: True}
            )
        if not self._bridged or self.translation is None or not isinstance(exception, SoAIError):
            return exception
        parameter = (exception.details or {}).get("upstream_error_param")
        if not isinstance(parameter, str):
            return exception
        caller_parameter = self.translation.caller_parameter(parameter)
        if parameter == "max_output_tokens":
            caller_parameter = next(
                (
                    name
                    for name in ("max_completion_tokens", "max_tokens")
                    if name in source_payload
                ),
                caller_parameter,
            )
        public = project_specific_public_error(exception)
        if public is not None and caller_parameter != parameter:
            apply_public_error_payload(
                exception,
                replace(
                    public,
                    param=caller_parameter,
                    message=public.message.replace(parameter, caller_parameter),
                ),
            )
        return exception

    def adopt_alternate(self, exception: Exception) -> bool:
        if self.accepted or self._adapted or not self._logical_chat or not self._cacheable:
            return False
        if self.endpoint != "responses" or not self.eligibility.chat_supported:
            return False
        if not should_retry_chat_after_responses_rejection(
            exception,
            responses_confirmed=self.eligibility.responses_supported,
        ):
            return False
        self.endpoint = "chat_completions"
        self._adapted = True
        return True

    def adopt_completion_fallback(self, exception: Exception) -> bool:
        return self.completion_chat.adopt(
            exception,
            is_chat_request=self._logical_chat,
            eligibility=self.eligibility,
            accepted=self.accepted,
            stream_item_consumed=self.stream_item_consumed,
        )

    async def record_success(self) -> None:
        if self._cacheable and self.endpoint is not None:
            await self.choices.remember(self.model_context, self.endpoint)

    def finalize_result(self, result: JSONDict) -> JSONDict:
        response = self.native_response
        if response is None:
            return result
        choices = result.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            return result
        assistant = choices[0].get("message")
        if not isinstance(assistant, dict):
            return result
        output = response.get("output")
        if not isinstance(output, list):
            return result
        projected = self.projection.chat_result if self.projection is not None else None
        projected_choices = projected.get("choices") if projected is not None else None
        if (
            isinstance(projected_choices, list)
            and projected_choices
            and isinstance(projected_choices[0], dict)
        ):
            projected_message = projected_choices[0].get("message")
            if isinstance(projected_message, dict) and "refusal" in projected_message:
                assistant["refusal"] = projected_message["refusal"]
        replay = ProviderReplay.capture(
            model_context=self.model_context, assistant=assistant, native_items=output
        )
        if replay is not None:
            result[PROVIDER_REPLAY_FIELD] = replay.to_payload()
        return result

    def project_result(self, result: JSONDict) -> JSONDict:
        if self.completion_chat.completion_selected:
            return self.completion_chat.project_result(result)
        if not self._bridged:
            return result
        self._accepted = result.get("object") == "response" or isinstance(
            result.get("output"), list
        )
        error = result.get("error")
        if isinstance(error, dict):
            raise build_openai_provider_http_error(
                get_model_provider_id(self.model_context.provider_details or {}),
                status=0,
                body_text=serialize_json_compact_stable_strict({"error": error}),
                headers=None,
                request_payload=None,
                trace_id=None,
            )
        self._accepted = True
        self.native_response = copy_json_dict(result)
        return project_responses_result_to_chat(result)

    async def project_stream(self, result: AsyncIterable[StreamChunk]) -> AsyncIterator[bytes]:
        iterator = aiter(result)
        projection = self.projection
        try:
            if self.completion_chat.completion_selected:
                async for projected in self.completion_chat.project_stream(iterator):
                    yield projected
                return
            async for chunk in iterator:
                self.stream_item_consumed = True
                if projection is None:
                    self._accepted = True
                    yield coerce_stream_chunk_to_bytes(chunk)
                    continue
                for projected in projection.feed(chunk):
                    yield projected
                if projection.chat_result is not None:
                    break
            if projection is not None:
                projection.finalize()
                self.native_response = projection.native_response
        finally:
            self.stream_item_consumed |= self.completion_chat.stream_item_consumed
            await close_async_iterator_if_supported(iterator)
