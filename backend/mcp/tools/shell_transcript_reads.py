"""SoAI - Bounded shell transcript snapshot paging [backend/mcp/tools/shell_transcript_reads.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from io import BufferedReader

from core.errors.exceptions import ValidationError
from core.terminal.output_text import (
    create_output_decoder,
    decode_output_prefix,
    is_output_byte_boundary,
)
from core.terminal.shell_output_policy import DEFAULT_SHELL_OUTPUT_CHARS, MAX_SHELL_OUTPUT_CHARS
from core.types.json import JSONDict
from mcp.tools.shell_transcript_index import ShellTranscriptCheckpoint

__all__ = ("ShellTranscriptSnapshot", "build_shell_output_page")


@dataclass(frozen=True, slots=True)
class ShellTranscriptSnapshot:
    file_handle: BufferedReader | None
    checkpoints: Sequence[ShellTranscriptCheckpoint]
    total_bytes: int
    total_lines: int
    truncated: bool
    stream_complete: bool
    checkpoint_count: int = 0

    def line_start(self, index: int) -> int:
        if index <= 0:
            return 0
        if index >= self.total_lines:
            return self.total_bytes
        checkpoint_index = max(
            0,
            bisect_left(
                self.checkpoints,
                index,
                hi=self.checkpoint_count,
                key=lambda entry: entry.newlines,
            )
            - 1,
        )
        checkpoint = self.checkpoints[checkpoint_index]
        remaining = index - checkpoint.newlines
        position = checkpoint.byte_offset
        if self.file_handle is None:
            return self.total_bytes
        self.file_handle.seek(position)
        while remaining > 0 and position < self.total_bytes:
            data = self.file_handle.read(min(8192, self.total_bytes - position))
            if not data:
                break
            count = data.count(b"\n")
            if count >= remaining:
                line_end = -1
                for _line_index in range(remaining):
                    line_end = data.find(b"\n", line_end + 1)
                return position + line_end + 1
            remaining -= count
            position += len(data)
        return self.total_bytes

    def _checkpoint(self, position: int) -> ShellTranscriptCheckpoint:
        index = (
            bisect_right(
                self.checkpoints,
                position,
                hi=self.checkpoint_count,
                key=lambda entry: entry.byte_offset,
            )
            - 1
        )
        return self.checkpoints[index] if index >= 0 else ShellTranscriptCheckpoint()

    def line_number(self, position: int) -> int:
        checkpoint = self._checkpoint(position)
        newlines = checkpoint.newlines
        if self.file_handle is not None and position > checkpoint.byte_offset:
            self.file_handle.seek(checkpoint.byte_offset)
            newlines += self.file_handle.read(position - checkpoint.byte_offset).count(b"\n")
        return max(1, newlines + 1)

    def has_text_at(self, position: int) -> bool:
        if position >= self.total_bytes or self.file_handle is None:
            return False
        self.file_handle.seek(position)
        data = self.file_handle.read(min(4, self.total_bytes - position))
        text, _consumed = decode_output_prefix(
            data,
            max_chars=1,
            final=self.stream_complete and position + len(data) == self.total_bytes,
        )
        return bool(text)

    def character_offset(self, position: int) -> int:
        checkpoint = self._checkpoint(position)
        characters = checkpoint.characters
        if self.file_handle is not None and position > checkpoint.byte_offset:
            self.file_handle.seek(checkpoint.byte_offset)
            decoder = create_output_decoder()
            characters += len(
                decoder.decode(
                    self.file_handle.read(position - checkpoint.byte_offset),
                    final=position < self.total_bytes or self.stream_complete,
                )
            )
        return characters


def build_shell_output_page(
    snapshot: ShellTranscriptSnapshot,
    *,
    start: int,
    limit: int,
    max_chars: int | None = None,
) -> JSONDict:
    if start < 0 or start > snapshot.total_bytes:
        raise ValidationError("Output byte offset is outside the retained transcript.")
    budget = min(MAX_SHELL_OUTPUT_CHARS, max(1, max_chars or DEFAULT_SHELL_OUTPUT_CHARS))
    line_number = snapshot.line_number(start)
    line_end = snapshot.line_start(min(snapshot.total_lines, line_number + limit - 1))
    end = min(line_end, start + budget * 4 + 4)
    raw = b""
    if snapshot.file_handle is not None and end > start:
        if start:
            lookbehind = max(0, start - 3)
            snapshot.file_handle.seek(lookbehind)
            boundary = snapshot.file_handle.read(min(snapshot.total_bytes - lookbehind, 7))
            if not is_output_byte_boundary(boundary, start - lookbehind):
                raise ValidationError("Output byte offset splits a UTF-8 character.")
        snapshot.file_handle.seek(start)
        raw = snapshot.file_handle.read(end - start)
    output, consumed = decode_output_prefix(
        raw,
        max_chars=budget,
        final=end == snapshot.total_bytes and snapshot.stream_complete,
    )
    next_position = start + consumed
    readable_remaining = snapshot.has_text_at(next_position)
    next_line = snapshot.line_number(next_position) if readable_remaining else None
    return {
        "output": output,
        "offset": line_number,
        "limit": limit,
        "returned_lines": output.count("\n") + int(bool(output) and not output.endswith("\n")),
        "total_lines": snapshot.total_lines,
        "next_offset": next_line,
        "has_more": readable_remaining,
        "output_offset_bytes": start,
        "next_output_offset_bytes": next_position,
        "output_offset_chars": snapshot.character_offset(start),
        "next_output_offset_chars": snapshot.character_offset(next_position),
        "transcript_truncated": snapshot.truncated,
    }
