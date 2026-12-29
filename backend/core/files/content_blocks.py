"""SoAI - Verified block reads for managed content delivery [backend/core/files/content_blocks.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
import io
from collections.abc import Buffer
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, override

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.concurrency.ttl_cache import TTLCache, TTLCacheDependencies
from core.files.content_errors import FileContentChangedError
from core.files.content_hashing import CONTENT_HASH_BLOCK_BYTES
from core.files.content_verification import (
    require_descriptor_content,
    require_descriptor_snapshot_identity,
)
from core.files.descriptor_reading import read_descriptor_at

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.files.file_identity import FileIdentity

    type FileContentVerificationCache = TTLCache[str, VerifiedContentBlocks]

__all__ = (
    "VerifiedContentBlocks",
    "VerifiedDescriptorReader",
    "build_file_content_verification_cache",
    "read_content_at",
    "require_verified_content_blocks",
    "verify_content_blocks",
)


@dataclass(frozen=True, slots=True)
class VerifiedContentBlocks:
    size_bytes: int
    sha256_blocks: tuple[bytes, ...]


def build_file_content_verification_cache() -> FileContentVerificationCache:
    return TTLCache(TTLCacheDependencies(ttl_seconds=900.0, max_size=256))


def require_verified_content_blocks(
    descriptor: int,
    *,
    expected_size: int,
    expected_sha256: str,
    deadline: MonotonicDeadline | None,
    expected_identity: FileIdentity | None = None,
) -> VerifiedContentBlocks:
    digests: list[bytes] = []
    buffered = bytearray()

    def collect(chunk: bytes) -> None:
        if not buffered and len(chunk) == CONTENT_HASH_BLOCK_BYTES:
            digests.append(hashlib.sha256(chunk).digest())
            return
        buffered.extend(chunk)
        if len(buffered) >= CONTENT_HASH_BLOCK_BYTES:
            digests.append(hashlib.sha256(buffered[:CONTENT_HASH_BLOCK_BYTES]).digest())
            del buffered[:CONTENT_HASH_BLOCK_BYTES]

    require_descriptor_snapshot_identity(descriptor, expected_identity)
    require_descriptor_content(
        descriptor,
        expected_size=expected_size,
        expected_sha256=expected_sha256,
        deadline=deadline,
        on_chunk=collect,
    )
    require_descriptor_snapshot_identity(descriptor, expected_identity)
    if buffered:
        digests.append(hashlib.sha256(buffered).digest())
    return VerifiedContentBlocks(expected_size, tuple(digests))


async def verify_content_blocks(
    descriptor: int,
    *,
    expected_size: int,
    expected_sha256: str,
    pool: BoundedBlockingPool,
    deadline: MonotonicDeadline,
    expected_identity: FileIdentity | None = None,
) -> VerifiedContentBlocks:
    return await run_joined_thread_call(
        partial(
            require_verified_content_blocks,
            descriptor,
            expected_size=expected_size,
            expected_sha256=expected_sha256,
            expected_identity=expected_identity,
            deadline=deadline,
        ),
        task_name="file-content-verification",
        pool=pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
    )


def _read_verified_block(descriptor: int, block: int, content: VerifiedContentBlocks) -> bytes:
    start = block * CONTENT_HASH_BLOCK_BYTES
    expected = min(CONTENT_HASH_BLOCK_BYTES, content.size_bytes - start)
    result = bytearray()
    while len(result) < expected:
        chunk = read_descriptor_at(descriptor, expected - len(result), start + len(result))
        if not chunk:
            raise FileContentChangedError("The file ended before its verified size.")
        result.extend(chunk)
    if hashlib.sha256(result).digest() != content.sha256_blocks[block]:
        raise FileContentChangedError("The file changed during delivery.")
    return bytes(result)


def read_content_at(
    descriptor: int, count: int, offset: int, content: VerifiedContentBlocks | None
) -> bytes:
    if count < 0 or offset < 0:
        raise ValueError("Content read bounds must be nonnegative.")
    if content is None:
        return read_descriptor_at(descriptor, count, offset)
    count = min(count, max(0, content.size_bytes - offset))
    output = bytearray()
    while count:
        index, block_offset = divmod(offset, CONTENT_HASH_BLOCK_BYTES)
        data = _read_verified_block(descriptor, index, content)
        selected = data[block_offset : block_offset + count]
        output.extend(selected)
        offset += len(selected)
        count -= len(selected)
    return bytes(output)


class VerifiedDescriptorReader(io.RawIOBase):
    def __init__(self, descriptor: int, content: VerifiedContentBlocks) -> None:
        super().__init__()
        self._descriptor = descriptor
        self._content = content
        self._position = 0
        self._block_index: int = -1
        self._block = b""

    @override
    def readable(self) -> bool:
        return True

    @override
    def seekable(self) -> bool:
        return True

    @override
    def tell(self) -> int:
        return self._position

    @override
    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_CUR:
            offset += self._position
        elif whence == io.SEEK_END:
            offset += self._content.size_bytes
        elif whence != io.SEEK_SET:
            raise ValueError("Invalid seek origin.")
        if offset < 0:
            raise ValueError("Invalid seek offset.")
        self._position = offset
        return offset

    @override
    def readinto(self, buffer: Buffer, /) -> int:
        target = memoryview(buffer)
        if not target or self._position >= self._content.size_bytes:
            return 0
        index, position = divmod(self._position, CONTENT_HASH_BLOCK_BYTES)
        if index != self._block_index:
            self._block = _read_verified_block(self._descriptor, index, self._content)
            self._block_index = index
        count = min(len(target), len(self._block) - position)
        target[:count] = self._block[position : position + count]
        self._position += count
        return count
