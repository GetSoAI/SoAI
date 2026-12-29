"""SoAI - StreamEndEvent processing for OpenAI SSE [backend/features/api/streaming/openai_stream_generator/end_event_processing.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

from core.errors.exceptions import ModelOutputContractError
from core.events.types_models_streaming import StreamEndEvent
from core.openai.sse_frames import sse_done_chunk
from core.openai.streaming_usage import build_openai_usage_chunk_bytes
from core.openai.usage.serialization import extract_public_usage_payload
from core.streaming.protocols import StreamGeneratorStateProtocol
from features.api.streaming.openai_stream_generator.runtime_state import (
    OpenAIStreamRuntimeState,
)
from features.api.streaming.openai_stream_generator.stream_abort import (
    OpenAIStreamAbortRequested,
)

if TYPE_CHECKING:
    from core.types.json import JSONValue

__all__ = (
    "finalize_openai_stream_frames",
    "iter_stream_bytes_from_end_event",
    "resolve_public_usage_chunk",
)

CANONICAL_USAGE_UNAVAILABLE_MESSAGE = "Canonical stream usage is unavailable."


def finalize_openai_stream_frames(state: OpenAIStreamRuntimeState) -> None:
    try:
        state.chunk_accumulator.finalize()
    except ModelOutputContractError as exception:
        state.is_stream_successful = False
        state.abort_stream = True
        raise OpenAIStreamAbortRequested(
            "Provider ended stream with an incomplete OpenAI SSE frame.",
            "invalid_stream_error",
        ) from exception


def resolve_public_usage_chunk(
    state: OpenAIStreamRuntimeState,
    *,
    include_usage: bool,
    model: str | None,
    reported_usage: JSONValue,
) -> bytes | None:
    if state.is_done_sent:
        return None
    projection = state.public_usage_projection
    if projection is not None:
        if not projection.include_usage:
            return None
        usage_chunk = projection.commit_terminal_usage_frame(
            reported_usage,
            stream_id_hint=state.stream_id,
            model_hint=model,
        )
        if usage_chunk is None:
            state.is_stream_successful = False
            raise OpenAIStreamAbortRequested(CANONICAL_USAGE_UNAVAILABLE_MESSAGE, "server_error")
        return usage_chunk
    if not include_usage:
        return None
    public_usage = extract_public_usage_payload(reported_usage)
    if public_usage is None:
        public_usage = state.withheld_provider_usage
    if public_usage is None:
        return None
    return build_openai_usage_chunk_bytes(
        public_usage=public_usage,
        stream_id=state.stream_id,
        object_type=state.stream_object or "chat.completion.chunk",
        model=model,
    )


def iter_stream_bytes_from_end_event(
    end_event: StreamEndEvent,
    state: OpenAIStreamRuntimeState,
    *,
    include_usage: bool,
    model: str | None,
    emit_done_marker: bool,
    stream_result_state: StreamGeneratorStateProtocol | None,
) -> Iterator[bytes]:
    done_chunk = sse_done_chunk()
    finalize_openai_stream_frames(state)
    if stream_result_state is not None and isinstance(end_event.usage, dict):
        stream_result_state.usage = dict(end_event.usage)
    usage_chunk = resolve_public_usage_chunk(
        state,
        include_usage=include_usage,
        model=model,
        reported_usage=end_event.usage,
    )
    if state.stream_transcript is not None:
        result_payload = state.stream_transcript.finalize()
        try:
            if stream_result_state is not None:
                if state.is_stream_successful:
                    stream_result_state.payload = result_payload
                else:
                    stream_result_state.partial_payload = result_payload
        finally:
            del result_payload
    if usage_chunk is not None:
        yield usage_chunk
    if emit_done_marker and not state.is_done_sent:
        yield done_chunk
        state.is_done_sent = True
