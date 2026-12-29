"""SoAI - Bounded byte-stream consumption [backend/core/streaming/bounded_stream.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import AsyncIterable, AsyncIterator
from typing import TYPE_CHECKING

from core.concurrency.async_iterators import close_async_iterator_if_supported
from core.errors.exceptions import PayloadTooLargeError
from core.openai.stream_chunk_bytes import coerce_stream_chunk_to_bytes
from core.streaming.byte_chunks import ByteChunkBuffer

if TYPE_CHECKING:
    from core.streaming.stream_chunk import StreamChunk

__all__ = ("bounded_byte_stream",)


async def bounded_byte_stream(
    source: AsyncIterable[StreamChunk], *, maximum_bytes: int, batch_bytes: int | None = None
) -> AsyncIterator[bytes]:
    batches = ByteChunkBuffer(batch_bytes) if batch_bytes is not None else None
    iterator = aiter(source)
    consumed = 0
    try:
        async for chunk in iterator:
            byte_count = chunk.nbytes if isinstance(chunk, memoryview) else len(chunk)
            if consumed + byte_count <= maximum_bytes:
                encoded = coerce_stream_chunk_to_bytes(chunk)
                consumed += len(encoded)
                if consumed <= maximum_bytes:
                    if batches is None:
                        yield encoded
                    else:
                        for batch in batches.append(encoded):
                            yield batch
                    continue
            failure = PayloadTooLargeError("The model response exceeded its operation byte limit.")
            failure.public_message = "The model response exceeded its byte limit. Split the source or select another model, then retry."
            raise failure
        if batches is not None and (remaining := batches.finish()):
            yield remaining
    finally:
        await close_async_iterator_if_supported(iterator)
