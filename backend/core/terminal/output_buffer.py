"""SoAI - Retained decoded terminal output ranges [backend/core/terminal/output_buffer.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from codecs import IncrementalDecoder
from collections import deque
from dataclasses import dataclass, field

from core.terminal.output_text import create_output_decoder, normalize_output_text

__all__ = ("OUTPUT_RETAINED_CHARS", "OutputTextSpan", "TerminalOutputBuffer")

OUTPUT_RETAINED_CHARS: int = 2_000_000
_OUTPUT_CHUNK_CHARS: int = 8192


@dataclass(frozen=True, slots=True)
class OutputTextSpan:
    output: str = ""
    start: int = 0
    end: int = 0


@dataclass(slots=True)
class TerminalOutputBuffer:
    chunks: deque[str] = field(default_factory=deque[str])
    start: int = 0
    end: int = 0
    finished: bool = False
    latest_span: OutputTextSpan = field(default_factory=OutputTextSpan)
    decoder: IncrementalDecoder = field(default_factory=create_output_decoder)

    def append(self, data: bytes, *, final: bool = False) -> OutputTextSpan:
        if self.finished:
            self.latest_span = OutputTextSpan(start=self.end, end=self.end)
            return self.latest_span
        decoded = normalize_output_text(self.decoder.decode(data, final=final))
        self.finished = final
        start = self.end
        self.end += len(decoded)
        if decoded:
            if self.chunks and len(self.chunks[-1]) + len(decoded) <= _OUTPUT_CHUNK_CHARS:
                self.chunks[-1] += decoded
            else:
                self.chunks.append(decoded)
        overflow = self.end - self.start - OUTPUT_RETAINED_CHARS
        while overflow > 0 and self.chunks:
            first = self.chunks.popleft()
            removed = min(overflow, len(first))
            self.start += removed
            overflow -= removed
            if removed < len(first):
                self.chunks.appendleft(first[removed:])
        self.latest_span = OutputTextSpan(decoded, start, self.end)
        return self.latest_span

    def snapshot(self) -> OutputTextSpan:
        return OutputTextSpan("".join(self.chunks), self.start, self.end)

    def read_range(self, start: int, end: int) -> OutputTextSpan:
        retained_start = min(max(start, self.start), self.end)
        retained_end = min(max(end, retained_start), self.end)
        if retained_start == retained_end:
            return OutputTextSpan(start=retained_start, end=retained_end)
        chunk_end = self.end
        parts: list[str] = []
        for chunk in reversed(self.chunks):
            chunk_start = chunk_end - len(chunk)
            if chunk_start < retained_end:
                parts.append(
                    chunk[max(0, retained_start - chunk_start) : retained_end - chunk_start]
                )
            if chunk_start <= retained_start:
                break
            chunk_end = chunk_start
        return OutputTextSpan("".join(reversed(parts)), retained_start, retained_end)
