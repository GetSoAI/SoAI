"""SoAI - Video frame extraction and OCR [backend/files/parsers/media/video_frame_ocr.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.concurrency.deadlines import MonotonicDeadline
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_handled_exception
from core.errors.exceptions import (
    InsufficientDiskSpaceError,
    PayloadTooLargeError,
    ProcessError,
    SoAITimeoutError,
)
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.files.parse_execution import raise_if_parse_cancelled, report_parse_progress
from core.files.temp_directory_scope import scoped_temp_directory
from core.files.upload_policy import resolve_temp_directory_runtime
from core.logging.trace import get_logger
from core.media.cancellation import await_media_operation
from core.media.frame_extraction import extract_video_frame_to_file
from core.media.frame_geometry import compute_frame_target
from core.media.job_storage import remove_media_file
from core.media.types import OcrFrameText
from core.media.video_frame_sampling import generate_bounded_video_frame_timestamps

if TYPE_CHECKING:
    from core.config.protocols import ConfigProtocol
    from core.files.types import ParseExecutionContext
    from core.hardware.protocols_storage import StorageManagerProtocol
    from core.media.config import MediaParsingConfig
    from core.media.media_source import MediaFileSource
    from core.media.protocols import MediaOcrRuntimeProtocol
    from core.media.types import VideoProbeResult

__all__ = ("VideoFrameOcrResult", "read_video_ocr_frames")

_FRAME_FAILURE_EXCEPTIONS: tuple[type[Exception], ...] = (
    InsufficientDiskSpaceError,
    OSError,
    PayloadTooLargeError,
    ProcessError,
    *RECOVERABLE_EXCEPTIONS,
)
_LOGGER_NAME = "SoAI.files.parsers.video_frame_ocr"
_OPERATION_FRAME_EXTRACTION = "files.parsers.video.frame_extraction"


@dataclass(frozen=True, slots=True)
class VideoFrameOcrResult:
    frames: tuple[OcrFrameText, ...]
    incomplete: bool


async def read_video_ocr_frames(
    *,
    context: ParseExecutionContext,
    probe: VideoProbeResult,
    source: MediaFileSource,
    media_config: MediaParsingConfig,
    config: ConfigProtocol,
    storage_manager: StorageManagerProtocol,
    ocr_runtime: MediaOcrRuntimeProtocol,
) -> VideoFrameOcrResult:
    timestamps = generate_bounded_video_frame_timestamps(
        duration_seconds=probe.duration_seconds,
        frames_per_second=media_config.video_ocr_frames_per_second,
        maximum_frames=media_config.video_ocr_max_frames,
    )
    target = compute_frame_target(
        probe.display_width or probe.width,
        probe.display_height or probe.height,
        media_config.max_frame_pixels,
    )
    frames: list[OcrFrameText] = []
    incomplete = False
    failure_logged = False
    async with scoped_temp_directory(
        directory=resolve_temp_directory_runtime(config),
        prefix="media-video-ocr-",
        operation_label="media-video-ocr",
        pool=source.pool,
    ) as scratch_dir:
        for frame_index, timestamp in enumerate(timestamps):
            raise_if_parse_cancelled(context)
            remaining = context.extraction_deadline - time.monotonic()
            if remaining <= 0:
                raise SoAITimeoutError("Video extraction deadline expired.")
            frame_path = os.path.join(scratch_dir, f"frame-{frame_index:06d}.jpg")
            frame_failed = False
            try:
                deadline = MonotonicDeadline(
                    min(
                        context.extraction_deadline,
                        time.monotonic() + media_config.frame_extraction_timeout_sec,
                    )
                )
                await await_media_operation(
                    extract_video_frame_to_file(
                        output_path=frame_path,
                        storage=storage_manager,
                        operation="files.parsers.video.frame",
                        details={"frame_index": frame_index},
                        stdin_descriptor=await source.prepare_input(deadline),
                        pool=source.pool,
                        stream_index=probe.video_index,
                        timestamp_seconds=timestamp,
                        target=target,
                        jpeg_quality=media_config.jpeg_quality,
                        deadline=deadline,
                    ),
                    context.cancellation_token,
                    extraction_deadline=context.extraction_deadline,
                )
                raise_if_parse_cancelled(context)
                await source.verify(deadline)
                frames.append(
                    await await_media_operation(
                        ocr_runtime.read_frame(
                            frame_path=frame_path,
                            ocr_language=context.ocr_language,
                            timestamp_seconds=timestamp,
                            timeout_seconds=min(
                                context.remaining_seconds(),
                                media_config.ocr_frame_timeout_sec,
                            ),
                        ),
                        context.cancellation_token,
                        extraction_deadline=context.extraction_deadline,
                    ),
                )
            except _FRAME_FAILURE_EXCEPTIONS as exception:
                if not failure_logged:
                    log_handled_exception(
                        get_logger(_LOGGER_NAME),
                        coerce_to_soai_error(
                            exception,
                            details={"frame_index": frame_index, "timestamp_seconds": timestamp},
                        ),
                        message="Video frame extraction failed (non-critical).",
                        operation=_OPERATION_FRAME_EXTRACTION,
                        level="debug",
                    )
                    failure_logged = True
                frame_failed = True
            finally:
                await run_joined_thread_call(
                    remove_media_file,
                    frame_path,
                    task_name="media-video-frame-remove",
                    retain_resources_until_complete=True,
                    preserve_cancellation_requests=True,
                )
            if frame_failed:
                incomplete = True
            await report_parse_progress(
                context,
                0.45 + ((frame_index + 1) / len(timestamps)) * 0.55,
                "extracting_visible_text",
            )
    return VideoFrameOcrResult(frames=tuple(frames), incomplete=incomplete)
