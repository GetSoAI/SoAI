"""SoAI - MCP read_video parse stage orchestration (frames, audio, preview) [backend/mcp/tools/read_video_parse.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.concurrency.deadlines import deadline_after
from core.errors.exceptions import StateError
from core.media.probing import probe_video_descriptor
from core.media.process_runtime import resolve_managed_media_executables
from mcp.tools.read_video_audio import ReadVideoAudioJob, extract_audio
from mcp.tools.read_video_engine_types import ReadVideoExtraction
from mcp.tools.read_video_frames import ReadVideoFrameJob, extract_frames
from mcp.tools.read_video_identity import open_read_video_source
from mcp.tools.read_video_preview import ReadVideoPreviewJob, build_preview_clip

if TYPE_CHECKING:
    from core.media.job_storage import MediaJobPaths
    from core.read_video.records import ReadVideoJobRecord
    from mcp.tools.read_video_engine_types import ReadVideoEngineDeps
    from mcp.tools.read_video_preview import ReadVideoPreviewResult
    from mcp.tools.read_video_progress_tracker import ReadVideoProgressTracker

__all__ = ("run_parse_stages",)

_STAGE_FRAMES = "extracting_frames"
_STAGE_AUDIO = "transcribing_audio"
_STAGE_PREVIEW = "building_preview"


async def run_parse_stages(
    job: ReadVideoJobRecord,
    *,
    deps: ReadVideoEngineDeps,
    tracker: ReadVideoProgressTracker,
    paths: MediaJobPaths,
    scratch_dir: str,
    preview_start_seconds: float,
) -> ReadVideoPreviewResult | None:
    lease_token = job.lease_token
    if lease_token is None:
        raise StateError("Video parsing requires an active processing lease.")
    deadline = deadline_after(deps.config.probe_timeout_sec)
    async with open_read_video_source(
        job.source_path,
        workspace=deps.workspace,
        protected_paths=deps.protected_paths,
        pool=deps.file_content_pool,
        deadline=deadline,
        expected=job.source_signature,
    ) as source:
        executable, probe_executable = await resolve_managed_media_executables(deadline=deadline)
        tracker.set_stage(_STAGE_FRAMES)
        metadata, video_index, audio_index = await probe_video_descriptor(
            await source.prepare_input(deadline),
            executable=probe_executable,
            deadline=deadline,
            pool=source.pool,
            source_path=job.source_path,
        )
        await source.verify()
        display_width = metadata.display_width or metadata.width
        display_height = metadata.display_height or metadata.height
        extraction = ReadVideoExtraction(
            job.job_id,
            lease_token,
            source,
            executable,
            job.range_start_seconds,
            job.range_end_seconds,
            scratch_dir,
        )
        await extract_frames(
            ReadVideoFrameJob(
                extraction=extraction,
                stream_index=video_index,
                frames_per_second=job.frames_per_second,
                source_width=job.source_width,
                source_height=job.source_height,
                paths=paths,
                display_width=display_width,
                display_height=display_height,
            ),
            config=deps.config,
            repository=deps.repository,
            operation_status=deps.task_registry.database_operation_status,
            storage_manager=deps.storage_manager,
            on_progress=tracker.on_frames,
            mutation_locks=deps.mutation_locks,
            clock=deps.clock,
            pool=deps.file_content_pool,
        )
        if job.include_audio and audio_index is not None:
            tracker.set_stage(_STAGE_AUDIO)
            await extract_audio(
                ReadVideoAudioJob(
                    extraction=extraction,
                    stream_index=audio_index,
                ),
                config=deps.config,
                repository=deps.repository,
                storage_manager=deps.storage_manager,
                transcriber=deps.transcriber,
                request_context=deps.speech_request_context,
                on_progress=tracker.on_audio,
            )
        tracker.set_stage(_STAGE_PREVIEW)
        await tracker.flush_now()
        preview = await build_preview_clip(
            ReadVideoPreviewJob(
                job_id=job.job_id,
                source=source,
                start_seconds=preview_start_seconds,
                range_end_seconds=job.range_end_seconds,
                source_width=display_width,
                source_height=display_height,
                video_index=video_index,
                audio_index=audio_index if job.include_audio else None,
                scratch_dir=scratch_dir,
            ),
            config=deps.config,
            storage_manager=deps.storage_manager,
            executables=(executable, probe_executable),
        )
        await source.verify()
        return preview
