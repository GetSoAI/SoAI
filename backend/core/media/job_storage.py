"""SoAI - Media job scratch storage ownership [backend/core/media/job_storage.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import cancellation_cleanup, deliver_pending_cancellation
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.config.protocols import ConfigProtocol
from core.files.upload_policy import resolve_temp_directory_runtime
from core.filesystem.open_files import create_binary_owner_only
from core.hardware.reservation_exceptions import (
    DISK_RESERVATION_OPERATION_EXCEPTIONS,
    preserve_primary_exception_cleanup_failure,
)

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator
    from io import BufferedWriter

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline

__all__ = (
    "MediaJobPaths",
    "build_media_job_paths",
    "build_media_scratch_directory",
    "ensure_secure_directory",
    "remove_media_file",
    "scoped_media_output",
)


@dataclass(frozen=True, slots=True)
class MediaJobPaths:
    job_root: str
    frames_dir: str


async def build_media_job_paths(
    config: ConfigProtocol, namespace: str, job_id: str
) -> MediaJobPaths:
    temp_root = await asyncio.to_thread(os.path.realpath, resolve_temp_directory_runtime(config))
    job_root = os.path.join(temp_root, namespace, "jobs", job_id)
    return MediaJobPaths(
        job_root=job_root,
        frames_dir=os.path.join(job_root, "frames"),
    )


def build_media_scratch_directory(job_paths: MediaJobPaths, scope_id: str) -> str:
    return os.path.join(job_paths.job_root, "scratch", scope_id)


def ensure_secure_directory(path: str) -> None:
    os.makedirs(path, mode=0o700, exist_ok=True)


def remove_media_file(path: str) -> bool:
    try:
        os.remove(path)
    except FileNotFoundError:
        return False
    return True


_OUTPUT_FAILURES: tuple[type[BaseException], ...] = (
    asyncio.CancelledError,
    *DISK_RESERVATION_OPERATION_EXCEPTIONS,
)


@asynccontextmanager
async def scoped_media_output(
    path: str, *, pool: BoundedBlockingPool | None, deadline: MonotonicDeadline | None
) -> AsyncGenerator[BufferedWriter]:
    output = await run_joined_thread_call(
        create_binary_owner_only,
        path,
        task_name="open-media-output",
        pool=pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
        cancelled_result_cleanup=lambda handle: handle.close(),
        cancelled_result_cleanup_pool=pool,
    )
    primary: BaseException | None = None
    try:
        yield output
    except _OUTPUT_FAILURES as error:
        primary = error
        raise
    finally:
        try:
            await cancellation_cleanup(
                run_joined_thread_call(
                    output.close,
                    task_name="close-media-output",
                    pool=pool,
                    retain_resources_until_complete=True,
                ),
                retain_resources_until_complete=True,
            )
        except DISK_RESERVATION_OPERATION_EXCEPTIONS as error:
            preserve_primary_exception_cleanup_failure(
                primary, error, cleanup_action="Close media output"
            )
    await deliver_pending_cancellation()
