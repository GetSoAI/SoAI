"""SoAI - Bounded descriptor content authority verification [backend/core/files/content_verification.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.files.content_errors import FileContentChangedError
from core.files.content_hashing import hash_descriptor_content
from core.files.content_snapshot import iter_snapshot_chunks
from core.files.file_identity import FileIdentity
from core.filesystem.open_files import open_regular_binary_no_symlink
from core.validation.strict_numbers import require_non_negative_int_strict

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.database_types import FileCatalogRecordWithPath

__all__ = (
    "require_catalog_file_content",
    "require_descriptor_content",
    "require_descriptor_snapshot_identity",
    "verify_descriptor_content",
    "read_verified_descriptor_bytes",
)


def require_descriptor_snapshot_identity(descriptor: int, expected: FileIdentity | None) -> None:
    if expected is not None and not expected.matches_descriptor_snapshot(
        FileIdentity.from_stat(os.fstat(descriptor))
    ):
        raise FileContentChangedError("The file changed during delivery.")


def _require_descriptor_size(descriptor: int, expected_size: int) -> FileIdentity:
    identity = FileIdentity.from_stat(os.fstat(descriptor))
    if not identity.is_regular_file or identity.size != expected_size:
        raise FileContentChangedError("The file no longer has its accepted type or size.")
    return identity


def read_verified_descriptor_bytes(
    descriptor: int,
    *,
    expected_size: int,
    expected_sha256: str,
    maximum_bytes: int,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
) -> bytes:
    require_non_negative_int_strict(
        maximum_bytes, error_message="Verified read byte limit must be nonnegative."
    )
    if expected_size > maximum_bytes:
        raise FileContentChangedError("The file exceeds the permitted verified read size.")
    check_cancellation_deadline(
        cancellation.thread_event, deadline, operation="file-content-delivery"
    )
    identity = _require_descriptor_size(descriptor, expected_size)
    content = b"".join(iter_snapshot_chunks(descriptor, identity, cancellation, deadline))
    if len(content) != expected_size or hashlib.sha256(content).hexdigest() != expected_sha256:
        raise FileContentChangedError("The file changed while its delivery snapshot was read.")
    check_cancellation_deadline(
        cancellation.thread_event, deadline, operation="file-content-delivery"
    )
    return content


def require_descriptor_content(
    descriptor: int,
    *,
    expected_size: int,
    expected_sha256: str,
    cancellation: CancellationTokenProtocol | None = None,
    deadline: MonotonicDeadline | None = None,
    on_chunk: Callable[[bytes], None] | None = None,
) -> FileIdentity:
    if cancellation is not None:
        cancellation.raise_if_cancelled()
    before = _require_descriptor_size(descriptor, expected_size)
    content = hash_descriptor_content(
        descriptor,
        maximum_bytes=expected_size,
        check_cancellation=cancellation.raise_if_cancelled if cancellation is not None else None,
        deadline=deadline,
        on_chunk=on_chunk,
    )
    after = FileIdentity.from_stat(os.fstat(descriptor))
    if (
        content.size_bytes != expected_size
        or content.sha256_hex != expected_sha256
        or not before.matches_descriptor_snapshot(after)
    ):
        raise FileContentChangedError("The file no longer matches its accepted content.")
    if cancellation is not None:
        cancellation.raise_if_cancelled()
    return after


def require_catalog_file_content(
    record: FileCatalogRecordWithPath,
    *,
    storage_root: str | None = None,
    deadline: MonotonicDeadline | None = None,
    on_chunk: Callable[[bytes], None] | None = None,
) -> None:
    with open_regular_binary_no_symlink(record["file_path"], storage_root=storage_root) as handle:
        require_descriptor_content(
            handle.fileno(),
            expected_size=record["size_bytes"],
            expected_sha256=record["content_sha256"],
            deadline=deadline,
            on_chunk=on_chunk,
        )


async def verify_descriptor_content(
    descriptor: int,
    *,
    expected_size: int,
    expected_sha256: str,
    pool: BoundedBlockingPool,
    deadline: MonotonicDeadline,
    on_chunk: Callable[[bytes], None] | None = None,
) -> FileIdentity:
    return await run_joined_thread_call(
        partial(
            require_descriptor_content,
            descriptor,
            expected_size=expected_size,
            expected_sha256=expected_sha256,
            deadline=deadline,
            on_chunk=on_chunk,
        ),
        task_name="file-content-verification",
        pool=pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
    )
