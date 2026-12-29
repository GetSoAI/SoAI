"""SoAI - Bounded byte batching with receive progress [backend/core/streaming/byte_chunks.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator

from core.validation.strict_numbers import require_positive_int_strict

__all__ = ("ByteChunkBuffer", "iter_batched_byte_chunks")


class ByteChunkBuffer:
    def __init__(self, chunk_size: int) -> None:
        self._chunk_size = require_positive_int_strict(
            chunk_size, error_message="Chunk size must be positive."
        )
        self._pending = bytearray()

    def append(self, chunk: bytes) -> Iterator[bytes]:
        offset = 0
        while offset < len(chunk):
            consumed = min(self._chunk_size - len(self._pending), len(chunk) - offset)
            self._pending.extend(chunk[offset : offset + consumed])
            offset += consumed
            if len(self._pending) == self._chunk_size:
                yield self.finish()

    def finish(self) -> bytes:
        chunk = bytes(self._pending)
        self._pending.clear()
        return chunk


def iter_batched_byte_chunks(
    chunks: Iterable[bytes],
    *,
    chunk_size: int,
    on_progress: Callable[[int], None] | None = None,
) -> Iterator[bytes]:
    batches = ByteChunkBuffer(chunk_size)
    received_bytes = 0
    for chunk in chunks:
        if not chunk:
            continue
        received_bytes += len(chunk)
        if on_progress is not None:
            on_progress(received_bytes)
        yield from batches.append(chunk)
    if remaining := batches.finish():
        yield remaining
