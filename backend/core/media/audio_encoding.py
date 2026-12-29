"""SoAI - FFmpeg audio encoding profiles [backend/core/media/audio_encoding.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import io
import os
import sys
import wave
from contextlib import ExitStack, nullcontext
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, TypeGuard

from core.errors.exceptions import PayloadTooLargeError, StateError
from core.hardware.reservation_claims import claim_reserved_write
from core.hardware.reserved_writes import write_reserved_bytes
from core.media.process_runtime import (
    build_media_process_error,
    media_process_base_argv,
    require_media_process_success,
    resolve_managed_media_executable,
)
from core.system.async_process_capture import run_argv_capture_bytes_async
from core.validation.integers import is_strict_int

if TYPE_CHECKING:
    from collections.abc import Sequence

    from core.concurrency.deadlines import MonotonicDeadline
    from core.hardware.protocols_storage import DiskSpaceReservationLeaseProtocol

    type AudioFormat = Literal["wav", "mp3", "flac", "ogg"]
    type AudioEncodingFormat = AudioFormat | Literal["aac"]
    type AudioDestination = io.BufferedRandom | io.BufferedWriter | io.FileIO

__all__ = (
    "AUDIO_FORMATS",
    "AudioEncoding",
    "audio_channels_supported",
    "AudioOutput",
    "WAV_HEADER_BYTES",
    "audio_encoding_profile",
    "encode_pcm_audio",
    "is_audio_format",
    "wav_payload_limit",
)

WAV_HEADER_BYTES = 44
_MAX_RIFF_CONTENT_BYTES = 4_294_967_259
AUDIO_FORMATS = ("wav", "flac", "mp3", "ogg")
_PCM_RATES = (8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000, 88200, 96000)
_MP3_BITRATES = (32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)


def is_audio_format(value: str) -> TypeGuard[AudioFormat]:
    return value in AUDIO_FORMATS


@dataclass(frozen=True, slots=True)
class AudioEncoding:
    format: AudioEncodingFormat
    sample_rate_hz: int | None = None
    bitrate_kbps: int | None = None
    channels: int = 2


@dataclass(frozen=True, slots=True)
class _EncodingProfile:
    codec: str
    muxer: str
    suffix: str
    content_type: str
    default_rate: int
    rates: tuple[int, ...]
    default_bitrate: int | None = None
    bitrates: tuple[int, ...] | range | None = None

    def supports_sample_rate(self, value: int) -> bool:
        return value in self.rates

    def supports_bitrate(self, value: int) -> bool:
        return self.bitrates is not None and value in self.bitrates


def audio_channels_supported(value: int) -> bool:
    return is_strict_int(value) and 1 <= value <= 2


def audio_encoding_profile(audio_format: AudioEncodingFormat) -> _EncodingProfile:
    match audio_format:
        case "wav":
            byte_order = "le" if sys.byteorder == "little" else "be"
            return _EncodingProfile(
                f"pcm_s16{byte_order}", f"s16{byte_order}", ".wav", "audio/wav", 48000, _PCM_RATES
            )
        case "mp3":
            return _EncodingProfile(
                "libmp3lame",
                "mp3",
                ".mp3",
                "audio/mpeg",
                44100,
                (32000, 44100, 48000),
                256,
                _MP3_BITRATES,
            )
        case "flac":
            return _EncodingProfile("flac", "flac", ".flac", "audio/flac", 48000, _PCM_RATES)
        case "aac":
            return _EncodingProfile(
                "aac", "adts", ".aac", "audio/aac", 24000, (24000,), 96, range(16, 257)
            )
        case "ogg":
            return _EncodingProfile(
                "libopus", "opus", ".ogg", "audio/ogg", 48000, (48000,), 128, range(16, 257)
            )


def wav_payload_limit(maximum_bytes: int, channels: int) -> int:
    limit = min(maximum_bytes - WAV_HEADER_BYTES, _MAX_RIFF_CONTENT_BYTES)
    if limit < channels * 2:
        raise PayloadTooLargeError("The audio output limit is too small for WAV.")
    return limit


async def encode_pcm_audio(
    source: bytes,
    *,
    input_options: Sequence[str] = (),
    output_options: Sequence[str],
    expected_bytes: int,
    operation: str,
    deadline: MonotonicDeadline,
) -> bytes:
    executable = await resolve_managed_media_executable("ffmpeg", deadline=deadline)
    result = await run_argv_capture_bytes_async(
        [
            *media_process_base_argv(executable),
            *input_options,
            "-i",
            "pipe:0",
            *output_options,
            "-f",
            "s16le",
            "pipe:1",
        ],
        stdin_bytes=source,
        deadline=deadline,
        max_stdout_bytes=expected_bytes,
        stderr_tail_bytes=4096,
    )
    require_media_process_success(result, dependency_name="FFmpeg", operation_name=operation)
    if len(result.stdout) != expected_bytes:
        raise StateError("The media process returned an incomplete PCM recording.")
    return result.stdout


class AudioOutput:
    def __init__(
        self, target: AudioDestination, *, wav: bool, channels: int, sample_rate: int
    ) -> None:
        self.target = target
        self.size = 0
        self._frame_bytes = 2 * channels
        self._remainder = b""
        self._wave: wave.Wave_write | None = None
        self._wave_scope = ExitStack()
        self._wav = wav
        self._channels = channels
        self._sample_rate = sample_rate

    def write(self, chunk: bytes, reservation: DiskSpaceReservationLeaseProtocol | None) -> None:
        if self._wav:
            self._write_wave(chunk, reservation)
        else:
            write_reserved_bytes(self.target, chunk, reservation=reservation)
        self.size += len(chunk)

    def _write_wave(
        self, chunk: bytes, reservation: DiskSpaceReservationLeaseProtocol | None
    ) -> None:
        data = self._remainder + chunk
        complete_bytes = len(data) - len(data) % self._frame_bytes
        self._remainder = data[complete_bytes:]
        if not complete_bytes:
            return
        header_bytes = WAV_HEADER_BYTES if self._wave is None else 0
        with (
            claim_reserved_write(reservation, size_bytes=complete_bytes + header_bytes)
            if reservation is not None
            else nullcontext()
        ):
            if self._wave is None:
                self._wave = self._wave_scope.enter_context(wave.open(self.target, "wb"))
                self._wave.setnchannels(self._channels)
                self._wave.setsampwidth(2)
                self._wave.setframerate(self._sample_rate)
            self._wave.writeframesraw(data[:complete_bytes])
            if reservation is not None:
                self.target.flush()

    def close(self) -> None:
        self._wave_scope.close()
        self.target.flush()

    def discard(self) -> None:
        try:
            self._wave_scope.close()
        finally:
            self.target.truncate(0)
            self.target.seek(0)

    def finish(self, expected_size: int) -> None:
        self.close()
        if os.fstat(self.target.fileno()).st_size != expected_size:
            raise build_media_process_error(
                "The converted audio size differs from the completed writes."
            )

    def require_complete_frames(self) -> None:
        if self._remainder:
            raise build_media_process_error(
                "Audio conversion returned an incomplete PCM sample frame."
            )
