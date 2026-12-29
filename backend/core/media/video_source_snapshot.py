"""SoAI - Independently seekable descriptors for video conversion [backend/core/media/video_source_snapshot.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from contextlib import ExitStack
from typing import TYPE_CHECKING

from core.concurrency.cancellation import check_cancellation_deadline
from core.errors.exceptions import PayloadTooLargeError, ValidationError
from core.files.content_snapshot import iter_snapshot_chunks
from core.files.content_verification import require_descriptor_snapshot_identity
from core.files.file_identity import FileIdentity
from core.files.staged_transfer import write_chunks_to_descriptor
from core.files.temp_files import create_secure_temp_file_descriptor
from core.files.windows_handle_operations import reopen_windows_file_descriptor_for_reading
from core.filesystem.descriptor_io import open_descriptor
from core.hardware.reservation_claims import claim_reserved_write
from core.platform.os import is_linux, is_windows

if TYPE_CHECKING:
    from collections.abc import Iterator
    from threading import Event

    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.hardware.protocols_storage import DiskSpaceReservationProviderProtocol

__all__ = ("open_video_source_snapshot", "require_video_source_identity")

_OPERATION = "Video conversion"


def require_video_source_identity(descriptor: int, input_bytes: int) -> FileIdentity:
    try:
        identity = FileIdentity.from_stat(os.fstat(descriptor))
        if not identity.is_regular_file or not identity.size:
            raise ValidationError("Video conversion requires a nonempty regular-file snapshot.")
        os.read(descriptor, 0)
    except (OSError, OverflowError) as error:
        raise ValidationError("Video conversion requires a readable seekable snapshot.") from error
    if identity.size > input_bytes:
        raise PayloadTooLargeError("The video exceeds the permitted input byte limit.")
    return identity


def open_video_source_snapshot(
    descriptor: int,
    identity: FileIdentity,
    *,
    directory: str,
    storage: DiskSpaceReservationProviderProtocol,
    cancellation: CancellationTokenProtocol,
    deadline: MonotonicDeadline,
    stopped: Event,
) -> int:
    check_cancellation_deadline(stopped, deadline, operation=_OPERATION)
    if is_linux() or is_windows():
        source = (
            reopen_windows_file_descriptor_for_reading(descriptor)
            if is_windows()
            else open_descriptor(f"/proc/self/fd/{descriptor}", os.O_RDONLY | os.O_NONBLOCK)
        )
        with ExitStack() as opened:
            opened.callback(os.close, source)
            require_descriptor_snapshot_identity(source, identity)
            opened.pop_all()
        return source

    def chunks() -> Iterator[bytes]:
        for chunk in iter_snapshot_chunks(descriptor, identity, cancellation, deadline):
            check_cancellation_deadline(stopped, deadline, operation=_OPERATION)
            yield chunk

    source, path = create_secure_temp_file_descriptor(
        directory=directory, prefix="source-", suffix=""
    )
    with ExitStack() as opened:
        opened.callback(os.close, source)
        os.unlink(path)
        with storage.reserve_disk_space(
            path=directory, required_bytes=identity.size, operation=_OPERATION
        ) as reservation:
            write_chunks_to_descriptor(
                source,
                chunks(),
                on_chunk_write_scope=lambda size: claim_reserved_write(
                    reservation, size_bytes=size
                ),
                expected_size=identity.size,
            )
        opened.pop_all()
    return source
