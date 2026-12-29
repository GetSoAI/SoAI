"""SoAI - Plain-completion adaptation for Chat requests [backend/core/openai/completion_chat_projection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from core.errors.exceptions import ModelOutputContractError, SoAIError
from core.models.model_context import ModelContext
from core.models.provider_backing import get_model_provider_id
from core.openai.completion_chat_request import (
    has_explicit_chat_template,
    prepare_completion_chat_request,
)
from core.openai.openai_error_objects import extract_openai_sse_error_from_payloads
from core.openai.openai_sse_error_escalation import raise_openai_streaming_error
from core.openai.provider_error_explanations import (
    UpstreamFailureType,
    resolve_upstream_failure_type,
)
from core.openai.sse_block_decoder import decode_openai_sse_block
from core.openai.sse_events import format_openai_sse_bytes
from core.openai.sse_frame_accumulator import OpenAISSEFrameAccumulator
from core.openai.sse_frames import sse_done_chunk, sse_keepalive_chunk
from core.openai.text_generation_eligibility import TextGenerationExecutionEligibility
from core.types.json import JSONDict
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    from collections.abc import AsyncIterable, AsyncIterator

    from core.streaming.stream_chunk import StreamChunk

__all__ = ("CompletionChatProjection",)


@dataclass(slots=True)
class CompletionChatProjection:
    provider_id: str | None = None
    completion_selected: bool = field(default=False, init=False)
    forced_by_provider_rejection: bool = field(default=False, init=False)
    native_chat_required: bool = field(default=False, init=False)
    accepted: bool = field(default=False, init=False)
    terminal: bool = field(default=False, init=False)
    stream_item_consumed: bool = field(default=False, init=False)
    seen_choice_indices: set[int] = field(default_factory=set[int], init=False)
    frames: OpenAISSEFrameAccumulator = field(default_factory=OpenAISSEFrameAccumulator, init=False)

    def project_result(self, result: JSONDict) -> JSONDict:
        choices = result.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ModelOutputContractError("Completion response choices are invalid.")
        projected: list[JSONDict] = []
        seen_indices: set[int] = set()
        for choice in choices:
            if not isinstance(choice, dict) or not isinstance(choice.get("text"), str):
                raise ModelOutputContractError("Completion response text is invalid.")
            index = choice.get("index", len(projected))
            if not is_strict_int(index) or index < 0 or index in seen_indices:
                raise ModelOutputContractError("Completion response choice index is invalid.")
            seen_indices.add(index)
            message: JSONDict = {"role": "assistant", "content": choice["text"]}
            projected.append(
                {
                    "index": index,
                    "message": message,
                    "finish_reason": choice.get("finish_reason"),
                }
            )
        output = dict(result)
        output["object"] = "chat.completion"
        output["choices"] = projected
        self.accepted = True
        return output

    async def project_stream(self, stream: AsyncIterable[StreamChunk]) -> AsyncIterator[bytes]:
        async for chunk in stream:
            self.stream_item_consumed = True
            for frame in self.frames.iter_frames(chunk):
                decoded = decode_openai_sse_block(frame)
                if not decoded.is_well_formed:
                    if frame.lstrip().startswith(":"):
                        yield sse_keepalive_chunk()
                        continue
                    raise ModelOutputContractError("Completion stream frame is malformed.")
                for event in decoded.data_events:
                    if event.is_done:
                        if self.terminal:
                            raise ModelOutputContractError(
                                "Completion stream has multiple terminal markers."
                            )
                        self.terminal = True
                        continue
                    if self.terminal:
                        raise ModelOutputContractError(
                            "Completion stream emitted data after its terminal marker."
                        )
                    payload = event.payload
                    if payload is None:
                        raise ModelOutputContractError("Completion stream payload is malformed.")
                    parsed_error = extract_openai_sse_error_from_payloads((payload,))
                    if parsed_error is not None:
                        raise_openai_streaming_error(
                            parsed_error,
                            operation="core.openai.completion_chat_projection",
                            provider_id=self.provider_id,
                        )
                    choices = payload.get("choices")
                    if not isinstance(choices, list):
                        raise ModelOutputContractError("Completion stream choices are invalid.")
                    projected: list[JSONDict] = []
                    for choice in choices:
                        if not isinstance(choice, dict):
                            raise ModelOutputContractError("Completion stream choice is invalid.")
                        index = choice.get("index", len(projected))
                        if not is_strict_int(index) or index < 0:
                            raise ModelOutputContractError(
                                "Completion stream choice index is invalid."
                            )
                        text = choice.get("text")
                        if text is not None and not isinstance(text, str):
                            raise ModelOutputContractError("Completion stream text is invalid.")
                        delta: JSONDict = {}
                        if index not in self.seen_choice_indices:
                            delta["role"] = "assistant"
                            self.seen_choice_indices.add(index)
                        if isinstance(text, str):
                            delta["content"] = text
                        projected.append(
                            {
                                "index": index,
                                "delta": delta,
                                "finish_reason": choice.get("finish_reason"),
                            }
                        )
                    payload["object"] = "chat.completion.chunk"
                    payload["choices"] = projected
                    self.accepted = True
                    yield format_openai_sse_bytes(payload)
            if self.terminal:
                self.frames.finalize()
                if not self.seen_choice_indices:
                    raise ModelOutputContractError("Completion stream ended without any choices.")
                yield sse_done_chunk()
                return
        self.frames.finalize()
        if not self.terminal:
            raise ModelOutputContractError("Completion stream ended without a terminal marker.")

    def prepare(
        self,
        request_payload: JSONDict,
        model_context: ModelContext,
        *,
        eligibility: TextGenerationExecutionEligibility,
    ) -> tuple[JSONDict, ModelContext] | None:
        self.completion_selected = False
        self.accepted = False
        self.terminal = False
        self.stream_item_consumed = False
        self.seen_choice_indices.clear()
        self.frames = OpenAISSEFrameAccumulator()
        self.native_chat_required = has_explicit_chat_template(
            request_payload, model_context.parameters
        )
        if self.native_chat_required:
            return None
        if not self.forced_by_provider_rejection and (
            eligibility.responses_attempt_permitted or not eligibility.completion_fallback_permitted
        ):
            return None
        completion_payload, completion_context = prepare_completion_chat_request(
            request_payload,
            model_context,
        )
        self.provider_id = get_model_provider_id(model_context.provider_details or {})
        self.completion_selected = True
        return completion_payload, completion_context

    def adopt(
        self,
        exception: Exception,
        *,
        is_chat_request: bool,
        eligibility: TextGenerationExecutionEligibility,
        accepted: bool,
        stream_item_consumed: bool,
    ) -> bool:
        if (
            accepted
            or stream_item_consumed
            or self.completion_selected
            or self.forced_by_provider_rejection
            or self.native_chat_required
        ):
            return False
        if (
            not is_chat_request
            or not eligibility.completion_error_fallback_permitted
            or not isinstance(exception, SoAIError)
        ):
            return False
        if (
            resolve_upstream_failure_type(exception.details or {})
            is not UpstreamFailureType.CHAT_TEMPLATE_REQUIRED
        ):
            return False
        self.forced_by_provider_rejection = True
        return True
