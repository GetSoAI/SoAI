"""SoAI - Scoped media source descriptors [backend/core/media/media_source.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import cancellation_cleanup, deliver_pending_cancellation
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.files.content_errors import FileContentChangedError
from core.files.content_verification import require_descriptor_snapshot_identity
from core.files.document_type_detection import (
    detect_mime_from_descriptor,
    recognize_mp4_mime_from_probe,
)
from core.files.file_identity import FileIdentity
from core.filesystem.open_files import open_regular_file_descriptor_no_symlink
from core.hardware.reservation_exceptions import (
    DISK_RESERVATION_OPERATION_EXCEPTIONS,
    preserve_primary_exception_cleanup_failure,
)

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Callable

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.types.json import JSONDict

__all__ = ("MediaFileSource", "scoped_media_source", "detect_video_source_mime")


@dataclass(frozen=True, slots=True)
class MediaFileSource:
    path: str
    descriptor: int
    identity: FileIdentity
    pool: BoundedBlockingPool | None

    def _require_current(self) -> None:
        require_descriptor_snapshot_identity(self.descriptor, self.identity)
        try:
            current = FileIdentity.from_stat(os.stat(self.path, follow_symlinks=False))
        except FileNotFoundError as error:
            raise FileContentChangedError("The media source was removed.") from error
        if not current.matches_path_snapshot(self.identity):
            raise FileContentChangedError("The media source was replaced or changed.")

    async def verify(self, deadline: MonotonicDeadline) -> None:
        await run_joined_thread_call(
            self._require_current,
            task_name="verify-media-source",
            pool=self.pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )

    def _rewind(self) -> int:
        self._require_current()
        os.lseek(self.descriptor, 0, os.SEEK_SET)
        return self.descriptor

    async def prepare_input(self, deadline: MonotonicDeadline) -> int:
        return await run_joined_thread_call(
            self._rewind,
            task_name="rewind-media-source",
            pool=self.pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )


@asynccontextmanager
async def scoped_media_source(
    path: str,
    *,
    deadline: MonotonicDeadline,
    pool: BoundedBlockingPool | None,
    open_descriptor: Callable[[str], int] = open_regular_file_descriptor_no_symlink,
) -> AsyncGenerator[MediaFileSource]:
    descriptor = await run_joined_thread_call(
        open_descriptor,
        path,
        task_name="open-media-source",
        pool=pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
        cancelled_result_cleanup=os.close,
        cancelled_result_cleanup_pool=pool,
    )
    primary: BaseException | None = None
    try:
        status = await run_joined_thread_call(
            os.fstat,
            descriptor,
            task_name="identify-media-source",
            pool=pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )
        yield MediaFileSource(path, descriptor, FileIdentity.from_stat(status), pool)
    except asyncio.CancelledError as error:
        primary = error
        raise
    except DISK_RESERVATION_OPERATION_EXCEPTIONS as error:
        primary = error
        raise
    finally:
        try:
            await cancellation_cleanup(
                run_joined_thread_call(
                    os.close,
                    descriptor,
                    task_name="close-media-source",
                    pool=pool,
                    retain_resources_until_complete=True,
                ),
                retain_resources_until_complete=True,
            )
        except OSError as error:
            preserve_primary_exception_cleanup_failure(
                primary, error, cleanup_action="Close media source"
            )
    await deliver_pending_cancellation()


async def detect_video_source_mime(
    container: JSONDict,
    descriptor: int,
    path: str,
    pool: BoundedBlockingPool | None,
    deadline: MonotonicDeadline | None = None,
) -> str:
    return (
        recognize_mp4_mime_from_probe(container)
        or await run_joined_thread_call(
            detect_mime_from_descriptor,
            descriptor,
            path,
            task_name="video-source-mime",
            pool=pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )
        or "application/octet-stream"
    )
