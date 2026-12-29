"""SoAI - Bounded FFmpeg audio chunk extraction [backend/core/media/audio_extraction.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import cancellation_cleanup, deliver_pending_cancellation
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import SoAITimeoutError
from core.files.staged_transfer import STAGED_TRANSFER_CHUNK_SIZE
from core.files.temp_directory_scope import scoped_temp_directory
from core.filesystem.open_files import create_binary_owner_only
from core.hardware.reservation_claims import scoped_disk_reservation
from core.hardware.reservation_exceptions import (
    DISK_RESERVATION_OPERATION_EXCEPTIONS,
    preserve_primary_exception_cleanup_failure,
)
from core.media.audio_encoding import (
    WAV_HEADER_BYTES,
    AudioOutput,
    audio_encoding_profile,
    wav_payload_limit,
)
from core.media.ffmpeg_arguments import build_ffmpeg_extraction_prefix
from core.media.process_runtime import (
    build_media_process_error,
    require_media_process_success,
    resolve_managed_media_executable,
)
from core.system.async_process_capture import run_argv_capture_bytes_async

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.hardware.protocols_storage import (
        DiskSpaceReservationLeaseProtocol,
        DiskSpaceReservationProviderProtocol,
    )
    from core.media.types import AudioChunk

__all__ = ("ExtractedAudioChunk", "extract_audio_chunk", "scoped_audio_chunk")

_SAMPLE_RATE_HZ = 16_000
_WAV_BYTES_PER_SECOND = 2 * _SAMPLE_RATE_HZ
_WAV_ALLOWANCE_BYTES = 1_024
_EXTRACTION_FAILURES: tuple[type[BaseException], ...] = (
    asyncio.CancelledError,
    *DISK_RESERVATION_OPERATION_EXCEPTIONS,
)


@dataclass(frozen=True, slots=True)
class ExtractedAudioChunk:
    path: str
    byte_count: int
    duration_seconds: float


def _estimate_wav_bytes(duration_seconds: float, safety_multiplier: int) -> int:
    payload_bytes = int(_WAV_BYTES_PER_SECOND * max(0.0, duration_seconds))
    return (payload_bytes + _WAV_ALLOWANCE_BYTES) * max(1, safety_multiplier)


async def extract_audio_chunk(
    *,
    chunk: AudioChunk,
    output_path: str,
    deadline: MonotonicDeadline,
    maximum_bytes: int,
    reservation: DiskSpaceReservationLeaseProtocol,
    stdin_descriptor: int,
    stream_index: int,
    executable: str | None = None,
    pool: BoundedBlockingPool | None = None,
    allow_empty: bool = False,
) -> int:
    capture_limit = wav_payload_limit(maximum_bytes, 1)
    program = executable or await resolve_managed_media_executable("ffmpeg", deadline=deadline)
    profile = audio_encoding_profile("wav")
    argv = (
        *build_ffmpeg_extraction_prefix(chunk.start_seconds, executable=program),
        "-xerror",
        "-map",
        f"0:{stream_index}",
        "-t",
        f"{chunk.end_seconds - chunk.start_seconds:.6f}",
        "-vn",
        "-c:a",
        profile.codec,
        "-ar",
        str(_SAMPLE_RATE_HZ),
        "-ac",
        "1",
        "-f",
        profile.muxer,
        "pipe:1",
    )
    target = await run_joined_thread_call(
        create_binary_owner_only,
        output_path,
        task_name="open-extracted-wave",
        pool=pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
        cancelled_result_cleanup=lambda handle: handle.close(),
        cancelled_result_cleanup_pool=pool,
    )
    writer = AudioOutput(target, wav=True, channels=1, sample_rate=_SAMPLE_RATE_HZ)
    complete = False
    primary: BaseException | None = None
    try:

        async def write_output(data: bytes) -> None:
            await run_joined_thread_call(
                writer.write,
                data,
                reservation,
                task_name="write-extracted-wave",
                pool=pool,
                admission_deadline=deadline,
                retain_resources_until_complete=True,
                preserve_cancellation_requests=True,
            )

        result = await run_argv_capture_bytes_async(
            argv,
            stdin_descriptor=stdin_descriptor,
            deadline=deadline,
            preparation_pool=pool,
            max_stdout_bytes=capture_limit,
            stderr_tail_bytes=4096,
            stdout_sink=write_output,
            sink_batch_bytes=STAGED_TRANSFER_CHUNK_SIZE,
        )
        require_media_process_success(
            result, dependency_name="ffmpeg", operation_name="Audio extraction"
        )
        writer.require_complete_frames()
        size = 0
        if writer.size:
            size = writer.size + WAV_HEADER_BYTES
            await run_joined_thread_call(
                writer.finish,
                size,
                task_name="finish-extracted-wave",
                pool=pool,
                admission_deadline=deadline,
                retain_resources_until_complete=True,
                preserve_cancellation_requests=True,
            )
            complete = True
        elif not allow_empty:
            raise build_media_process_error("Audio extraction produced no samples.")
    except _EXTRACTION_FAILURES as failure:
        primary = failure
        raise
    finally:
        try:
            await cancellation_cleanup(
                run_joined_thread_call(
                    _close_extracted_wave,
                    writer,
                    complete,
                    task_name="close-extracted-wave",
                    pool=pool,
                    retain_resources_until_complete=True,
                ),
                retain_resources_until_complete=True,
            )
        except DISK_RESERVATION_OPERATION_EXCEPTIONS as failure:
            preserve_primary_exception_cleanup_failure(
                primary, failure, cleanup_action="Close extracted WAV"
            )
    await deliver_pending_cancellation()
    if deadline.expired():
        raise SoAITimeoutError("Audio extraction deadline expired.")
    return size


def _close_extracted_wave(writer: AudioOutput, complete: bool) -> None:
    try:
        if not complete:
            writer.discard()
    finally:
        writer.target.close()


@asynccontextmanager
async def scoped_audio_chunk(
    *,
    directory: str,
    chunk: AudioChunk,
    storage: DiskSpaceReservationProviderProtocol,
    safety_multiplier: int,
    deadline: MonotonicDeadline,
    pool: BoundedBlockingPool,
    stdin_descriptor: int,
    stream_index: int,
    executable: str | None = None,
    allow_empty: bool = False,
) -> AsyncGenerator[ExtractedAudioChunk]:
    maximum_bytes = _estimate_wav_bytes(chunk.end_seconds - chunk.start_seconds, safety_multiplier)
    operation = "media-audio-chunk"
    async with scoped_temp_directory(
        directory=directory,
        prefix="audio-chunk-",
        operation_label=operation,
        pool=pool,
        deadline=deadline,
    ) as scratch:
        path = os.path.join(scratch, f"chunk-{chunk.index:06d}.wav")
        async with scoped_disk_reservation(
            storage,
            path=path,
            required_bytes=maximum_bytes,
            operation=operation,
            details={"chunk_index": chunk.index},
            pool=pool,
            deadline=deadline,
        ) as reservation:
            size = await extract_audio_chunk(
                chunk=chunk,
                output_path=path,
                deadline=deadline,
                maximum_bytes=maximum_bytes,
                reservation=reservation,
                stdin_descriptor=stdin_descriptor,
                stream_index=stream_index,
                executable=executable,
                pool=pool,
                allow_empty=allow_empty,
            )
            if deadline.expired():
                raise SoAITimeoutError("Audio extraction deadline expired.")
            yield ExtractedAudioChunk(
                path, size, (size - WAV_HEADER_BYTES) / _WAV_BYTES_PER_SECOND if size else 0.0
            )
