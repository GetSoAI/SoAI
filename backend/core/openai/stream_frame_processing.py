"""SoAI - OpenAI stream frame processing primitives [backend/core/openai/stream_frame_processing.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.openai.sse_events import chunk_contains_done_marker, strip_done_marker_lines
from core.openai.sse_frame_payloads import (
    parse_openai_sse_frame_payloads,
    require_openai_sse_frame_payloads,
)

if TYPE_CHECKING:
    from core.openai.sse_block_decoder import DecodedSSEBlock

__all__ = (
    "OpenAIStreamFrame",
    "process_openai_stream_frame",
)


@dataclass(frozen=True, slots=True)
class OpenAIStreamFrame:
    text: str
    filtered_text: str
    done_marker_observed: bool
    stream_id: str | None
    stream_object: str | None


def process_openai_stream_frame(
    frame_text: str,
    *,
    decoded_frame: DecodedSSEBlock | None = None,
) -> OpenAIStreamFrame:
    try:
        payloads = (
            require_openai_sse_frame_payloads(decoded_frame)
            if decoded_frame is not None
            else parse_openai_sse_frame_payloads(frame_text) if frame_text else ()
        )
    finally:
        del decoded_frame
    stream_id: str | None = None
    stream_object: str | None = None
    for payload in payloads:
        candidate_id = payload.get("id")
        candidate_object = payload.get("object")
        if stream_id is None and isinstance(candidate_id, str) and candidate_id:
            stream_id = candidate_id
        if stream_object is None and isinstance(candidate_object, str) and candidate_object:
            stream_object = candidate_object
    done_marker_observed = chunk_contains_done_marker(frame_text)
    filtered_text = strip_done_marker_lines(frame_text) if done_marker_observed else frame_text
    return OpenAIStreamFrame(
        text=frame_text,
        filtered_text=filtered_text,
        done_marker_observed=done_marker_observed,
        stream_id=stream_id if stream_id else None,
        stream_object=stream_object if stream_object else None,
    )
