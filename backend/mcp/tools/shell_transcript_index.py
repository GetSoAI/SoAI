"""SoAI - Sparse shell transcript text checkpoints [backend/mcp/tools/shell_transcript_index.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from codecs import IncrementalDecoder
from dataclasses import dataclass, field

from core.terminal.output_text import create_output_decoder

__all__ = ("ShellTranscriptCheckpoint", "ShellTranscriptIndex")

_CHECKPOINT_BYTES: int = 4096


@dataclass(frozen=True, slots=True)
class ShellTranscriptCheckpoint:
    byte_offset: int = 0
    characters: int = 0
    newlines: int = 0


@dataclass(slots=True)
class ShellTranscriptIndex:
    checkpoints: list[ShellTranscriptCheckpoint] = field(
        default_factory=lambda: [ShellTranscriptCheckpoint()]
    )
    decoder: IncrementalDecoder = field(default_factory=create_output_decoder)
    total_bytes: int = 0
    total_chars: int = 0
    newlines: int = 0
    ends_with_newline: bool = True
    finished: bool = False

    @property
    def total_lines(self) -> int:
        return self.newlines + int(not self.ends_with_newline)

    def append(self, data: bytes) -> None:
        for start in range(0, len(data), _CHECKPOINT_BYTES):
            block = data[start : start + _CHECKPOINT_BYTES]
            self.total_chars += len(self.decoder.decode(block, final=False))
            self.total_bytes += len(block)
            self.newlines += block.count(b"\n")
            self.ends_with_newline = block.endswith(b"\n")
            pending, _state = self.decoder.getstate()
            position = self.total_bytes - len(pending)
            if position - self.checkpoints[-1].byte_offset >= _CHECKPOINT_BYTES:
                self.checkpoints.append(
                    ShellTranscriptCheckpoint(position, self.total_chars, self.newlines)
                )

    def finish(self) -> None:
        if not self.finished:
            self.total_chars += len(self.decoder.decode(b"", final=True))
            self.checkpoints.append(
                ShellTranscriptCheckpoint(self.total_bytes, self.total_chars, self.newlines)
            )
            self.finished = True
