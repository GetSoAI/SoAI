"""SoAI - Bounded provider video frame projection [backend/features/api/runtime/webui_attachments/provider_video_projection.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from core.concurrency.deadlines import MonotonicDeadline, deadline_after
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exceptions import SoAIError
from core.files.temp_directory_scope import scoped_temp_directory
from core.files.upload_policy import resolve_temp_directory_runtime
from core.media.frame_extraction import extract_video_frame_to_file
from core.media.frame_geometry import compute_frame_target
from core.media.job_storage import remove_media_file
from core.media.media_source import MediaFileSource, scoped_media_source
from core.media.probing import probe_video
from core.media.video_frame_sampling import generate_bounded_video_frame_timestamps
from core.types.json_value import copy_json_dict_list
from features.api.runtime.webui_attachments.provider_image_projection import (
    ProviderImageProjection,
    shape_descriptor_image_for_provider,
)
from features.api.runtime.webui_attachments.provider_video_budget import (
    build_provider_video_image_authority,
)

if TYPE_CHECKING:
    from typing import Literal

    from core.concurrency.bounded_blocking import BoundedBlockingPool
    from core.config.protocols import ConfigProtocol
    from core.hardware.protocols_storage import StorageManagerProtocol
    from core.media.vision_image_policy import VisionImagePolicy
    from core.types.json import JSONDict
    from features.api.runtime.webui_attachments.provider_video_budget import (
        ProviderVideoAllocation,
        ProviderVideoImageAuthority,
    )
    from features.api.runtime.webui_attachments.provider_video_settings import (
        ProviderVideoSettings,
    )

    type ProviderVideoProjectionStatus = Literal["complete", "degraded", "failed"]

__all__ = ("ProviderVideoProjection", "project_video_snapshot_for_provider")

_FRAME_CADENCE_PER_SECOND = 1.0


@dataclass(frozen=True, slots=True)
class ProviderVideoProjection:
    status: ProviderVideoProjectionStatus
    parts: tuple[JSONDict, ...]
    sampled_frames: int
    projected_frames: int
    reason: str | None
    image_authority: ProviderVideoImageAuthority | None = None

    def copy_parts(self) -> list[JSONDict]:
        return copy_json_dict_list(list(self.parts))

    def copy(self) -> ProviderVideoProjection:
        return ProviderVideoProjection(
            status=self.status,
            parts=tuple(self.copy_parts()),
            sampled_frames=self.sampled_frames,
            projected_frames=self.projected_frames,
            reason=self.reason,
            image_authority=self.image_authority,
        )


def _timestamp_label(
    timestamp_seconds: float,
    *,
    frame_number: int,
    frame_count: int,
) -> str:
    milliseconds = max(0, round(timestamp_seconds * 1000.0))
    hours, remainder = divmod(milliseconds, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, remaining_milliseconds = divmod(remainder, 1000)
    timestamp = f"{hours:02d}:{minutes:02d}:{seconds:02d}.{remaining_milliseconds:03d}"
    return f"Video frame {frame_number}/{frame_count} at {timestamp}"


def _encoded_chars(part: JSONDict) -> int:
    image_url = part.get("image_url")
    url = image_url.get("url") if isinstance(image_url, dict) else None
    if not isinstance(url, str):
        return 0
    separator_index = url.find(",")
    return len(url) if separator_index < 0 else len(url) - separator_index - 1


async def _shape_frame(
    *,
    frame_path: str,
    config: ConfigProtocol,
    max_encoded_chars: int,
    pool: BoundedBlockingPool,
    deadline: MonotonicDeadline,
) -> ProviderImageProjection:
    async with scoped_media_source(frame_path, pool=pool, deadline=deadline) as frame:
        shaped = await run_joined_thread_call(
            partial(
                shape_descriptor_image_for_provider,
                descriptor=frame.descriptor,
                declared_content_type="image/jpeg",
                config=config,
                max_encoded_chars=max_encoded_chars,
                formats=("image/webp", "image/png"),
            ),
            task_name="provider-video-frame-image-shape",
            pool=pool,
            admission_deadline=deadline,
            retain_resources_until_complete=True,
            preserve_cancellation_requests=True,
        )
    return shaped


async def _extract_frame(
    *,
    source: MediaFileSource,
    frame_path: str,
    stream_index: int,
    timestamp_seconds: float,
    width: int,
    height: int,
    deadline: MonotonicDeadline,
    config: ConfigProtocol,
    storage_manager: StorageManagerProtocol,
) -> None:
    max_pixels = config.get_int("SERVER.WEBUI.PROVIDER_IMAGE.MAX_PIXELS")
    target = compute_frame_target(width, height, max_pixels)
    await extract_video_frame_to_file(
        output_path=frame_path,
        storage=storage_manager,
        operation="webui.attachments.provider_video.frame",
        details={"timestamp_seconds": timestamp_seconds},
        stdin_descriptor=await source.prepare_input(deadline),
        pool=source.pool,
        stream_index=stream_index,
        timestamp_seconds=timestamp_seconds,
        target=target,
        jpeg_quality=config.get_int("SERVER.WEBUI.PROVIDER_IMAGE.JPEG_QUALITY"),
        deadline=deadline,
    )


def _result(
    *,
    parts: list[JSONDict],
    sampled_frames: int,
    projected_frames: int,
    reason: str | None,
    allocation: ProviderVideoAllocation | None = None,
    vision_policies: tuple[VisionImagePolicy, ...] = (),
) -> ProviderVideoProjection:
    if projected_frames == sampled_frames and reason is None:
        status: ProviderVideoProjectionStatus = "complete"
    elif projected_frames > 0:
        status = "degraded"
    else:
        status = "failed"
    authority = (
        build_provider_video_image_authority(allocation, vision_policies)
        if allocation is not None
        else None
    )
    return ProviderVideoProjection(
        status=status,
        parts=tuple(copy_json_dict_list(parts)),
        sampled_frames=sampled_frames,
        projected_frames=projected_frames,
        reason=reason,
        image_authority=authority,
    )


async def _project_with_deadline(
    *,
    source_path: str,
    deadline: MonotonicDeadline,
    pool: BoundedBlockingPool,
    allocation: ProviderVideoAllocation,
    config: ConfigProtocol,
    storage_manager: StorageManagerProtocol,
) -> ProviderVideoProjection:
    async with scoped_media_source(source_path, pool=pool, deadline=deadline) as source:
        return await _project_source(
            source,
            allocation=allocation,
            config=config,
            storage_manager=storage_manager,
            deadline=deadline,
            pool=pool,
        )


async def _project_source(
    source: MediaFileSource,
    *,
    allocation: ProviderVideoAllocation,
    config: ConfigProtocol,
    storage_manager: StorageManagerProtocol,
    deadline: MonotonicDeadline,
    pool: BoundedBlockingPool,
) -> ProviderVideoProjection:
    probe = await probe_video(source, timeout_seconds=deadline.remaining_seconds())
    timestamps = generate_bounded_video_frame_timestamps(
        duration_seconds=probe.duration_seconds,
        frames_per_second=_FRAME_CADENCE_PER_SECOND,
        maximum_frames=allocation.maximum_frames,
    )
    parts: list[JSONDict] = []
    vision_policies: list[VisionImagePolicy] = []
    projected_frames = 0
    remaining_chars = allocation.maximum_encoded_chars
    frame_failure = False
    async with scoped_temp_directory(
        directory=resolve_temp_directory_runtime(config),
        prefix="provider-video-",
        operation_label="provider-video-projection",
        pool=pool,
        deadline=deadline,
    ) as scratch_dir:
        for frame_index, timestamp_seconds in enumerate(timestamps):
            if deadline.expired():
                return _result(
                    parts=parts,
                    sampled_frames=len(timestamps),
                    projected_frames=projected_frames,
                    reason="Video frame projection timed out.",
                    allocation=allocation,
                    vision_policies=tuple(vision_policies),
                )
            frame_path = os.path.join(scratch_dir, f"frame-{frame_index:06d}.jpg")
            try:
                await _extract_frame(
                    source=source,
                    frame_path=frame_path,
                    timestamp_seconds=timestamp_seconds,
                    width=probe.display_width or probe.width,
                    height=probe.display_height or probe.height,
                    stream_index=probe.video_index,
                    deadline=deadline,
                    config=config,
                    storage_manager=storage_manager,
                )
                await source.verify(deadline)
                shaped = await _shape_frame(
                    frame_path=frame_path,
                    config=config,
                    max_encoded_chars=remaining_chars,
                    pool=pool,
                    deadline=deadline,
                )
            except (OSError, SoAIError):
                frame_failure = True
                continue
            finally:
                await run_joined_thread_call(
                    remove_media_file,
                    frame_path,
                    task_name="provider-video-frame-remove",
                    pool=pool,
                    preserve_cancellation_requests=True,
                    retain_resources_until_complete=True,
                )
            if not shaped.parts:
                frame_failure = True
                continue
            image_part = shaped.parts[0]
            encoded_chars = _encoded_chars(image_part)
            if encoded_chars <= 0 or encoded_chars > remaining_chars:
                frame_failure = True
                continue
            remaining_chars -= encoded_chars
            projected_frames += 1
            vision_policies.extend(shaped.vision_policies)
            parts.extend(
                (
                    {
                        "type": "text",
                        "text": _timestamp_label(
                            timestamp_seconds,
                            frame_number=frame_index + 1,
                            frame_count=len(timestamps),
                        ),
                    },
                    image_part,
                ),
            )
    await source.verify(deadline)
    reason = "Some video frames were unavailable." if frame_failure else None
    return _result(
        parts=parts,
        sampled_frames=len(timestamps),
        projected_frames=projected_frames,
        reason=reason,
        allocation=allocation,
        vision_policies=tuple(vision_policies),
    )


async def project_video_snapshot_for_provider(
    *,
    source_path: str,
    allocation: ProviderVideoAllocation,
    settings: ProviderVideoSettings,
    config: ConfigProtocol,
    storage_manager: StorageManagerProtocol,
    semaphore: asyncio.Semaphore,
    pool: BoundedBlockingPool,
) -> ProviderVideoProjection:
    try:
        deadline = deadline_after(settings.projection_timeout_sec)
        async with asyncio.timeout_at(deadline.deadline_monotonic):
            async with semaphore:
                return await _project_with_deadline(
                    source_path=source_path,
                    allocation=allocation,
                    deadline=deadline,
                    pool=pool,
                    config=config,
                    storage_manager=storage_manager,
                )
    except TimeoutError:
        return _result(
            parts=[],
            sampled_frames=allocation.maximum_frames,
            projected_frames=0,
            reason="Video frame projection timed out.",
        )
    except (OSError, SoAIError):
        return _result(
            parts=[],
            sampled_frames=allocation.maximum_frames,
            projected_frames=0,
            reason="Video frames were unavailable.",
        )
