"""SoAI - Neutral ffprobe media validation and metadata [backend/core/media/probing.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING, override

from core.concurrency.deadlines import deadline_after
from core.errors.exceptions import PayloadTooLargeError, SoAITimeoutError, ValidationError
from core.files.document_type_detection import (
    recognize_mp4_mime_from_probe,
)
from core.media.frame_geometry import video_display_geometry
from core.media.media_source import detect_video_source_mime
from core.media.probe_metadata import (
    audio_display_tag_entries,
    media_has_authored_metadata,
    project_audio_tags,
)
from core.media.process_runtime import (
    MediaProcessError,
    build_media_process_error,
    capture_video_descriptor_metadata,
    run_media_process,
)
from core.media.types import AudioProbeResult, VideoProbeResult
from core.serialization.json_parsing import parse_json_dict
from core.types.json import is_json_dict
from core.validation.integers import is_strict_int
from core.validation.numbers import coerce_int_from_json, coerce_optional_float_from_json
from core.validation.strings import coerce_optional_trimmed_str

if TYPE_CHECKING:
    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.media.media_source import MediaFileSource
    from core.types.json import JSONDict, JSONValue

__all__ = (
    "MediaProbeInputError",
    "MediaProbeOutputError",
    "probe_audio",
    "probe_video",
    "probe_video_descriptor",
)

_VIDEO_ENTRIES = (
    "format=duration,format_name:stream=index,codec_type,codec_name,duration,"
    "width,height,avg_frame_rate,nb_read_packets,sample_aspect_ratio:"
    "stream_disposition=attached_pic:stream_side_data=rotation"
)
_INVALID_PROBE_MESSAGE = "FFprobe returned unusable media metadata."


class MediaProbeInputError(ValidationError):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.public_message = self.message

    @override
    def __getnewargs_ex__(self) -> tuple[tuple[str], dict[str, JSONValue]]:
        return ((self.message,), {})


class MediaProbeOutputError(MediaProcessError):
    public_message: str | None = _INVALID_PROBE_MESSAGE


def _number(value: JSONValue) -> float | None:
    try:
        return coerce_optional_float_from_json(value)
    except OverflowError:
        return None


def _positive_int(value: JSONValue) -> int | None:
    candidate = coerce_int_from_json(value, parse_float_strings=True)
    return candidate if candidate is not None and candidate > 0 else None


def _parse_rate(value: JSONValue) -> float | None:
    raw = coerce_optional_trimmed_str(value)
    if raw is None:
        return _number(value)
    numerator_text, separator, denominator_text = raw.partition("/")
    if not separator:
        return _number(raw)
    numerator = _number(numerator_text)
    denominator = _number(denominator_text)
    if numerator is None or denominator is None or denominator <= 0:
        return None
    return numerator / denominator


def media_probe_sections(document: JSONDict) -> tuple[list[JSONDict], JSONDict]:
    streams_value = document.get("streams")
    format_value = document.get("format")
    if not isinstance(streams_value, list):
        raise MediaProbeInputError("Media source has no readable streams.")
    streams = [stream for stream in streams_value if isinstance(stream, dict)]
    return streams, format_value if isinstance(format_value, dict) else {}


def _duration(format_section: JSONDict, stream: JSONDict) -> float:
    value = _number(format_section.get("duration")) or _number(stream.get("duration"))
    if value is None or value <= 0:
        raise MediaProbeInputError("Media source has no usable duration.")
    return value


async def _probe(
    source: MediaFileSource,
    timeout_seconds: float,
    *,
    entries: str,
    optional_entries: str,
    require_complete: bool = False,
) -> tuple[JSONDict, bool]:
    deadline = deadline_after(timeout_seconds)
    while True:
        remaining = deadline.remaining_seconds()
        if remaining <= 0:
            raise SoAITimeoutError("Media probing timed out.")
        try:
            output = await run_media_process(
                (
                    "ffprobe",
                    "-v",
                    "error",
                    "-print_format",
                    "json",
                    "-show_entries",
                    f"{entries}:{optional_entries}" if optional_entries else entries,
                    "-protocol_whitelist",
                    "fd",
                    "fd:",
                ),
                stdin_descriptor=await source.prepare_input(deadline),
                pool=source.pool,
                timeout_seconds=remaining,
                dependency_name="ffprobe",
                operation_name="Media probing",
                capture_stdout=True,
                require_empty_stderr=require_complete,
                deadline=deadline,
            )
        except PayloadTooLargeError as exception:
            if not optional_entries:
                raise build_media_process_error(
                    "Media probing produced too much output."
                ) from exception
            optional_entries = ""
            continue
        break
    await source.verify(deadline)
    try:
        return parse_json_dict(output, field="media probe metadata"), bool(optional_entries)
    except ValidationError as exception:
        raise MediaProbeOutputError(_INVALID_PROBE_MESSAGE) from exception


async def probe_audio(
    source: MediaFileSource, *, timeout_seconds: float, inspect_metadata: bool = False
) -> AudioProbeResult:
    entries = (
        "format=duration,format_name,bit_rate:"
        "stream=index,codec_type,codec_name,duration,sample_rate,channels,bit_rate,bits_per_sample,bits_per_raw_sample:"
        "stream_disposition=attached_pic"
    )
    document, optional_entries_complete = await _probe(
        source,
        timeout_seconds,
        entries=entries,
        optional_entries=(
            "format_tags:stream_tags:chapter=id"
            if inspect_metadata
            else audio_display_tag_entries()
        ),
        require_complete=inspect_metadata,
    )
    streams, format_section = media_probe_sections(document)
    metadata_complete = inspect_metadata and optional_entries_complete
    if inspect_metadata and (
        not is_json_dict(document.get("format"))
        or (metadata_complete and not isinstance(document.get("chapters"), list))
    ):
        raise MediaProbeInputError("The source's audio metadata could not be inspected completely.")
    if any(_is_playable_video_stream(stream) for stream in streams):
        raise MediaProbeInputError("Audio source contains a video stream.")
    audio_stream = next((stream for stream in streams if stream.get("codec_type") == "audio"), None)
    if audio_stream is None:
        raise MediaProbeInputError("Media source has no audio stream.")
    return AudioProbeResult(
        duration_seconds=_duration(format_section, audio_stream),
        container=coerce_optional_trimmed_str(format_section.get("format_name")) or "unknown",
        audio_codec=coerce_optional_trimmed_str(audio_stream.get("codec_name")) or "unknown",
        sample_rate_hz=_positive_int(audio_stream.get("sample_rate")),
        channels=_positive_int(audio_stream.get("channels")),
        bit_rate=_positive_int(audio_stream.get("bit_rate")),
        stream_index=_stream_index(audio_stream),
        stream_count=len(streams),
        sample_depth_bits=(
            _positive_int(audio_stream.get("bits_per_raw_sample"))
            or _positive_int(audio_stream.get("bits_per_sample"))
        ),
        tags=tuple((project_audio_tags(audio_stream) | project_audio_tags(format_section)).items()),
        authored_metadata=(
            media_has_authored_metadata(document, streams, format_section)
            if metadata_complete
            else None
        ),
        single_stream_container_bit_rate=(
            _positive_int(format_section.get("bit_rate")) if len(streams) == 1 else None
        ),
    )


def _is_playable_video_stream(stream: JSONDict) -> bool:
    if stream.get("codec_type") != "video":
        return False
    disposition = stream.get("disposition")
    return not isinstance(disposition, dict) or disposition.get("attached_pic") != 1


async def probe_video_descriptor(
    descriptor: int,
    *,
    executable: str,
    deadline: MonotonicDeadline,
    pool: BoundedBlockingPool | None,
    source_path: str | None = None,
) -> tuple[VideoProbeResult, int, int | None]:
    response = await capture_video_descriptor_metadata(
        descriptor,
        executable=executable,
        entries=f"{_VIDEO_ENTRIES}:format_tags=major_brand",
        deadline=deadline,
        pool=pool,
        count_packets=source_path is None,
    )
    try:
        document = parse_json_dict(response.decode(), field="media probe metadata")
    except (UnicodeDecodeError, ValidationError) as exception:
        raise MediaProbeOutputError(_INVALID_PROBE_MESSAGE) from exception
    streams, container = media_probe_sections(document)
    if source_path is None:
        video, audio = select_video_streams(
            [stream for stream in streams if _positive_int(stream.get("nb_read_packets"))]
        )
        mime_type = recognize_mp4_mime_from_probe(container)
        if mime_type is None:
            raise MediaProbeInputError("The video stage does not contain an MP4 clip.")
    else:
        video, audio = select_video_streams(streams)
        mime_type = await detect_video_source_mime(
            container, descriptor, source_path, pool, deadline
        )
    metadata = project_video_metadata(
        video, audio, container, _duration(container, video), mime_type
    )
    return metadata, metadata.video_index, metadata.audio_index


async def probe_video(source: MediaFileSource, *, timeout_seconds: float) -> VideoProbeResult:
    document, _ = await _probe(
        source,
        timeout_seconds,
        entries=_VIDEO_ENTRIES,
        optional_entries="format_tags=major_brand",
    )
    streams, format_section = media_probe_sections(document)
    video_stream, audio_stream = select_video_streams(streams)
    duration_seconds = _duration(format_section, video_stream)
    mime_type = await detect_video_source_mime(
        format_section, source.descriptor, source.path, source.pool
    )
    return project_video_metadata(
        video_stream, audio_stream, format_section, duration_seconds, mime_type
    )


def select_video_streams(streams: list[JSONDict]) -> tuple[JSONDict, JSONDict | None]:
    video_stream = next(
        (stream for stream in streams if _is_playable_video_stream(stream)),
        None,
    )
    if video_stream is None:
        raise MediaProbeInputError("Media source has no video stream.")
    return video_stream, next(
        (stream for stream in streams if stream.get("codec_type") == "audio"), None
    )


def _stream_index(stream: JSONDict) -> int:
    index = stream.get("index")
    if not is_strict_int(index) or index < 0:
        raise MediaProbeInputError("Media source has an invalid stream index.")
    return index


def project_video_metadata(
    video_stream: JSONDict,
    audio_stream: JSONDict | None,
    format_section: JSONDict,
    duration_seconds: float,
    mime_type: str,
) -> VideoProbeResult:
    width = _positive_int(video_stream.get("width"))
    height = _positive_int(video_stream.get("height"))
    if width is None or height is None:
        raise MediaProbeInputError("Media source has invalid video dimensions.")
    display = video_display_geometry(width, height, video_stream)
    return VideoProbeResult(
        duration_seconds=duration_seconds,
        width=width,
        height=height,
        container=coerce_optional_trimmed_str(format_section.get("format_name")) or "unknown",
        video_codec=coerce_optional_trimmed_str(video_stream.get("codec_name")) or "unknown",
        audio_codec=(
            coerce_optional_trimmed_str(audio_stream.get("codec_name"))
            if audio_stream is not None
            else None
        ),
        audio_present=audio_stream is not None,
        frame_rate=_parse_rate(video_stream.get("avg_frame_rate")),
        mime_type=mime_type,
        display_width=display.width,
        display_height=display.height,
        video_index=_stream_index(video_stream),
        audio_index=_stream_index(audio_stream) if audio_stream else None,
    )
