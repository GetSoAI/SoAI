"""SoAI - Bounded FFmpeg audio conversion [backend/core/media/audio_conversion.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import cancellation_cleanup
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.di.validation import require_dependencies
from core.errors.exceptions import (
    InsufficientDiskSpaceError,
    PayloadTooLargeError,
    ProcessError,
    ServiceUnavailableError,
    SoAITimeoutError,
    ValidationError,
)
from core.files.content_snapshot import iter_async_snapshot_chunks
from core.files.content_verification import require_descriptor_snapshot_identity
from core.files.file_identity import FileIdentity
from core.files.staged_transfer import STAGED_TRANSFER_CHUNK_SIZE
from core.filesystem.operation_errors import is_filesystem_capacity_error
from core.hardware.reservation_exceptions import (
    DISK_RESERVATION_OPERATION_EXCEPTIONS,
    preserve_primary_exception_cleanup_failure,
)
from core.media.audio_encoding import (
    AUDIO_FORMATS,
    WAV_HEADER_BYTES,
    AudioOutput,
    audio_channels_supported,
    audio_encoding_profile,
    wav_payload_limit,
)
from core.media.process_runtime import (
    MediaProcessError,
    build_media_process_error,
    media_process_base_argv,
    probe_media_encoders,
    require_media_process_success,
    resolve_managed_media_executable,
)
from core.system.async_process_capture import run_argv_capture_bytes_async
from core.validation.strict_numbers import (
    require_finite_float_strict,
    require_non_negative_int_strict,
    require_positive_int_strict,
)

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.hardware.protocols_storage import (
        DiskSpaceReservationLeaseProtocol,
        DiskSpaceReservationProviderProtocol,
    )
    from core.media.audio_encoding import AudioDestination, AudioEncoding, AudioFormat

__all__ = ("AudioConversionResources", "convert_audio")

_AUDIO_OUTPUT_FAILURES: tuple[type[BaseException], ...] = (
    asyncio.CancelledError,
    ProcessError,
    *DISK_RESERVATION_OPERATION_EXCEPTIONS,
)
_OPERATION = "Audio conversion"
_AUDIO_PROGRESS = rb"^out_time_us=[1-9][0-9]*\r?$"


@dataclass(frozen=True, slots=True)
class AudioConversionResources:
    pool: BoundedBlockingPool
    storage: DiskSpaceReservationProviderProtocol
    capacity: asyncio.BoundedSemaphore

    def __post_init__(self) -> None:
        require_dependencies(
            owner="AudioConversionResources",
            pool=self.pool,
            storage=self.storage,
            capacity=self.capacity,
        )


def _require_audio_source(descriptor: int) -> FileIdentity:
    try:
        identity = FileIdentity.from_stat(os.fstat(descriptor))
        if identity.is_regular_file and os.lseek(descriptor, 0, os.SEEK_CUR) == 0:
            os.read(descriptor, 0)
            return identity
    except (OSError, OverflowError) as exception:
        raise ValidationError(
            "Audio input requires a readable regular-file descriptor."
        ) from exception
    raise ValidationError("Audio input requires a regular-file descriptor positioned at the start.")


def _require_audio_destination(destination: AudioDestination) -> None:
    if (
        not destination.writable()
        or not destination.seekable()
        or destination.tell() != 0
        or (identity := FileIdentity.from_stat(os.fstat(destination.fileno()))).size != 0
        or not identity.is_regular_file
    ):
        raise ValidationError("Audio output requires a private empty regular file.")


def _require_time_remaining(deadline: MonotonicDeadline) -> None:
    if deadline.expired():
        raise SoAITimeoutError("Audio conversion timed out.")


async def convert_audio(
    source_descriptor: int,
    *,
    input_format: AudioFormat,
    output: AudioEncoding,
    maximum_input_bytes: int,
    maximum_output_bytes: int,
    deadline: MonotonicDeadline,
    destination: AudioDestination,
    output_reservation: DiskSpaceReservationLeaseProtocol | None = None,
    pool: BoundedBlockingPool | None = None,
    executable: str | None = None,
) -> int:
    if input_format not in AUDIO_FORMATS or output.format not in (*AUDIO_FORMATS, "aac"):
        raise ValidationError("Audio conversion supports WAV, MP3, FLAC, and Ogg.")
    require_positive_int_strict(
        maximum_input_bytes, error_message="Audio input limit must be positive."
    )
    require_positive_int_strict(
        maximum_output_bytes, error_message="Audio output limit must be positive."
    )
    require_finite_float_strict(
        deadline.deadline_monotonic, error_message="Audio conversion requires a finite deadline."
    )
    profile = audio_encoding_profile(output.format)
    channels = output.channels
    if not audio_channels_supported(channels):
        raise ValidationError("Audio requires one or two output channels.")
    sample_rate = (
        profile.default_rate
        if output.sample_rate_hz is None
        else require_positive_int_strict(
            output.sample_rate_hz, error_message="Audio sample rate must be a positive integer."
        )
    )
    if not profile.supports_sample_rate(sample_rate):
        raise ValidationError("The sample rate is unsupported for the selected audio format.")
    bitrate = profile.default_bitrate
    if output.bitrate_kbps is not None:
        bitrate = require_positive_int_strict(
            output.bitrate_kbps, error_message="Audio bitrate must be a positive integer."
        )
        if not profile.supports_bitrate(bitrate):
            raise ValidationError("The bitrate is unsupported for the selected audio format.")
    capture_limit = maximum_output_bytes
    if output.format == "wav":
        capture_limit = wav_payload_limit(maximum_output_bytes, channels)
    _require_time_remaining(deadline)
    descriptor = require_non_negative_int_strict(
        source_descriptor, error_message="Audio input requires a file descriptor."
    )
    identity = await run_joined_thread_call(
        _require_audio_source,
        descriptor,
        task_name="audio-conversion-source",
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
        pool=pool,
        admission_deadline=deadline,
    )
    size = identity.size
    if size == 0:
        raise ValidationError("Audio input is empty.")
    if size > maximum_input_bytes:
        raise PayloadTooLargeError("Audio input exceeded its byte limit.")
    _require_time_remaining(deadline)
    await run_joined_thread_call(
        _require_audio_destination,
        destination,
        task_name="audio-conversion-destination",
        pool=pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
    )
    if executable is None:
        executable = await resolve_managed_media_executable("ffmpeg", deadline=deadline)
    base_argv = media_process_base_argv(executable)
    writer = AudioOutput(
        destination, wav=output.format == "wav", channels=channels, sample_rate=sample_rate
    )

    async def write_output(chunk: bytes) -> None:
        await run_joined_thread_call(
            writer.write,
            chunk,
            output_reservation,
            task_name="audio-conversion-write",
            pool=pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )

    bitrate_args = () if bitrate is None else ("-b:a", f"{bitrate}k")
    try:
        try:
            result = await run_argv_capture_bytes_async(
                (
                    *base_argv,
                    "-nostats",
                    "-filter_threads",
                    "1",
                    "-progress",
                    "pipe:2",
                    "-xerror",
                    "-err_detect",
                    "explode",
                    "-abort_on",
                    "empty_output_stream",
                    "-protocol_whitelist",
                    "pipe",
                    "-f",
                    input_format,
                    "-threads",
                    "1",
                    "-i",
                    "pipe:0",
                    "-map",
                    "0:a:0",
                    "-map_metadata",
                    "-1",
                    "-map_chapters",
                    "-1",
                    "-c:a",
                    profile.codec,
                    "-threads",
                    "1",
                    "-ar",
                    str(sample_rate),
                    "-ac",
                    str(channels),
                    *bitrate_args,
                    "-f",
                    profile.muxer,
                    "pipe:1",
                ),
                stdin_chunks=iter_async_snapshot_chunks(
                    descriptor, identity, deadline=deadline, pool=pool
                ),
                deadline=deadline,
                max_stdout_bytes=capture_limit,
                stderr_tail_bytes=4096,
                preparation_pool=pool,
                stdout_sink=write_output,
                sink_batch_bytes=STAGED_TRANSFER_CHUNK_SIZE,
            )
        except TimeoutError:
            raise
        except (OSError, ProcessError) as exception:
            if isinstance(exception, OSError) and is_filesystem_capacity_error(exception):
                raise InsufficientDiskSpaceError(
                    "Audio output exhausted disk space."
                ) from exception
            raise build_media_process_error(
                "Audio conversion could not finish safely."
            ) from exception
        try:
            require_media_process_success(
                result, dependency_name="ffmpeg", operation_name=_OPERATION
            )
        except MediaProcessError as failure:
            try:
                encoders = await probe_media_encoders(executable, pool, deadline)
            except (
                OSError,
                PayloadTooLargeError,
                ProcessError,
                ServiceUnavailableError,
                SoAITimeoutError,
            ) as probe_failure:
                failure.add_note(
                    f"Audio encoder capability probe failed ({type(probe_failure).__name__})."
                )
            else:
                if profile.codec not in encoders:
                    raise ServiceUnavailableError(
                        "The selected audio encoder is unavailable."
                    ) from failure
            raise
        final_progress = result.stderr.rsplit(b"progress=continue", 1)[-1]
        if (
            not writer.size
            or not final_progress.rstrip().endswith(b"progress=end")
            or re.search(_AUDIO_PROGRESS, final_progress, re.MULTILINE) is None
        ):
            raise build_media_process_error("Audio conversion produced no verified audio output.")
        writer.require_complete_frames()
        size = writer.size + (WAV_HEADER_BYTES if output.format == "wav" else 0)
        await run_joined_thread_call(
            writer.finish,
            size,
            task_name="finalize-converted-audio",
            pool=pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )
        await run_joined_thread_call(
            require_descriptor_snapshot_identity,
            descriptor,
            identity,
            task_name="verify-converted-audio-source",
            pool=pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )
        _require_time_remaining(deadline)
    except _AUDIO_OUTPUT_FAILURES as failure:
        try:
            await cancellation_cleanup(
                run_joined_thread_call(
                    writer.discard,
                    task_name="discard-converted-audio",
                    pool=pool,
                    retain_resources_until_complete=True,
                ),
                retain_resources_until_complete=True,
            )
        except DISK_RESERVATION_OPERATION_EXCEPTIONS as cleanup_failure:
            preserve_primary_exception_cleanup_failure(
                failure, cleanup_failure, cleanup_action="Discard failed audio conversion"
            )
        if isinstance(failure, OSError) and is_filesystem_capacity_error(failure):
            raise InsufficientDiskSpaceError("Audio output exhausted disk space.") from failure
        raise
    return size
