"""SoAI - MCP read_video frame extraction processor [backend/mcp/tools/read_video_frames.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import cancellation_cleanup, deliver_pending_cancellation
from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.database.operation_status import DatabaseOperationStatusValue
from core.database.write_acceptance import resolve_write_outcome, write_operation_id
from core.errors.exceptions import SoAIError
from core.files.staged_transfer import stage_chunks_to_temp_file
from core.hardware.reservation_claims import claim_reserved_write
from core.media.frame_extraction import extract_video_frame
from core.media.frame_geometry import (
    FrameTarget,
    compute_frame_target,
    compute_frame_timestamps,
)
from core.media.job_storage import ensure_secure_directory, remove_media_file
from core.read_video.operations import (
    ReadVideoFrameCompletion,
    ReadVideoFrameReservation,
)
from core.state.errors import DatabaseUnavailableError
from mcp.tools.read_video_engine_lease import has_live_lease, require_read_video_lease_write

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.path_tree_lock import AsyncPathTreeLock
    from core.database.protocols import DatabaseOperationStatusProtocol
    from core.files.staged_transfer import StagedTransferResult
    from core.hardware.protocols_storage import StorageManagerProtocol
    from core.media.job_storage import MediaJobPaths
    from core.read_video.protocols_database import DatabaseReadVideoJobsProtocol
    from mcp.tools.read_video_config import ReadVideoConfig
    from mcp.tools.read_video_engine_types import ReadVideoExtraction

__all__ = ("ReadVideoFrameJob", "extract_frames")


@dataclass(frozen=True, slots=True)
class ReadVideoFrameJob:
    extraction: ReadVideoExtraction
    stream_index: int
    frames_per_second: float
    source_width: int
    source_height: int
    paths: MediaJobPaths
    display_width: int | None = None
    display_height: int | None = None


def _stage_frame(
    data: bytes,
    job: ReadVideoFrameJob,
    frame_index: int,
    storage_manager: StorageManagerProtocol,
) -> StagedTransferResult:
    ensure_secure_directory(job.paths.frames_dir)
    size = len(data)
    with storage_manager.reserve_disk_space(
        path=job.paths.frames_dir,
        required_bytes=size,
        operation="mcp.tools.read_video.frame_artifact",
        details={"job_id": job.extraction.job_id, "frame_index": frame_index},
    ) as reservation:
        return stage_chunks_to_temp_file(
            (data,),
            temp_dir=job.paths.frames_dir,
            suffix=".jpg",
            expected_size=size,
            max_bytes=size,
            durability="directory",
            on_chunk_write_scope=lambda size_bytes: claim_reserved_write(
                reservation, size_bytes=size_bytes
            ),
        )


async def _extract_one_frame(
    job: ReadVideoFrameJob,
    *,
    frame_index: int,
    timestamp_seconds: float,
    target: FrameTarget,
    jpeg_quality: int,
    timeout_sec: int,
    storage_manager: StorageManagerProtocol,
    repository: DatabaseReadVideoJobsProtocol,
    operation_status: DatabaseOperationStatusProtocol,
    mutation_locks: AsyncPathTreeLock,
    clock: Callable[[], int],
    pool: BoundedBlockingPool | None,
) -> None:
    deadline = deadline_after(timeout_sec)
    data = await extract_video_frame(
        timestamp_seconds=timestamp_seconds,
        target=target,
        jpeg_quality=jpeg_quality,
        deadline=deadline,
        stdin_descriptor=await job.extraction.source.prepare_input(deadline),
        stream_index=job.stream_index,
        executable=job.extraction.executable,
        pool=pool,
        allow_empty=True,
    )
    await job.extraction.source.verify()
    if not data:
        require_read_video_lease_write(
            await repository.fail_frame(
                job.extraction.job_id,
                job.extraction.lease_token,
                frame_index,
                "frame extraction produced no output",
            )
        )
        return
    async with mutation_locks.lock(job.paths.job_root):
        current = await repository.get_job_by_id(job.extraction.job_id)
        require_read_video_lease_write(
            current is not None
            and current.lease_token == job.extraction.lease_token
            and has_live_lease(current, clock())
        )
        await _publish_frame(
            job,
            data=data,
            frame_index=frame_index,
            target=target,
            deadline=deadline,
            storage_manager=storage_manager,
            repository=repository,
            operation_status=operation_status,
            pool=pool,
        )


async def _publish_frame(
    job: ReadVideoFrameJob,
    *,
    data: bytes,
    frame_index: int,
    target: FrameTarget,
    deadline: MonotonicDeadline,
    storage_manager: StorageManagerProtocol,
    repository: DatabaseReadVideoJobsProtocol,
    operation_status: DatabaseOperationStatusProtocol,
    pool: BoundedBlockingPool | None,
) -> None:
    artifact = await run_joined_thread_call(
        _stage_frame,
        data,
        job,
        frame_index,
        storage_manager,
        task_name="stage-video-frame",
        pool=pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
        cancelled_result_cleanup=lambda result: remove_media_file(result.file_path),
        cancelled_result_cleanup_pool=pool,
    )

    async def discard_artifact() -> None:
        await cancellation_cleanup(
            run_joined_thread_call(
                remove_media_file,
                artifact.file_path,
                task_name="discard-unaccepted-video-frame",
                pool=pool,
                retain_resources_until_complete=True,
            ),
            retain_resources_until_complete=True,
        )

    try:
        await deliver_pending_cancellation()
    except asyncio.CancelledError:
        await discard_artifact()
        raise
    size = artifact.size_bytes
    completion = ReadVideoFrameCompletion(
        job_id=job.extraction.job_id,
        frame_index=frame_index,
        artifact_path=artifact.file_path,
        content_type="image/jpeg",
        byte_size=size,
        encoded_chars=((size + 2) // 3) * 4,
        width=target.width,
        height=target.height,
        source_width=job.source_width,
        source_height=job.source_height,
    )

    async def complete_artifact() -> bool:
        try:
            accepted = await repository.complete_frame(completion, job.extraction.lease_token)
        except SoAIError as exception:
            if isinstance(exception, DatabaseUnavailableError) and not write_operation_id(
                exception
            ):
                await discard_artifact()
                raise
            outcome = await resolve_write_outcome(exception, operation_status)
            if outcome is DatabaseOperationStatusValue.COMMITTED:
                if await repository.frame_references_artifact(completion):
                    return True
            await discard_artifact()
            raise
        if not accepted:
            await discard_artifact()
        return accepted

    accepted = await cancellation_cleanup(complete_artifact(), retain_resources_until_complete=True)
    await deliver_pending_cancellation()
    require_read_video_lease_write(accepted)


async def extract_frames(
    job: ReadVideoFrameJob,
    *,
    config: ReadVideoConfig,
    repository: DatabaseReadVideoJobsProtocol,
    operation_status: DatabaseOperationStatusProtocol,
    storage_manager: StorageManagerProtocol,
    on_progress: Callable[[int, int], Awaitable[None]],
    mutation_locks: AsyncPathTreeLock,
    clock: Callable[[], int],
    pool: BoundedBlockingPool | None,
) -> None:
    timestamps = compute_frame_timestamps(
        job.extraction.range_start_seconds,
        job.extraction.range_end_seconds,
        job.frames_per_second,
    )
    total = len(timestamps)
    require_read_video_lease_write(
        await repository.reserve_frames(
            job.extraction.job_id,
            job.extraction.lease_token,
            tuple(
                ReadVideoFrameReservation(frame_index=index, timestamp_seconds=timestamp)
                for index, timestamp in enumerate(timestamps)
            ),
        )
    )
    completed = await repository.get_completed_frame_indices(job.extraction.job_id)
    await on_progress(len(completed), total)
    target = compute_frame_target(
        job.display_width or job.source_width,
        job.display_height or job.source_height,
        config.max_frame_pixels,
    )
    pending = [
        (index, timestamp) for index, timestamp in enumerate(timestamps) if index not in completed
    ]
    page_size = config.frame_page_size
    for batch_start in range(0, len(pending), page_size):
        batch = pending[batch_start : batch_start + page_size]
        for frame_index, timestamp in batch:
            await _extract_one_frame(
                job,
                frame_index=frame_index,
                timestamp_seconds=timestamp,
                target=target,
                jpeg_quality=config.jpeg_quality,
                timeout_sec=config.frame_extraction_timeout_sec,
                storage_manager=storage_manager,
                repository=repository,
                operation_status=operation_status,
                mutation_locks=mutation_locks,
                clock=clock,
                pool=pool,
            )
        done = await repository.count_completed_frames(job.extraction.job_id)
        await on_progress(done, total)
