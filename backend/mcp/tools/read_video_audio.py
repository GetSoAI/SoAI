"""SoAI - MCP read_video audio extraction and transcription processor [backend/mcp/tools/read_video_audio.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import SoAIError, SoAITimeoutError, StateError
from core.errors.public_projection import project_public_error
from core.mcp.protocols_main import ReadAudioGatewayProtocol
from core.media.audio_extraction import scoped_audio_chunk
from core.media.job_storage import ensure_secure_directory
from core.media.speech_setup import SpeechTask
from core.media.types import AudioChunk
from mcp.tools.read_video_audio_mapping import compute_audio_chunks, map_chunk_segments
from mcp.tools.read_video_engine_lease import require_read_video_lease_write

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from core.hardware.protocols_storage import StorageManagerProtocol
    from core.media.speech_selection import ResolvedSpeechModel
    from core.read_video.operations import (
        ReadVideoAudioChunkReservation,
        ReadVideoAudioSegmentValue,
    )
    from core.read_video.protocols_database import DatabaseReadVideoJobsProtocol
    from core.runtime.request_context import RequestContext
    from mcp.tools.read_video_config import ReadVideoConfig
    from mcp.tools.read_video_engine_types import ReadVideoExtraction

__all__ = ("ReadVideoAudioJob", "extract_audio")

_SEGMENT_INDEX_STRIDE = 1_000_000


@dataclass(frozen=True, slots=True)
class ReadVideoAudioJob:
    extraction: ReadVideoExtraction
    stream_index: int


async def _process_one_chunk(
    job: ReadVideoAudioJob,
    *,
    chunk: ReadVideoAudioChunkReservation,
    config: ReadVideoConfig,
    repository: DatabaseReadVideoJobsProtocol,
    storage_manager: StorageManagerProtocol,
    transcriber: ReadAudioGatewayProtocol,
    model: ResolvedSpeechModel,
    request_context: RequestContext,
) -> None:
    duration = chunk.end_seconds - chunk.start_seconds
    if duration <= 0:
        require_read_video_lease_write(
            await repository.complete_audio_chunk(
                job.extraction.job_id, job.extraction.lease_token, chunk.chunk_index, "", ()
            )
        )
        return
    pool = job.extraction.source.pool
    if pool is None:
        raise StateError("read_video audio extraction requires the file-content pool.")
    deadline = deadline_after(config.audio_extraction_timeout_sec)
    try:
        descriptor = await job.extraction.source.prepare_input(deadline)
        async with scoped_audio_chunk(
            directory=job.extraction.scratch_dir,
            chunk=AudioChunk(chunk.chunk_index, chunk.start_seconds, chunk.end_seconds),
            storage=storage_manager,
            safety_multiplier=config.temp_reservation_safety_multiplier,
            deadline=deadline,
            stdin_descriptor=descriptor,
            stream_index=job.stream_index,
            executable=job.extraction.executable,
            pool=pool,
            allow_empty=True,
        ) as audio:
            await job.extraction.source.verify()
            if deadline.expired():
                raise SoAITimeoutError("Audio extraction deadline expired.")
            text = ""
            segments: tuple[ReadVideoAudioSegmentValue, ...] = ()
            if audio.byte_count:
                transcript = await transcriber.transcribe_extracted_chunk(
                    audio,
                    chunk_index=chunk.chunk_index,
                    model=model,
                    request_context=request_context,
                )
                text, segments = map_chunk_segments(
                    transcript,
                    chunk=chunk,
                    duration_seconds=audio.duration_seconds,
                    segment_stride=_SEGMENT_INDEX_STRIDE,
                )
            if len(segments) >= _SEGMENT_INDEX_STRIDE:
                raise StateError("read_video audio chunk produced too many segments.")
        await job.extraction.source.verify()
    except SoAIError as exception:
        require_read_video_lease_write(
            await repository.fail_audio_chunk(
                job.extraction.job_id,
                job.extraction.lease_token,
                chunk.chunk_index,
                project_public_error(exception).message,
            )
        )
        raise
    require_read_video_lease_write(
        await repository.complete_audio_chunk(
            job.extraction.job_id, job.extraction.lease_token, chunk.chunk_index, text, segments
        )
    )


async def extract_audio(
    job: ReadVideoAudioJob,
    *,
    config: ReadVideoConfig,
    repository: DatabaseReadVideoJobsProtocol,
    storage_manager: StorageManagerProtocol,
    transcriber: ReadAudioGatewayProtocol,
    request_context: RequestContext,
    on_progress: Callable[[int, int], Awaitable[None]],
) -> None:
    chunks = compute_audio_chunks(
        job.extraction.range_start_seconds,
        job.extraction.range_end_seconds,
        config.audio_chunk_seconds,
    )
    total = len(chunks)
    require_read_video_lease_write(
        await repository.reserve_audio_chunks(
            job.extraction.job_id, job.extraction.lease_token, chunks
        )
    )
    completed = await repository.get_completed_chunk_indices(job.extraction.job_id)
    await on_progress(len(completed), total)
    await run_joined_thread_call(
        ensure_secure_directory,
        job.extraction.scratch_dir,
        task_name="create-video-audio-directory",
        pool=job.extraction.source.pool,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
    )
    pending = [chunk for chunk in chunks if chunk.chunk_index not in completed]
    if not pending:
        return
    model = await transcriber.resolve_speech_model(
        selector=config.whisper_model,
        task=SpeechTask.TRANSCRIBE,
    )
    for chunk in pending:
        await _process_one_chunk(
            job,
            chunk=chunk,
            config=config,
            repository=repository,
            storage_manager=storage_manager,
            transcriber=transcriber,
            model=model,
            request_context=request_context,
        )
        done = len(await repository.get_completed_chunk_indices(job.extraction.job_id))
        await on_progress(done, total)
