"""SoAI - OpenAI SSE meaningful-progress detection [backend/core/openai/sse_progress.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from itertools import chain
from typing import TYPE_CHECKING

from core.openai.sse_block_decoder import decode_openai_sse_block
from core.openai.sse_frame_accumulator import OpenAISSEFrameAccumulator

if TYPE_CHECKING:
    from collections.abc import Iterator

    from core.openai.sse_block_decoder import DecodedSSEBlock

__all__ = ("OpenAISSEProgressDetector",)


class OpenAISSEProgressDetector:
    def __init__(self) -> None:
        self._frame_accumulator = OpenAISSEFrameAccumulator()

    def consume(self, chunk: bytes) -> tuple[Iterator[DecodedSSEBlock], bool]:
        frames = map(decode_openai_sse_block, self._frame_accumulator.feed(chunk))
        prefix: list[DecodedSSEBlock] = []
        for frame in frames:
            prefix.append(frame)
            if frame.data_events:
                return chain(prefix, frames), True
        return iter(prefix), False

    def require_complete_frame_size(self, frame_bytes: bytes) -> None:
        self._frame_accumulator.require_complete_frame_size(frame_bytes)

    def finalize(self) -> None:
        self._frame_accumulator.finalize()
