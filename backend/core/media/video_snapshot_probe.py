"""SoAI - Bounded FFprobe inspection of a seekable video descriptor [backend/core/media/video_snapshot_probe.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from dataclasses import dataclass
from fractions import Fraction
from functools import partial
from math import isfinite
from typing import TYPE_CHECKING

from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import PayloadTooLargeError
from core.media.frame_geometry import video_sample_aspect_ratio
from core.media.probe_metadata import media_has_authored_metadata
from core.media.probing import (
    MediaProbeInputError,
    media_probe_sections,
    project_video_metadata,
    select_video_streams,
)
from core.media.process_runtime import require_media_process_success
from core.media.video_encoding import video_descriptor_input
from core.serialization.json_parsing import parse_json_dict
from core.system.async_process_capture import run_argv_capture_bytes_async
from core.validation.strict_integer import is_strict_int

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.media.types import VideoProbeResult
    from core.media.video_encoding import VideoInputProfile
    from core.types.json import JSONDict

__all__ = ("VideoSnapshotProbe", "VideoSnapshotReader")


@dataclass(frozen=True, slots=True)
class VideoSnapshotProbe:
    metadata: VideoProbeResult
    video_index: int
    audio_index: int | None
    rotation: int
    sample_aspect_ratio: Fraction
    video_span: tuple[Fraction, Fraction]
    audio_span: tuple[Fraction, Fraction] | None
    audio_sample_rate: int | None
    audio_time_base: Fraction | None
    metadata_changes: bool = False


def _stream_time_base(stream: JSONDict) -> Fraction:
    value = stream.get("time_base")
    if isinstance(value, str):
        try:
            time_base = Fraction(value)
            if time_base > 0:
                return time_base
        except (ValueError, ZeroDivisionError) as error:
            raise MediaProbeInputError("The video stream has an invalid time base.") from error
    raise MediaProbeInputError("The video stream has an invalid time base.")


class _PacketDuration:
    def __init__(
        self,
        time_bases: dict[int, Fraction],
        audio_index: int | None,
        sample_rate: int | None,
        maximum_duration: float,
    ) -> None:
        self.time_bases = time_bases
        self.audio_index = audio_index
        self.sample_rate = sample_rate
        self.maximum_duration = (
            Fraction(str(maximum_duration)) if isfinite(maximum_duration) else None
        )
        self.pending = b""
        self.start: Fraction | None = None
        self.end: Fraction | None = None
        self.audio_playable_start: Fraction | None = None
        self.has_discard_padding = False
        self.spans: dict[int, tuple[Fraction, Fraction]] = {}

    def _record(self, index: int, start: Fraction, end: Fraction) -> None:
        first, last = self.spans.get(index, (start, end))
        self.spans[index] = (min(first, start), max(last, end))
        self.start = start if self.start is None else min(self.start, start)
        self.end = end if self.end is None else max(self.end, end)
        if self.maximum_duration is not None and self.end - self.start > self.maximum_duration:
            raise PayloadTooLargeError("The video exceeds the permitted duration.")

    async def write(self, chunk: bytes, *, decoded_audio: bool = False) -> None:
        lines = (self.pending + chunk).split(b"\n")
        self.pending = lines.pop()
        if len(self.pending) > 1024:
            raise MediaProbeInputError("The video timing record is invalid.")
        for line in lines:
            if not line.startswith(b"frame|" if decoded_audio else b"packet|"):
                continue
            fields = {
                key_and_value[0].rsplit(b":", 1)[-1]: key_and_value[2]
                for item in line.split(b"|")[1:]
                if (key_and_value := item.partition(b"="))[1]
            }
            try:
                index = self.audio_index if decoded_audio else int(fields[b"stream_index"])
                if index is None or index not in self.time_bases:
                    continue
                audio_packet = not decoded_audio and index == self.audio_index
                skip = int(fields.get(b"skip_samples", b"0")) if audio_packet else 0
                discarded = not decoded_audio and b"D" in fields[b"flags"]
                if discarded and not skip:
                    continue
                duration = int(fields.get(b"duration", b"0").replace(b"N/A", b"0"))
                if duration < 0:
                    raise ValueError("Negative media duration.")
                time_base = self.time_bases[index]
                start = int(fields[b"pts"]) * time_base
                end = start + duration * time_base
                if audio_packet:
                    discard = int(fields.get(b"discard_padding", b"0"))
                    if min(skip, discard) < 0 or (skip and not self.sample_rate):
                        raise ValueError("Invalid audio padding.")
                    if skip and self.sample_rate:
                        skipped_ticks = Fraction(skip, self.sample_rate) / time_base
                        self.audio_playable_start = start + (
                            int(skipped_ticks + Fraction(1, 2)) * time_base
                        )
                    if discarded:
                        continue
                    if self.audio_playable_start is not None:
                        start = max(start, self.audio_playable_start)
                        if start >= end:
                            continue
                    if discard:
                        self.has_discard_padding = True
                        continue
            except (KeyError, ValueError) as error:
                raise MediaProbeInputError("The video packet has invalid timing.") from error
            self._record(index, start, end)

    def require_complete_records(self) -> None:
        if self.pending:
            raise MediaProbeInputError("The video has an incomplete timing record.")

    def duration(self) -> float:
        self.require_complete_records()
        if (
            self.start is None
            or self.end is None
            or self.spans.keys() != self.time_bases.keys()
            or self.end <= self.start
        ):
            raise MediaProbeInputError("The video has no usable packet timeline.")
        return float(self.end - self.start)

    def normalized_span(self, index: int) -> tuple[Fraction, Fraction]:
        if self.start is None or index not in self.spans:
            raise MediaProbeInputError("The video has no usable selected track timeline.")
        start, end = self.spans[index]
        return (start - self.start, end - self.start)


@dataclass(frozen=True, slots=True)
class VideoSnapshotReader:
    executable: str
    pool: BoundedBlockingPool
    deadline: MonotonicDeadline

    async def rewind(self, descriptor: int) -> None:
        await run_joined_thread_call(
            os.lseek,
            descriptor,
            0,
            os.SEEK_SET,
            pool=self.pool,
            admission_deadline=self.deadline,
            task_name="video-snapshot-rewind",
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )

    async def _capture(
        self,
        descriptor: int,
        input_arguments: tuple[str, ...],
        arguments: tuple[str, ...],
        sink: Callable[[bytes], Awaitable[None]] | None = None,
    ) -> bytes:
        await self.rewind(descriptor)
        result = await run_argv_capture_bytes_async(
            (self.executable, "-v", "error", *input_arguments, *arguments, "fd:"),
            stdin_descriptor=descriptor,
            deadline=self.deadline,
            preparation_pool=self.pool,
            max_stdout_bytes=1_048_576 if sink is None else None,
            stderr_tail_bytes=4096,
            stdout_sink=sink,
        )
        require_media_process_success(
            result, dependency_name="ffprobe", operation_name="Video probing"
        )
        if result.stderr.strip():
            raise MediaProbeInputError("FFprobe could not read the complete video safely.")
        return result.stdout

    async def probe(
        self,
        descriptor: int,
        *,
        profile: VideoInputProfile,
        maximum_pixels: int,
        maximum_duration: float,
        inspect_metadata: bool = False,
    ) -> VideoSnapshotProbe:
        decoder_pixels = min(2_147_483_647, maximum_pixels * 4 + 65_536)
        input_arguments = video_descriptor_input(profile, decoder_pixels)
        response = await self._capture(
            descriptor,
            input_arguments,
            (
                "-of",
                "json",
                "-show_entries",
                ":".join(
                    (
                        "format=format_name",
                        "stream=index,codec_type,codec_name,width,height,avg_frame_rate,time_base,sample_rate,sample_aspect_ratio",
                        "stream_disposition=attached_pic",
                        "stream_side_data=rotation",
                        *(("format_tags", "stream_tags", "chapter") if inspect_metadata else ()),
                    )
                ),
            ),
        )
        document = parse_json_dict(response.decode(), field="video probe metadata")
        streams, container = media_probe_sections(document)
        video, audio = select_video_streams(streams)
        width, height = video.get("width"), video.get("height")
        if not is_strict_int(width) or not is_strict_int(height) or width <= 0 or height <= 0:
            raise MediaProbeInputError("The video has invalid dimensions.")
        if width * height > maximum_pixels:
            raise PayloadTooLargeError("The video exceeds the permitted decoded pixel limit.")
        video_index = video.get("index")
        audio_index = audio.get("index") if audio is not None else None
        if not is_strict_int(video_index) or (
            audio_index is not None and not is_strict_int(audio_index)
        ):
            raise MediaProbeInputError("The video has invalid stream indices.")
        if audio is not None and audio_index is None:
            raise MediaProbeInputError("The audio has no stream index.")
        rotation = 0
        side_data = video.get("side_data_list")
        if isinstance(side_data, list):
            for entry in side_data:
                if isinstance(entry, dict) and "rotation" in entry:
                    value = entry["rotation"]
                    if not is_strict_int(value) or value % 90:
                        raise MediaProbeInputError("The video has an unsupported display rotation.")
                    rotation = value % 360
        time_bases = {video_index: _stream_time_base(video)}
        sample_rate = None
        if audio is not None and audio_index is not None:
            time_bases[audio_index] = _stream_time_base(audio)
            rate = audio.get("sample_rate")
            if isinstance(rate, str) and rate.isascii() and rate.isdecimal():
                sample_rate = int(rate)
        duration = _PacketDuration(time_bases, audio_index, sample_rate, maximum_duration)
        await self._capture(
            descriptor,
            input_arguments,
            (
                "-of",
                "compact",
                "-show_packets",
                "-show_entries",
                "packet=stream_index,pts,duration,flags:packet_side_data=skip_samples,discard_padding",
            ),
            duration.write,
        )
        duration.require_complete_records()
        if duration.has_discard_padding:
            await self._capture(
                descriptor,
                input_arguments,
                (
                    "-threads",
                    "1",
                    "-select_streams",
                    str(audio_index),
                    "-of",
                    "compact",
                    "-show_frames",
                    "-show_entries",
                    "frame=pts,duration",
                ),
                partial(duration.write, decoded_audio=True),
            )
        mime_type = "video/mp4" if profile == "mp4_mov" else "video/webm"
        metadata = project_video_metadata(video, audio, container, duration.duration(), mime_type)
        return VideoSnapshotProbe(
            metadata,
            video_index,
            audio_index,
            rotation,
            video_sample_aspect_ratio(video),
            duration.normalized_span(video_index),
            duration.normalized_span(audio_index) if audio_index is not None else None,
            sample_rate,
            time_bases.get(audio_index) if audio_index is not None else None,
            inspect_metadata
            and (
                len(streams) != 1 + (audio_index is not None)
                or media_has_authored_metadata(document, streams, container)
            ),
        )
