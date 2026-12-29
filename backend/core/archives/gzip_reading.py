"""SoAI - Bounded verified gzip member decoding and header metadata [backend/core/archives/gzip_reading.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import zlib
from typing import TYPE_CHECKING

from core.archives.zstandard_reading import ArchiveCompressionError
from core.files.staged_transfer import STAGED_TRANSFER_CHUNK_SIZE

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from io import BufferedReader

__all__ = ("read_gzip_members",)

_HEADER_BYTES = 10
_HEADER_MAGIC = b"\x1f\x8b\x08"
_METADATA_FLAGS = 0x1C


def read_gzip_members(
    source: BufferedReader, checkpoint: Callable[[], None]
) -> Iterator[tuple[bytes, bool]]:
    pending = source.read(STAGED_TRANSFER_CHUNK_SIZE)
    if not pending:
        raise ArchiveCompressionError("The gzip stream is empty.")
    while pending:
        checkpoint()
        if len(pending) < _HEADER_BYTES:
            pending += source.read(_HEADER_BYTES - len(pending))
        if len(pending) < _HEADER_BYTES or not pending.startswith(_HEADER_MAGIC):
            raise ArchiveCompressionError("The gzip stream contains an invalid member header.")
        if pending[3] & _METADATA_FLAGS or any(pending[4:8]):
            yield b"", True
        decoder = zlib.decompressobj(wbits=31)
        while True:
            checkpoint()
            decoded = decoder.decompress(pending, STAGED_TRANSFER_CHUNK_SIZE)
            if decoded:
                yield decoded, False
            if decoder.eof:
                pending = decoder.unused_data
                break
            pending = decoder.unconsumed_tail
            if not pending and len(decoded) < STAGED_TRANSFER_CHUNK_SIZE:
                pending = source.read(STAGED_TRANSFER_CHUNK_SIZE)
                if not pending:
                    raise ArchiveCompressionError("The gzip member ended before its checksum.")
        pending = _next_member(source, pending, checkpoint)


def _next_member(source: BufferedReader, pending: bytes, checkpoint: Callable[[], None]) -> bytes:
    while not (member := pending.lstrip(b"\0")):
        checkpoint()
        pending = source.read(STAGED_TRANSFER_CHUNK_SIZE)
        if not pending:
            return b""
    return member
