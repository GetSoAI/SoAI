"""SoAI - MCP read_video audio chunk planning and segment mapping [backend/mcp/tools/read_video_audio_mapping.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.read_video.operations import (
    ReadVideoAudioChunkReservation,
    ReadVideoAudioSegmentValue,
)

if TYPE_CHECKING:
    from core.media.types import TranscriptionChunkResult

__all__ = (
    "compute_audio_chunks",
    "map_chunk_segments",
)

_MIN_CHUNK_SECONDS = 1e-3


def compute_audio_chunks(
    range_start_seconds: float,
    range_end_seconds: float,
    chunk_seconds: int,
) -> tuple[ReadVideoAudioChunkReservation, ...]:
    span = range_end_seconds - range_start_seconds
    if span < _MIN_CHUNK_SECONDS:
        return ()
    chunks: list[ReadVideoAudioChunkReservation] = []
    chunk_index = 0
    while True:
        start = range_start_seconds + chunk_index * chunk_seconds
        if start >= range_end_seconds:
            break
        end = min(range_end_seconds, start + chunk_seconds)
        if (end - start) < _MIN_CHUNK_SECONDS:
            break
        chunks.append(
            ReadVideoAudioChunkReservation(
                chunk_index=chunk_index,
                start_seconds=start,
                end_seconds=end,
            ),
        )
        chunk_index += 1
    return tuple(chunks)


def map_chunk_segments(
    transcript: TranscriptionChunkResult,
    *,
    chunk: ReadVideoAudioChunkReservation,
    duration_seconds: float,
    segment_stride: int,
) -> tuple[str, tuple[ReadVideoAudioSegmentValue, ...]]:
    end_seconds = min(chunk.end_seconds, chunk.start_seconds + duration_seconds)
    result: list[ReadVideoAudioSegmentValue] = []
    for local_index, segment in enumerate(transcript.segments):
        start = max(chunk.start_seconds, chunk.start_seconds + segment.start_seconds)
        end = min(end_seconds, chunk.start_seconds + segment.end_seconds)
        if end <= start or not (text := segment.text.strip()):
            continue
        result.append(
            ReadVideoAudioSegmentValue(
                segment_index=chunk.chunk_index * segment_stride + local_index,
                chunk_index=chunk.chunk_index,
                start_seconds=start,
                end_seconds=end,
                text=text,
            )
        )
    return transcript.text, tuple(result)
