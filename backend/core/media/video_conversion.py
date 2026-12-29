"""SoAI - Scoped, bounded conversion of local video snapshots [backend/core/media/video_conversion.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import os
from contextlib import AsyncExitStack
from dataclasses import dataclass
from functools import partial
from threading import Event
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import cancellation_cleanup
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import (
    InsufficientDiskSpaceError,
    SoAITimeoutError,
    ValidationError,
)
from core.files.content_errors import build_conversion_consent_error
from core.files.conversion_staging import (
    ConversionResources,
    ConvertedFile,
    open_reserved_conversion_output,
    scoped_file_conversion,
)
from core.filesystem.operation_errors import is_filesystem_capacity_error
from core.media.process_runtime import (
    build_media_process_error,
    probe_media_encoders,
    resolve_managed_media_executables,
)
from core.media.video_encoding import (
    require_video_input_profile,
    require_video_output_profile,
    video_encoding,
)
from core.media.video_snapshot_probe import VideoSnapshotReader
from core.media.video_source_snapshot import (
    open_video_source_snapshot,
    require_video_source_identity,
)
from core.media.video_transcode import VideoTranscode
from core.validation.strict_numbers import (
    require_finite_float_strict,
    require_non_negative_int_strict,
    require_positive_int_strict,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from contextlib import AbstractAsyncContextManager

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.concurrency.deadlines import MonotonicDeadline
    from core.concurrency.protocols import CancellationTokenProtocol
    from core.media.conversion_geometry import ConversionGeometry
    from core.media.types import VideoProbeResult
    from core.media.video_encoding import VideoInputProfile, VideoOutputProfile

__all__ = ("ConvertedVideo", "VideoConversionLimits", "convert_video")

_OPERATION = "Video conversion"


@dataclass(frozen=True, slots=True)
class VideoConversionLimits:
    input_bytes: int
    duration_seconds: float
    decoded_pixels: int
    output_bytes: int

    def __post_init__(self) -> None:
        for limit in (self.input_bytes, self.decoded_pixels, self.output_bytes):
            require_positive_int_strict(limit, error_message="Video limits must be positive.")
        if (
            require_finite_float_strict(
                self.duration_seconds, error_message="The video duration limit must be finite."
            )
            <= 0
        ):
            raise ValidationError("The video duration limit must be positive.")


@dataclass(frozen=True, slots=True)
class ConvertedVideo(ConvertedFile):
    metadata: VideoProbeResult


async def _release(cleanup: Callable[[], None], pool: BoundedBlockingPool, task_name: str) -> None:
    await cancellation_cleanup(
        run_joined_thread_call(
            cleanup,
            task_name=task_name,
            pool=pool,
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        ),
        retain_resources_until_complete=True,
    )


async def _prepare(
    directory: str,
    *,
    conversion: VideoTranscode,
    limits: VideoConversionLimits,
    resources: ConversionResources,
    descriptor: int,
    input_profile: VideoInputProfile,
    output_profile: VideoOutputProfile,
) -> ConvertedVideo:
    try:
        async with AsyncExitStack() as files:
            conversion.check()
            identity = await run_joined_thread_call(
                require_video_source_identity,
                descriptor,
                limits.input_bytes,
                task_name="video-source-identity",
                pool=resources.pool,
                admission_deadline=conversion.deadline,
                retain_resources_until_complete=True,
                preserve_cancellation_requests=True,
            )
            executable, probe = await resolve_managed_media_executables(
                deadline=conversion.deadline
            )
            encoders = await probe_media_encoders(executable, resources.pool, conversion.deadline)
            encoding = video_encoding(output_profile, encoders)
            stopped = Event()
            independent = await run_joined_thread_call(
                partial(
                    open_video_source_snapshot,
                    descriptor,
                    identity,
                    directory=directory,
                    storage=resources.storage,
                    cancellation=conversion.cancellation,
                    deadline=conversion.deadline,
                    stopped=stopped,
                ),
                task_name="video-source-open",
                pool=resources.pool,
                admission_deadline=conversion.deadline,
                retain_resources_until_complete=True,
                preserve_cancellation_requests=True,
                cancelled_result_cleanup=os.close,
                cancelled_result_cleanup_pool=resources.pool,
                on_cancel=stopped.set,
            )
            files.push_async_callback(
                _release, partial(os.close, independent), resources.pool, "video-source-close"
            )
            reader = VideoSnapshotReader(probe, resources.pool, conversion.deadline)
            source = await reader.probe(
                independent,
                profile=input_profile,
                maximum_pixels=limits.decoded_pixels,
                maximum_duration=limits.duration_seconds,
                inspect_metadata=conversion.allow_metadata_loss is not None,
            )
            if source.metadata_changes and conversion.allow_metadata_loss is False:
                raise build_conversion_consent_error(
                    "Video conversion can omit additional tracks, chapters or metadata."
                )
            if source.audio_index is not None:
                encoding.require_audio_encoder(encoders)
            conversion.check()
            output, path = await files.enter_async_context(
                open_reserved_conversion_output(
                    directory,
                    f".{encoding.muxer}",
                    maximum_bytes=limits.output_bytes,
                    storage=resources.storage,
                    pool=resources.pool,
                    deadline=conversion.deadline,
                    operation=_OPERATION,
                )
            )
            metadata, size = await conversion.encode(
                independent,
                identity,
                descriptor,
                reader,
                input_profile,
                encoding,
                executable,
                source,
                output,
                limits.decoded_pixels,
            )
        return ConvertedVideo(
            path, size, metadata.mime_type, metadata, metadata_changed=source.metadata_changes
        )
    except TimeoutError as error:
        raise SoAITimeoutError("Video conversion timed out.") from error
    except OSError as error:
        if is_filesystem_capacity_error(error):
            raise InsufficientDiskSpaceError("Video staging exhausted disk space.") from error
        raise build_media_process_error("Video conversion could not finish safely.") from error


def convert_video(
    source_descriptor: int,
    *,
    input_profile: VideoInputProfile,
    limits: VideoConversionLimits,
    deadline: MonotonicDeadline,
    cancellation: CancellationTokenProtocol,
    resources: ConversionResources,
    output_profile: VideoOutputProfile = "mp4_h264",
    resize: ConversionGeometry | None = None,
    allow_metadata_loss: bool | None = None,
) -> AbstractAsyncContextManager[ConvertedVideo]:
    descriptor = require_non_negative_int_strict(
        source_descriptor, error_message="Video conversion requires a file descriptor."
    )
    require_video_input_profile(input_profile)
    require_video_output_profile(output_profile)
    conversion = VideoTranscode(resources.pool, deadline, cancellation, resize, allow_metadata_loss)
    return scoped_file_conversion(
        partial(
            _prepare,
            conversion=conversion,
            limits=limits,
            resources=resources,
            descriptor=descriptor,
            input_profile=input_profile,
            output_profile=output_profile,
        ),
        resources=resources,
        deadline=deadline,
        cancellation=cancellation,
    )
