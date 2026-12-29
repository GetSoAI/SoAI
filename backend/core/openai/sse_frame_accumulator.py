"""SoAI - Strict OpenAI SSE frame accumulation [backend/core/openai/sse_frame_accumulator.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.config.byte_sizes import MIB_BYTES
from core.errors.exceptions import ModelOutputContractError, StateError, ValidationError
from core.openai.stream_chunk_bytes import coerce_stream_chunk_to_bytes

if TYPE_CHECKING:
    from collections.abc import Iterator

    from core.streaming.stream_chunk import StreamChunk

__all__ = ("OpenAISSEFrameAccumulator",)


class OpenAISSEFrameAccumulator:
    __slots__ = (
        "_buffer_limit_bytes",
        "_finalized",
        "_pending_bytes",
        "_pending_carriage_return",
    )

    def __init__(self, *, buffer_limit_bytes: int = MIB_BYTES) -> None:
        if (
            isinstance(buffer_limit_bytes, bool)
            or not isinstance(buffer_limit_bytes, int)
            or buffer_limit_bytes <= 0
        ):
            raise ValidationError("OpenAI SSE buffer limit must be a positive integer.")
        self._buffer_limit_bytes = buffer_limit_bytes
        self._finalized = False
        self._pending_bytes = bytearray()
        self._pending_carriage_return = False

    def feed(self, chunk: StreamChunk) -> tuple[str, ...]:
        return tuple(self.iter_frames(chunk))

    def iter_frames(self, chunk: StreamChunk) -> Iterator[str]:
        if self._finalized:
            raise StateError("OpenAI SSE frame accumulator is already finalized.")
        chunk_bytes = coerce_stream_chunk_to_bytes(chunk)
        normalized_bytes, pending_carriage_return = _normalize_line_endings(
            chunk_bytes,
            pending_carriage_return=self._pending_carriage_return,
        )
        if b"\n\n" not in normalized_bytes and not (
            self._pending_bytes.endswith(b"\n") and normalized_bytes.startswith(b"\n")
        ):
            trailing_newline = (normalized_bytes or self._pending_bytes).endswith(b"\n")
            self._require_size(len(self._pending_bytes) + len(normalized_bytes) - trailing_newline)
            self._pending_bytes.extend(normalized_bytes)
            self._pending_carriage_return = pending_carriage_return
            return
        candidate = bytearray(self._pending_bytes)
        candidate.extend(normalized_bytes)
        consumed_offset = 0
        search_offset = max(0, len(self._pending_bytes) - 1)
        while True:
            delimiter_index = candidate.find(b"\n\n", search_offset)
            if delimiter_index < 0:
                break
            frame_size = delimiter_index - consumed_offset
            self._require_size(frame_size)
            frame_bytes = bytes(candidate[consumed_offset:delimiter_index]) + b"\n\n"
            try:
                frame = frame_bytes.decode("utf-8")
            except UnicodeDecodeError as exception:
                raise ModelOutputContractError(
                    "OpenAI SSE frame contains invalid UTF-8.",
                    details={"failure_type": "invalid_utf8"},
                    cause=exception,
                ) from exception
            consumed_offset = delimiter_index + 2
            search_offset = consumed_offset
            yield frame
        remainder = candidate[consumed_offset:]
        self._require_size(len(remainder) - remainder.endswith(b"\n"))
        self._pending_bytes = remainder
        self._pending_carriage_return = pending_carriage_return

    def _require_size(self, size: int) -> None:
        if size > self._buffer_limit_bytes:
            raise ModelOutputContractError(
                "OpenAI SSE frame exceeded the pending buffer limit.",
                details={
                    "buffer_limit_bytes": self._buffer_limit_bytes,
                    "failure_type": "frame_too_large",
                },
            )

    def require_complete_frame_size(self, frame_bytes: bytes) -> None:
        self._require_size(len(frame_bytes) - 2)

    def finalize(self) -> None:
        if self._finalized:
            return
        if self._pending_bytes:
            try:
                self._pending_bytes.decode("utf-8")
            except UnicodeDecodeError as exception:
                raise ModelOutputContractError(
                    "OpenAI SSE stream ended with invalid UTF-8.",
                    details={"failure_type": "invalid_utf8"},
                    cause=exception,
                ) from exception
            raise ModelOutputContractError(
                "OpenAI SSE stream ended with an unterminated frame.",
                details={"failure_type": "unterminated_frame"},
            )
        self._pending_bytes.clear()
        self._pending_carriage_return = False
        self._finalized = True

    def pending_byte_count(self) -> int:
        return len(self._pending_bytes)


def _normalize_line_endings(
    chunk_bytes: bytes,
    *,
    pending_carriage_return: bool,
) -> tuple[bytes, bool]:
    if not chunk_bytes:
        return (b"", pending_carriage_return)
    if pending_carriage_return and chunk_bytes.startswith(b"\n"):
        chunk_bytes = chunk_bytes[1:]
    return (
        chunk_bytes.replace(b"\r\n", b"\n").replace(b"\r", b"\n"),
        chunk_bytes.endswith(b"\r"),
    )
