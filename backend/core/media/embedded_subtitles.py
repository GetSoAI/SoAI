"""SoAI - Bounded extraction of selected embedded text subtitle tracks [backend/core/media/embedded_subtitles.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import PayloadTooLargeError
from core.files.content_errors import build_conversion_validation_error
from core.files.conversion_staging import (
    ConvertedFile,
    open_reserved_conversion_output,
    scoped_file_conversion,
)
from core.media.probing import media_probe_sections
from core.media.process_runtime import (
    capture_video_descriptor_metadata,
    media_process_base_argv,
    require_media_process_success,
    resolve_managed_media_executables,
)
from core.media.subtitle_conversion import subtitle_content_type, validate_encoded_subtitles
from core.media.video_encoding import video_descriptor_input
from core.serialization.json_parsing import parse_json_dict
from core.system.async_process_capture import run_argv_capture_bytes_async
from core.validation.integers import is_non_negative_strict_int

if TYPE_CHECKING:
    from contextlib import AbstractAsyncContextManager

    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.conversion_staging import ConversionResources
    from core.media.media_source import MediaFileSource
    from core.media.subtitle_conversion import SubtitleConversionLimits, SubtitleFormat
    from core.media.video_encoding import VideoInputProfile

__all__ = ("extract_embedded_subtitles",)

_TEXT_CODECS = frozenset({"subrip", "webvtt", "mov_text", "ass", "ssa", "text"})
_OPERATION = "Embedded subtitle conversion"


async def _select_subtitle_track(
    source: MediaFileSource,
    track_number: int | None,
    probe: str,
    deadline: MonotonicDeadline,
) -> int:
    raw = await capture_video_descriptor_metadata(
        await source.prepare_input(deadline),
        executable=probe,
        entries="stream=index,codec_type,codec_name",
        deadline=deadline,
        pool=source.pool,
        count_packets=False,
    )
    streams, _ = media_probe_sections(parse_json_dict(raw, field="subtitle streams"))
    subtitles = [stream for stream in streams if stream.get("codec_type") == "subtitle"]
    if not subtitles:
        raise build_conversion_validation_error("The source has no embedded subtitle stream.")
    if track_number is None and len(subtitles) != 1:
        raise build_conversion_validation_error("Select an embedded subtitle track number.")
    number = track_number or 1
    if not 1 <= number <= len(subtitles):
        raise build_conversion_validation_error("The selected subtitle track does not exist.")
    stream = subtitles[number - 1]
    stream_index = stream.get("index")
    codec = stream.get("codec_name")
    if (
        not isinstance(codec, str)
        or codec not in _TEXT_CODECS
        or not is_non_negative_strict_int(stream_index)
    ):
        raise build_conversion_validation_error(
            "The selected subtitle track does not use a supported text codec."
        )
    return stream_index


async def _prepare(
    directory: str,
    *,
    source: MediaFileSource,
    source_profile: VideoInputProfile,
    target: SubtitleFormat,
    track_number: int | None,
    limits: SubtitleConversionLimits,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    resources: ConversionResources,
) -> ConvertedFile:
    ffmpeg, probe = await resolve_managed_media_executables(deadline=deadline)
    stream_index = await _select_subtitle_track(source, track_number, probe, deadline)
    muxer = "webvtt" if target == "vtt" else "srt"
    descriptor = await source.prepare_input(deadline)
    async with open_reserved_conversion_output(
        directory,
        f".{target}",
        maximum_bytes=limits.output_bytes,
        storage=resources.storage,
        pool=resources.pool,
        deadline=deadline,
        operation=_OPERATION,
    ) as (output, output_path):
        result = await run_argv_capture_bytes_async(
            (
                *media_process_base_argv(ffmpeg),
                "-xerror",
                "-err_detect",
                "explode",
                *video_descriptor_input(source_profile, 48_000_000),
                "-i",
                "fd:",
                "-map",
                f"0:{stream_index}",
                "-map_metadata",
                "-1",
                "-map_chapters",
                "-1",
                "-c:s",
                muxer,
                "-f",
                muxer,
                "pipe:1",
            ),
            stdin_descriptor=descriptor,
            deadline=deadline,
            preparation_pool=resources.pool,
            max_stdout_bytes=limits.output_bytes,
            stderr_tail_bytes=4096,
            stdout_sink=output.write,
        )
        require_media_process_success(result, dependency_name="ffmpeg", operation_name=_OPERATION)
        await output.verify_size()
    await source.verify(deadline)
    await run_joined_thread_call(
        validate_encoded_subtitles,
        output_path,
        target,
        limits,
        partial(
            check_cancellation_deadline, cancellation.thread_event, deadline, operation=_OPERATION
        ),
        task_name="verify-embedded-subtitles",
        pool=resources.pool,
        admission_deadline=deadline,
        retain_resources_until_complete=True,
    )
    return ConvertedFile(
        output_path, output.size_bytes, subtitle_content_type(target), metadata_changed=True
    )


def extract_embedded_subtitles(
    source: MediaFileSource,
    *,
    source_profile: VideoInputProfile,
    target: SubtitleFormat,
    track_number: int | None,
    limits: SubtitleConversionLimits,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    resources: ConversionResources,
) -> AbstractAsyncContextManager[ConvertedFile]:
    if source.identity.size > limits.input_bytes:
        raise PayloadTooLargeError("The subtitle source exceeds the input byte limit.")
    return scoped_file_conversion(
        partial(
            _prepare,
            source=source,
            source_profile=source_profile,
            target=target,
            track_number=track_number,
            limits=limits,
            deadline=deadline,
            cancellation=cancellation,
            resources=resources,
        ),
        resources=resources,
        deadline=deadline,
        cancellation=cancellation,
    )
