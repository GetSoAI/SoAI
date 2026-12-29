"""SoAI - MCP read_video optional MP4 preview clip builder [backend/mcp/tools/read_video_preview.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from contextlib import AsyncExitStack
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.deadlines import deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import (
    InsufficientDiskSpaceError,
    PayloadTooLargeError,
    ServiceUnavailableError,
    SoAITimeoutError,
    StateError,
    ValidationError,
)
from core.files.content_errors import FileContentChangedError
from core.files.content_verification import require_descriptor_snapshot_identity
from core.files.conversion_staging import open_reserved_conversion_output
from core.files.file_identity import FileIdentity
from core.filesystem.descriptor_io import read_exclusive_regular_descriptor
from core.filesystem.operation_errors import is_filesystem_capacity_error
from core.media.frame_geometry import compute_frame_target
from core.media.job_storage import ensure_secure_directory
from core.media.probing import MediaProbeInputError, probe_video_descriptor
from core.media.process_runtime import (
    MediaProcessError,
    probe_media_encoders,
)
from core.media.video_encoding import build_preview_argv, select_h264_encoder
from core.media.video_transcode import encode_video_stage
from core.serialization.base64_values import encode_base64_ascii

if TYPE_CHECKING:
    from core.hardware.protocols_storage import StorageManagerProtocol
    from mcp.tools.read_video_config import ReadVideoConfig
    from mcp.tools.read_video_identity import ReadVideoSource

__all__ = ("ReadVideoPreviewJob", "ReadVideoPreviewResult", "build_preview_clip")

_PREVIEW_OPERATION = "mcp.tools.read_video.build_preview"
_PREVIEW_CONTENT_TYPE = "video/mp4"
_PREVIEW_DURATION_TOLERANCE_SECONDS = 0.1


@dataclass(frozen=True, slots=True)
class ReadVideoPreviewResult:
    video_base64: str
    content_type: str
    byte_size: int
    width: int
    height: int
    duration_seconds: float
    start_seconds: float
    includes_audio: bool


@dataclass(frozen=True, slots=True)
class ReadVideoPreviewJob:
    job_id: str
    source: ReadVideoSource
    start_seconds: float
    range_end_seconds: float
    source_width: int
    source_height: int
    video_index: int
    audio_index: int | None
    scratch_dir: str


def _read_preview(descriptor: int, maximum_bytes: int, identity: FileIdentity) -> tuple[str, int]:
    os.lseek(descriptor, 0, os.SEEK_SET)
    data = read_exclusive_regular_descriptor(descriptor, maximum_bytes)
    require_descriptor_snapshot_identity(descriptor, identity)
    return encode_base64_ascii(data) if data else "", len(data)


async def build_preview_clip(
    job: ReadVideoPreviewJob,
    *,
    config: ReadVideoConfig,
    storage_manager: StorageManagerProtocol,
    executables: tuple[str, str],
) -> ReadVideoPreviewResult | None:
    duration = min(float(config.video_preview_seconds), job.range_end_seconds - job.start_seconds)
    if duration <= 0.0:
        return None
    pool = job.source.pool
    if pool is None:
        raise StateError("Video preview requires its file-content pool.")
    target = compute_frame_target(
        job.source_width, job.source_height, config.video_preview_max_pixels
    )
    width, height = target.width // 2 * 2, target.height // 2 * 2
    if min(width, height) < 2 or width * height > config.video_preview_max_pixels:
        return None
    maximum_bytes = config.video_preview_max_bytes
    deadline = deadline_after(config.preview_extraction_timeout_sec)
    async with AsyncExitStack() as cleanup:
        try:
            async with asyncio.timeout_at(deadline.deadline_monotonic):
                executable, ffprobe = executables
                encoders = await probe_media_encoders(executable, pool, deadline)
                encoder = select_h264_encoder(encoders)
                if encoder is None or (job.audio_index is not None and "aac" not in encoders):
                    raise ServiceUnavailableError(
                        "An encoder for the video preview is unavailable."
                    )
                await run_joined_thread_call(
                    ensure_secure_directory,
                    job.scratch_dir,
                    task_name="create-video-preview-directory",
                    pool=pool,
                    admission_deadline=deadline,
                    retain_resources_until_complete=True,
                )
                output, _ = await cleanup.enter_async_context(
                    open_reserved_conversion_output(
                        job.scratch_dir,
                        ".mp4",
                        maximum_bytes=maximum_bytes,
                        storage=storage_manager,
                        pool=pool,
                        deadline=deadline,
                        operation=_PREVIEW_OPERATION,
                        reservation_multiplier=config.temp_reservation_safety_multiplier,
                        reservation_details={"job_id": job.job_id},
                        scratch_prefix="preview-",
                    )
                )
                await encode_video_stage(
                    build_preview_argv(
                        job.start_seconds,
                        duration_seconds=duration,
                        target_width=width,
                        target_height=height,
                        crf=config.video_preview_crf,
                        executable=executable,
                        encoder=encoder,
                        video_index=job.video_index,
                        audio_index=job.audio_index,
                    ),
                    await job.source.prepare_input(deadline),
                    output,
                    operation=_PREVIEW_OPERATION,
                )
                staged = output.handle.fileno()
                await run_joined_thread_call(
                    os.lseek,
                    staged,
                    0,
                    os.SEEK_SET,
                    task_name="rewind-video-preview",
                    pool=pool,
                    admission_deadline=deadline,
                    retain_resources_until_complete=True,
                )
                stage_stat = await run_joined_thread_call(
                    os.fstat,
                    staged,
                    task_name="identify-video-preview-output",
                    pool=pool,
                    admission_deadline=deadline,
                    retain_resources_until_complete=True,
                )
                if stage_stat.st_size > maximum_bytes:
                    raise PayloadTooLargeError("The video preview exceeds its byte limit.")
                metadata, _, _ = await probe_video_descriptor(
                    staged,
                    executable=ffprobe,
                    deadline=deadline,
                    pool=pool,
                )
                if (
                    metadata.video_codec != "h264"
                    or (metadata.width, metadata.height) != (width, height)
                    or (
                        metadata.audio_present
                        and (job.audio_index is None or metadata.audio_codec != "aac")
                    )
                ):
                    raise MediaProbeInputError(
                        "The staged preview differs from its expected video profile."
                    )
                if metadata.duration_seconds > duration + _PREVIEW_DURATION_TOLERANCE_SECONDS:
                    raise MediaProbeInputError("The staged preview exceeds the requested interval.")
                encoded, byte_size = await run_joined_thread_call(
                    _read_preview,
                    staged,
                    maximum_bytes,
                    FileIdentity.from_stat(stage_stat),
                    task_name="read-video-preview",
                    pool=pool,
                    admission_deadline=deadline,
                    retain_resources_until_complete=True,
                )
                await job.source.verify()
        except (
            FileContentChangedError,
            InsufficientDiskSpaceError,
            MediaProcessError,
            PayloadTooLargeError,
            ServiceUnavailableError,
            SoAITimeoutError,
            TimeoutError,
            ValidationError,
        ):
            return None
        except OSError as exception:
            if not is_filesystem_capacity_error(exception):
                raise
            return None
    if not byte_size or deadline.expired():
        return None
    return ReadVideoPreviewResult(
        video_base64=encoded,
        content_type=_PREVIEW_CONTENT_TYPE,
        byte_size=byte_size,
        width=metadata.width,
        height=metadata.height,
        duration_seconds=metadata.duration_seconds,
        start_seconds=job.start_seconds,
        includes_audio=metadata.audio_present,
    )
