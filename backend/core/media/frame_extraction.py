"""SoAI - Bounded video frame extraction [backend/core/media/frame_extraction.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import SoAITimeoutError
from core.files.staged_transfer import STAGED_TRANSFER_CHUNK_SIZE
from core.hardware.reserved_writes import write_reserved_bytes
from core.media.ffmpeg_arguments import build_ffmpeg_extraction_prefix
from core.media.frame_geometry import map_jpeg_quality_to_ffmpeg_qscale
from core.media.job_storage import scoped_media_output
from core.media.process_runtime import (
    build_media_process_error,
    require_media_process_success,
    resolve_managed_media_executable,
)
from core.system.async_process_capture import run_argv_capture_bytes_async

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Mapping

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.hardware.protocols_storage import DiskSpaceReservationProviderProtocol
    from core.media.frame_geometry import FrameTarget
    from core.types.json import JSONValue

__all__ = ("extract_video_frame", "extract_video_frame_to_file")


async def extract_video_frame(
    *,
    timestamp_seconds: float,
    target: FrameTarget,
    jpeg_quality: int,
    deadline: MonotonicDeadline,
    stdin_descriptor: int,
    stream_index: int,
    executable: str | None = None,
    pool: BoundedBlockingPool | None = None,
    allow_empty: bool = False,
    stdout_sink: Callable[[bytes], Awaitable[None]] | None = None,
) -> bytes:
    program = executable or await resolve_managed_media_executable("ffmpeg", deadline=deadline)
    scale = f"scale={target.width}:{target.height}:flags=bilinear,setsar=1"
    result = await run_argv_capture_bytes_async(
        (
            *build_ffmpeg_extraction_prefix(timestamp_seconds, executable=program),
            "-xerror",
            "-map",
            f"0:{stream_index}",
            "-frames:v",
            "1",
            "-vf",
            scale,
            "-q:v",
            str(map_jpeg_quality_to_ffmpeg_qscale(jpeg_quality)),
            "-c:v",
            "mjpeg",
            "-f",
            "image2pipe",
            "pipe:1",
        ),
        stdin_descriptor=stdin_descriptor,
        deadline=deadline,
        preparation_pool=pool,
        max_stdout_bytes=65_536 + 16 * target.width * target.height,
        stderr_tail_bytes=4096,
        stdout_sink=stdout_sink,
        sink_batch_bytes=STAGED_TRANSFER_CHUNK_SIZE if stdout_sink is not None else None,
    )
    require_media_process_success(
        result, dependency_name="ffmpeg", operation_name="Video frame extraction"
    )
    if stdout_sink is None and not result.stdout and not allow_empty:
        raise build_media_process_error("Video frame extraction produced no output.")
    return result.stdout


async def extract_video_frame_to_file(
    *,
    output_path: str,
    storage: DiskSpaceReservationProviderProtocol,
    operation: str,
    details: Mapping[str, JSONValue],
    timestamp_seconds: float,
    target: FrameTarget,
    jpeg_quality: int,
    deadline: MonotonicDeadline,
    stdin_descriptor: int,
    stream_index: int,
    pool: BoundedBlockingPool | None = None,
) -> None:
    async with scoped_media_output(output_path, pool=pool, deadline=deadline) as output:
        written = 0

        def write_chunk(data: bytes) -> int:
            with storage.reserve_disk_space(
                path=output_path, required_bytes=len(data), operation=operation, details=details
            ) as reservation:
                return write_reserved_bytes(output, data, reservation=reservation)

        async def write_output(data: bytes) -> None:
            nonlocal written
            written += await run_joined_thread_call(
                write_chunk,
                data,
                task_name="video-frame-output-write",
                pool=pool,
                admission_deadline=deadline,
                retain_resources_until_complete=True,
                preserve_cancellation_requests=True,
            )

        await extract_video_frame(
            timestamp_seconds=timestamp_seconds,
            target=target,
            jpeg_quality=jpeg_quality,
            deadline=deadline,
            stdin_descriptor=stdin_descriptor,
            stream_index=stream_index,
            pool=pool,
            stdout_sink=write_output,
        )
        if not written:
            raise build_media_process_error("Video frame extraction produced no output.")
    if deadline.expired():
        raise SoAITimeoutError("Video frame extraction timed out.")
