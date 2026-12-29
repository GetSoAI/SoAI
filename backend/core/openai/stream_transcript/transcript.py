"""SoAI - Canonical OpenAI stream transcript [backend/core/openai/stream_transcript/transcript.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from typing import TYPE_CHECKING, Literal

from core.errors.exceptions import ModelOutputContractError
from core.openai.openai_error_objects import extract_openai_sse_error_from_payloads
from core.openai.openai_sse_error_escalation import raise_openai_streaming_error
from core.openai.response_metrics import parse_response_metrics
from core.openai.sse_events import chunk_contains_done_marker
from core.openai.sse_frame_accumulator import OpenAISSEFrameAccumulator
from core.openai.sse_frame_payloads import (
    parse_openai_sse_frame_payloads,
    require_openai_sse_frame_payloads,
)
from core.openai.stream_transcript.choice_state import OpenAICompletionChoice
from core.openai.stream_transcript.completion_evidence import CompletionEvidence
from core.openai.stream_transcript.result_payloads import (
    OpenAIStreamChoicePayload,
    OpenAIStreamResultPayloadInputs,
    build_openai_stream_result_payload,
)
from core.openai.stream_transcript.retention_budget import (
    OpenAIStreamRetentionBudget,
    OpenAIStreamRetentionLimits,
)
from core.openai.usage.serialization import extract_public_usage_payload
from core.timing.monotonic import monotonic_ms
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    from core.openai.sse_block_decoder import DecodedSSEBlock
    from core.streaming.stream_chunk import StreamChunk
    from core.types.json import JSONDict, JSONValue

__all__ = ("OpenAIStreamTranscript",)

OPERATION_CONSUME_FRAME = "core.openai.stream_transcript.consume_frame"


class OpenAIStreamTranscript:
    def __init__(
        self,
        model_hint: str | None = None,
        *,
        result_format: Literal["chat", "completions"] = "chat",
        clock_ms: Callable[[], int] = monotonic_ms,
        collect_tool_calls: bool = True,
        provider_id: str | None = None,
        task_id: str | None = None,
        trace_id: str | None = None,
        error_origin: Literal["upstream", "local_terminal"] = "upstream",
        observe_completion: bool = False,
        retention_limits: OpenAIStreamRetentionLimits | None = None,
    ) -> None:
        self._frame_accumulator = OpenAISSEFrameAccumulator()
        self._result_format: Literal["chat", "completions"] = result_format
        self._model: str | None = model_hint
        self._usage: JSONDict | None = None
        self._metrics: JSONDict | None = None
        self._collect_tool_calls: bool = collect_tool_calls
        self._provider_id = provider_id
        self._task_id = task_id
        self._trace_id = trace_id
        self._error_origin: Literal["upstream", "local_terminal"] = error_origin
        self._result_created_at: int | None = None
        self._result_id: str | None = None
        self._provider_result_id_observed = False
        self._finalized = False
        self._done_marker_observed = False
        self._clock_ms = clock_ms
        self._choices: dict[int, OpenAICompletionChoice] = {}
        self._observed_choices: set[int] = set()
        self._observe_completion = observe_completion
        self._unindexed_output = False
        self._retention = OpenAIStreamRetentionBudget(retention_limits)
        self._primary = self._choice(0)

    def _choice(self, index: int) -> OpenAICompletionChoice:
        choice = self._choices.get(index)
        if choice is None:
            self._retention.reserve_choice()
            self._retention.reserve_json(index)
            choice = OpenAICompletionChoice(
                result_format=self._result_format,
                clock_ms=self._clock_ms,
                collect_tool_calls=self._collect_tool_calls,
                observe_completion=self._observe_completion,
                retention=self._retention,
            )
            self._choices[index] = choice
        return choice

    def feed(self, chunk: StreamChunk) -> None:
        for frame in self._frame_accumulator.feed(chunk):
            self._consume_frame(frame)

    def feed_validated_frame(
        self,
        frame: StreamChunk,
        payloads: tuple[JSONDict, ...],
        *,
        normalized_frame_text: str,
        done_marker_observed: bool,
    ) -> None:
        frames = self._frame_accumulator.feed(frame)
        if len(frames) == 1 and frames[0] == normalized_frame_text:
            self._consume_frame_payloads(payloads, done_marker_observed=done_marker_observed)
        else:
            for accumulated in frames:
                self._consume_frame(accumulated)

    def finalize(self) -> JSONDict:
        if self._finalized:
            return self.build_result_payload()
        self._frame_accumulator.finalize()
        for choice in self._choices.values():
            choice.finalize()
        self._finalized = True
        return self.build_result_payload()

    def _consume_frame(self, frame: str) -> None:
        payloads = parse_openai_sse_frame_payloads(frame)
        self._consume_frame_payloads(
            payloads, done_marker_observed=chunk_contains_done_marker(frame)
        )

    def consume_decoded_frame(self, frame: DecodedSSEBlock) -> None:
        self._consume_frame_payloads(
            require_openai_sse_frame_payloads(frame),
            done_marker_observed=any(event.is_done for event in frame.data_events),
        )

    def _consume_frame_payloads(
        self, payloads: tuple[JSONDict, ...], *, done_marker_observed: bool
    ) -> None:
        self._done_marker_observed = self._done_marker_observed or done_marker_observed
        parsed_error = extract_openai_sse_error_from_payloads(payloads)
        if parsed_error is not None:
            raise_openai_streaming_error(
                parsed_error,
                operation=OPERATION_CONSUME_FRAME,
                provider_id=self._provider_id,
                task_id=self._task_id,
                trace_id=self._trace_id,
                origin=self._error_origin,
            )
        for payload in payloads:
            self._consume_payload(payload)

    def require_terminal_completion(self) -> None:
        if (
            self._done_marker_observed
            or self._observed_choices
            and all(self._choices[index].finish_reason for index in self._observed_choices)
        ):
            return
        raise ModelOutputContractError(
            "The provider disconnected before completing its response. Retry the request.",
            details={"failure_type": "missing_terminal"},
        )

    @property
    def provider_response_observed(self) -> bool:
        return bool(
            self._provider_result_id_observed
            or self._observed_choices
            or self._usage is not None
            or self._done_marker_observed
        )

    def _consume_payload(self, payload: JSONValue) -> None:
        self._retention.reserve_fragment()
        if not isinstance(payload, dict):
            return
        payload_id = payload.get("id")
        if isinstance(payload_id, str) and payload_id:
            self._provider_result_id_observed = True
            if payload_id != self._result_id:
                self._retention.reserve_text(payload_id)
            self._result_id = payload_id
        created_value = payload.get("created")
        if is_strict_int(created_value):
            if created_value != self._result_created_at:
                self._retention.reserve_json(created_value)
            self._result_created_at = int(created_value)
        model_value = payload.get("model")
        if isinstance(model_value, str) and model_value:
            if model_value != self._model:
                self._retention.reserve_text(model_value)
            self._model = model_value
        usage_value = payload.get("usage")
        usage_payload = extract_public_usage_payload(usage_value)
        if usage_payload is not None:
            if usage_payload != self._usage:
                self._retention.reserve_json(usage_payload)
            self._usage = usage_payload
        metrics = parse_response_metrics(payload.get("metrics"))
        if metrics is not None:
            if metrics != self._metrics:
                self._retention.reserve_json(metrics)
            self._metrics = metrics
        choices_value = payload.get("choices")
        if not isinstance(choices_value, list):
            has_output = any(
                field in payload
                for field in (
                    "content",
                    "reasoning_content",
                    "reasoning",
                    "thinking",
                    "tool_calls",
                    "refusal",
                )
            )
            if self._observe_completion and (choices_value is not None or has_output):
                self._unindexed_output = True
            if has_output:
                self._observed_choices.add(0)
                self._primary.consume_unindexed_payload(payload)
            return
        frame_indices: set[int] = set()
        for choice in choices_value:
            if not isinstance(choice, dict):
                raise ModelOutputContractError("The model returned an invalid completion choice.")
            index = choice.get("index", 0)
            if (
                not isinstance(index, int)
                or isinstance(index, bool)
                or index < 0
                or index in frame_indices
            ):
                raise ModelOutputContractError(
                    "The model returned an invalid completion choice index."
                )
            frame_indices.add(index)
            retained_choice = self._choice(index)
            self._observed_choices.add(index)
            retained_choice.consume(choice)

    def completion_evidence(self) -> CompletionEvidence:
        if (
            not self._observe_completion
            or not self._finalized
            or self._observed_choices != {0}
            or self._unindexed_output
        ):
            return CompletionEvidence(None, False, False, True)
        return self._primary.completion_evidence()

    def drain_visible_text_deltas(self) -> tuple[str, ...]:
        return self._primary.text.drain_visible_text_deltas()

    def drain_thinking_text_deltas(self) -> tuple[str, ...]:
        return self._primary.text.drain_thinking_text_deltas()

    def get_visible_text(self) -> str:
        return self._primary.text.get_visible_text()

    def get_thinking_text(self) -> str:
        return self._primary.text.get_thinking_text()

    def get_separate_commentary_text(self) -> str:
        return "".join(self._primary.commentary_text_parts)

    def get_thinking_text_range(self, start: int, end: int) -> str:
        return self._primary.text.get_thinking_text_range(start, end)

    def get_visible_content_char_count(self) -> int:
        return self._primary.text.get_visible_content_char_count()

    def get_thinking_char_count(self) -> int:
        return self._primary.text.get_thinking_char_count()

    def get_thinking_tail_duration_ms(self) -> int:
        return self._primary.text.get_thinking_tail_duration_ms()

    def get_thinking_tail_content_index_before(self) -> int:
        return self._primary.text.get_thinking_tail_content_index_before()

    def drain_thinking_close_events(self) -> int:
        return self._primary.text.drain_thinking_close_events()

    def collects_tool_calls(self) -> bool:
        return self._collect_tool_calls

    def get_tool_calls(self, *, include_arguments: bool = True) -> list[JSONDict]:
        return self._primary.tool_calls.get_tool_calls(include_arguments=include_arguments)

    def drain_completion_token_fragments(self) -> tuple[str, ...]:
        return tuple(
            fragment
            for index in sorted(self._choices)
            for fragment in self._choices[index].drain_completion_token_fragments()
        )

    def get_tool_call_contract_violation_summary(self) -> JSONDict | None:
        for index in sorted(self._choices):
            summary = self._choices[index].tool_calls.get_tool_call_contract_violation_summary()
            if summary is not None:
                return summary if index == 0 else {**summary, "choice_index": index}
        return None

    def get_reported_usage(self) -> JSONDict | None:
        if self._usage is None:
            return None
        return dict(self._usage)

    def drain_new_tool_calls(self) -> list[JSONDict]:
        return self._primary.tool_calls.drain_new_tool_calls()

    def build_result_payload(self, usage: JSONDict | None = None) -> JSONDict:
        choices: list[OpenAIStreamChoicePayload] = []
        for index in sorted(self._observed_choices or {0}):
            choice = self._choice(index)
            choices.append(
                OpenAIStreamChoicePayload(
                    index=index,
                    finish_reason=choice.finish_reason,
                    content=choice.text.get_visible_text(),
                    reasoning_content=choice.text.get_thinking_text(),
                    tool_calls=choice.tool_calls.get_tool_calls(),
                    logprobs=deepcopy(choice.logprobs),
                )
            )
        result = build_openai_stream_result_payload(
            OpenAIStreamResultPayloadInputs(
                result_format=self._result_format,
                result_id=self._result_id,
                result_created_at=self._result_created_at,
                model=self._model,
                choices=choices,
                stored_usage=self._usage,
                override_usage=usage,
            )
        )
        self._result_id = result.result_id
        self._result_created_at = result.result_created_at
        if self._metrics is not None:
            result.payload["metrics"] = deepcopy(self._metrics)
        return result.payload
