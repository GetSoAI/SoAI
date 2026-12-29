"""SoAI - Bounded FFmpeg video transcoding into a reserved stage [backend/core/media/video_transcode.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import TYPE_CHECKING

from core.concurrency.cancellation import check_cancellation_deadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import ValidationError
from core.files.content_verification import require_descriptor_snapshot_identity
from core.files.staged_transfer import STAGED_TRANSFER_CHUNK_SIZE
from core.media.image_contracts import ImageGeometry
from core.media.process_runtime import (
    build_media_process_error,
    media_process_base_argv,
    require_media_process_success,
)
from core.media.video_encoding import aac_audio_arguments, video_descriptor_input
from core.system.async_process_capture import run_argv_capture_bytes_async

if TYPE_CHECKING:
    from collections.abc import Sequence

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.files.conversion_staging import ConversionStageWriter
    from core.files.file_identity import FileIdentity
    from core.media.conversion_geometry import ConversionGeometry
    from core.media.types import VideoProbeResult
    from core.media.video_encoding import VideoEncoding, VideoInputProfile
    from core.media.video_snapshot_probe import VideoSnapshotProbe, VideoSnapshotReader

__all__ = ("VideoTranscode", "encode_video_stage")


_OPERATION = "Video conversion"
_TIMELINE_TOLERANCE_SECONDS = 0.1
_AAC_FRAME_SAMPLES = 1024


async def encode_video_stage(
    argv: Sequence[str],
    source_descriptor: int,
    writer: ConversionStageWriter,
    *,
    operation: str,
) -> int:
    result = await run_argv_capture_bytes_async(
        argv,
        stdin_descriptor=source_descriptor,
        deadline=writer.deadline,
        preparation_pool=writer.pool,
        max_stdout_bytes=writer.maximum_bytes,
        stderr_tail_bytes=4096,
        stdout_sink=writer.write,
        sink_batch_bytes=STAGED_TRANSFER_CHUNK_SIZE,
    )
    require_media_process_success(result, dependency_name="ffmpeg", operation_name=operation)
    if not writer.size_bytes:
        raise build_media_process_error("The converter produced an empty video.")
    await writer.verify_size()
    return writer.size_bytes


def _require_matching_track_spans(source: VideoSnapshotProbe, staged: VideoSnapshotProbe) -> None:
    if any(
        abs(before - after) > Fraction(str(_TIMELINE_TOLERANCE_SECONDS))
        for before, after in zip(source.video_span, staged.video_span, strict=True)
    ):
        raise build_media_process_error("The staged video track differs from the source timeline.")
    if source.audio_span is None or staged.audio_span is None:
        return
    tolerance = Fraction(str(_TIMELINE_TOLERANCE_SECONDS))
    if staged.metadata.audio_codec == "aac":
        if not staged.audio_sample_rate or staged.audio_time_base is None:
            raise build_media_process_error("The staged AAC track has invalid timing metadata.")
        tolerance = max(tolerance, Fraction(_AAC_FRAME_SAMPLES, staged.audio_sample_rate))
        tolerance += max(source.audio_time_base or 0, staged.audio_time_base)
    if any(
        abs(before - after) > tolerance
        for before, after in zip(source.audio_span, staged.audio_span, strict=True)
    ):
        raise build_media_process_error("The staged audio track differs from the source timeline.")


@dataclass(frozen=True, slots=True)
class VideoTranscode:
    pool: BoundedBlockingPool
    deadline: MonotonicDeadline
    cancellation: CancellationTokenProtocol
    resize: ConversionGeometry | None = None
    allow_metadata_loss: bool | None = None

    def check(self) -> None:
        check_cancellation_deadline(
            self.cancellation.thread_event, self.deadline, operation=_OPERATION
        )

    async def encode(
        self,
        descriptor: int,
        identity: FileIdentity,
        borrowed_descriptor: int,
        reader: VideoSnapshotReader,
        input_profile: VideoInputProfile,
        encoding: VideoEncoding,
        executable: str,
        source: VideoSnapshotProbe,
        output: ConversionStageWriter,
        maximum_pixels: int,
    ) -> tuple[VideoProbeResult, int]:
        width, height = source.metadata.width, source.metadata.height
        sample_aspect_ratio = source.sample_aspect_ratio
        if source.rotation in (90, 270):
            width, height = height, width
            sample_aspect_ratio = 1 / sample_aspect_ratio
        original = ImageGeometry(width, height)
        alignment = (
            1 if self.allow_metadata_loss is not None and encoding.video_codec == "vp9" else 2
        )
        if (
            self.allow_metadata_loss is False
            and self.resize is None
            and (width % alignment or height % alignment)
        ):
            raise ValidationError("Set compatible dimensions for the requested video codec.")
        geometry = (
            self.resize.resolve(original, maximum_pixels, alignment) if self.resize else original
        )
        filters = [f"crop=w=if(eq(iw\\,{width})*eq(ih\\,{height})\\,iw\\,0):h=ih:exact=1"]
        if geometry != original:
            sample_aspect_ratio *= Fraction(width * geometry.height, height * geometry.width)
            filters.append(f"scale={geometry.width}:{geometry.height}:flags=lanczos")
        padded_width = (geometry.width + alignment - 1) // alignment * alignment
        padded_height = (geometry.height + alignment - 1) // alignment * alignment
        if (padded_width, padded_height) != (geometry.width, geometry.height):
            if (
                self.allow_metadata_loss is not None
                and padded_width * padded_height > maximum_pixels
            ):
                raise ValidationError("Set dimensions within the output pixel limit.")
            filters.append(f"pad={padded_width}:{padded_height}:0:0")
        audio_arguments: tuple[str, ...] = ("-an",)
        if source.audio_index is not None:
            audio_arguments = (
                "-map",
                f"0:{source.audio_index}",
                "-threads:a",
                "1",
                *(
                    aac_audio_arguments("128k")
                    if encoding.audio_encoder == "aac"
                    else ("-c:a", encoding.audio_encoder, "-b:a", "128k")
                ),
            )
        base = media_process_base_argv(executable)
        await reader.rewind(descriptor)
        await self._verify_source(borrowed_descriptor, identity)
        written = await encode_video_stage(
            (
                *base,
                "-xerror",
                "-err_detect",
                "explode",
                "-abort_on",
                "empty_output_stream",
                "-filter_threads",
                "1",
                "-copyts",
                "-start_at_zero",
                "-threads",
                "1",
                *video_descriptor_input(
                    input_profile, min(2_147_483_647, width * height * 4 + 65_536)
                ),
                "-i",
                "fd:",
                "-map",
                f"0:{source.video_index}",
                "-map_metadata",
                "-1",
                "-map_chapters",
                "-1",
                "-vf",
                ",".join(filters),
                "-fps_mode",
                "passthrough",
                *encoding.video_arguments,
                "-threads:v",
                "2",
                *audio_arguments,
                *encoding.muxing_arguments,
                "-f",
                encoding.muxer,
                "pipe:1",
            ),
            descriptor,
            output,
            operation=_OPERATION,
        )
        staged = await reader.probe(
            output.handle.fileno(),
            profile="mp4_mov" if encoding.muxer == "mp4" else "webm_matroska",
            maximum_pixels=padded_width * padded_height,
            maximum_duration=float("inf"),
        )
        metadata = staged.metadata
        expected_display_width = padded_width * sample_aspect_ratio
        display_width_error = abs(
            padded_width * staged.sample_aspect_ratio - expected_display_width
        )
        display_aspect = expected_display_width / padded_height
        if display_width_error > max(Fraction(1), display_aspect) / 2:
            raise build_media_process_error(
                "The staged video differs from the source display aspect."
            )
        audio_codec = encoding.audio_codec if source.audio_index is not None else None
        if (
            (metadata.width, metadata.height) != (padded_width, padded_height)
            or metadata.video_codec != encoding.video_codec
            or metadata.audio_present != (source.audio_index is not None)
            or metadata.audio_codec != audio_codec
            or staged.rotation
        ):
            raise build_media_process_error("The staged video differs from its verified profile.")
        if (
            abs(metadata.duration_seconds - source.metadata.duration_seconds)
            > _TIMELINE_TOLERANCE_SECONDS
        ):
            raise build_media_process_error("The staged video differs from the source timeline.")
        _require_matching_track_spans(source, staged)
        await self._verify_source(borrowed_descriptor, identity)
        self.check()
        return metadata, written

    async def _verify_source(self, descriptor: int, identity: FileIdentity) -> None:
        await run_joined_thread_call(
            require_descriptor_snapshot_identity,
            descriptor,
            identity,
            pool=self.pool,
            admission_deadline=self.deadline,
            task_name="video-source-verify",
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )
