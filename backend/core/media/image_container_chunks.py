"""SoAI - Bounded chunk traversal for PNG and WebP containers [backend/core/media/image_container_chunks.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

from core.concurrency.cancellation import check_cancellation_deadline
from core.errors.exceptions import ValidationError

if TYPE_CHECKING:
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol

__all__ = (
    "InvalidPngColorMetadataError",
    "PNG_COLOR_CHUNKS",
    "iter_image_container_chunks",
    "read_png_color_chunks",
)

PNG_COLOR_CHUNKS = ((b"gAMA", 4), (b"cHRM", 32), (b"sRGB", 1), (b"cICP", 4))
_PNG_COLOR_SCAN_CHUNK_BATCH_SIZE = 256
_INVALID_PNG_COLOR_MESSAGE = "The image contains invalid PNG color metadata."


class InvalidPngColorMetadataError(ValidationError):
    __slots__ = ()


def iter_image_container_chunks(
    data: bytes, *, webp: bool
) -> Iterator[tuple[bytes, int, int, int, int]]:
    position = 12 if webp else 8
    while position < len(data):
        header = data[position : position + 8]
        if len(header) != 8:
            raise ValidationError("The generated image has a truncated chunk header.")
        name = header[:4] if webp else header[4:]
        length = int.from_bytes(header[4:], "little") if webp else int.from_bytes(header[:4], "big")
        body = position + 8
        end = body + length
        next_position = end + (length % 2 if webp else 4)
        if next_position > len(data):
            raise ValidationError("The generated image has a truncated chunk.")
        yield name, position, body, end, next_position
        position = next_position


def _valid_png_color_payload(name: bytes, payload: bytes) -> bool:
    match name:
        case b"sRGB":
            return payload[0] <= 3
        case b"cICP":
            return payload[2] == 0 and payload[3] <= 1
        case b"gAMA":
            return any(payload)
        case _:
            return True


def read_png_color_chunks(
    data: bytes,
    *,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
    operation: str,
) -> tuple[tuple[bytes, bytes], ...]:
    chunks: dict[bytes, bytes] = {}
    cancellation_event = cancellation.thread_event
    for index, (name, _, body, end, _) in enumerate(iter_image_container_chunks(data, webp=False)):
        if index % _PNG_COLOR_SCAN_CHUNK_BATCH_SIZE == 0:
            check_cancellation_deadline(cancellation_event, deadline, operation=operation)
        if name == b"IDAT":
            break
        for color_chunk, size in PNG_COLOR_CHUNKS:
            if name != color_chunk:
                continue
            if name in chunks or end - body != size:
                raise InvalidPngColorMetadataError(_INVALID_PNG_COLOR_MESSAGE)
            payload = data[body:end]
            if not _valid_png_color_payload(name, payload):
                raise InvalidPngColorMetadataError(_INVALID_PNG_COLOR_MESSAGE)
            chunks[name] = payload
            break
    check_cancellation_deadline(cancellation_event, deadline, operation=operation)
    return tuple(chunks.items())
