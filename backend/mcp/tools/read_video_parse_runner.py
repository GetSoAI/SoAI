"""SoAI - MCP read_video lease acquisition, parse execution, terminal reads [backend/mcp/tools/read_video_parse_runner.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.media.job_storage import build_media_job_paths
from core.read_video.enums import ReadVideoJobStatus, ReadVideoLeaseResult
from mcp.tools.error import MCPToolError
from mcp.tools.read_video_identity import require_unchanged_source_signature
from mcp.tools.read_video_lease_requests import scoped_read_video_lease
from mcp.tools.read_video_page import read_audio_page, read_frame_page
from mcp.tools.read_video_progress_tracker import ReadVideoProgressTracker
from mcp.tools.read_video_response import build_read_video_result
from mcp.tools.read_video_stage_execution import (
    execute_parse_stages_with_lease_heartbeat,
)

if TYPE_CHECKING:
    from core.read_video.records import ReadVideoJobRecord
    from core.types.json import JSONDict
    from mcp.tools.read_video_engine_types import (
        ReadVideoEngineDeps,
        ReadVideoEngineRequest,
    )
    from mcp.tools.read_video_preview import ReadVideoPreviewResult

__all__ = ("fetch_terminal_result", "request_offsets", "run_parse", "validate_cursor_identity")


def validate_cursor_identity(request: ReadVideoEngineRequest, job: ReadVideoJobRecord) -> None:
    if request.cursor is None:
        return
    if request.job_id is not None and request.cursor.job_id != request.job_id:
        raise MCPToolError(-32602, "read_video cursor and job_id refer to different jobs.")
    if request.cursor.job_id != job.job_id:
        raise MCPToolError(-32602, "read_video cursor does not match the resolved job.")


def request_offsets(request: ReadVideoEngineRequest) -> tuple[int, int]:
    if request.cursor is None:
        return 0, 0
    return request.cursor.frame_offset, request.cursor.segment_offset


def _preview_start(job: ReadVideoJobRecord, offset_frames: int) -> float:
    candidate = job.range_start_seconds + offset_frames / job.frames_per_second
    return max(job.range_start_seconds, min(job.range_end_seconds, candidate))


async def run_parse(
    job: ReadVideoJobRecord,
    request: ReadVideoEngineRequest,
    deps: ReadVideoEngineDeps,
) -> JSONDict:
    await require_unchanged_source_signature(job.source_path, job.source_signature)
    paths = await build_media_job_paths(deps.app_config, "read-video", job.job_id)
    async with scoped_read_video_lease(job, request, deps=deps, paths=paths) as (
        outcome,
        token,
        scratch_dir,
    ):
        acquired = outcome.job
        if acquired is None:
            raise MCPToolError(-32602, "read_video job was not found.")
        if outcome.result is ReadVideoLeaseResult.COMPLETED:
            return await fetch_terminal_result(acquired, request, deps)
        offset_frames, offset_segments = request_offsets(request)
        tracker = ReadVideoProgressTracker(
            repository=deps.repository,
            job_id=acquired.job_id,
            lease_token=token,
            config=deps.config,
            on_progress=deps.on_progress,
            clock=deps.clock,
            range_start_seconds=acquired.range_start_seconds,
            frames_per_second=acquired.frames_per_second,
        )
        preview = await execute_parse_stages_with_lease_heartbeat(
            acquired,
            deps=deps,
            tracker=tracker,
            paths=paths,
            scratch_dir=scratch_dir,
            preview_start=_preview_start(acquired, offset_frames),
            token=token,
        )
        final = await deps.repository.get_job_by_id(acquired.job_id)
        if final is None or final.status != ReadVideoJobStatus.COMPLETED:
            raise MCPToolError(-32603, "read_video could not read the completed job.")
        return await _build_result(final, deps, offset_frames, offset_segments, preview)


async def _build_result(
    job: ReadVideoJobRecord,
    deps: ReadVideoEngineDeps,
    offset_frames: int,
    offset_segments: int,
    preview: ReadVideoPreviewResult | None,
) -> JSONDict:
    paths = await build_media_job_paths(deps.app_config, "read-video", job.job_id)
    async with deps.mutation_locks.lock(paths.job_root):
        current = await deps.repository.get_job_by_id(job.job_id)
        if current is None or current.expires_at_ms < deps.clock():
            raise MCPToolError(-32602, "read_video job expired; start a new job.")
        job = current
        frame_page = await read_frame_page(
            deps.repository,
            job,
            start_index=offset_frames,
            limit=job.page_size,
            pool=deps.file_content_pool,
        )
        audio_page = await read_audio_page(
            deps.repository,
            job,
            start_index=offset_segments,
            limit=job.page_size,
        )
    return build_read_video_result(
        job=job,
        status=job.status,
        frame_page=frame_page,
        audio_page=audio_page,
        preview=preview,
        audio_requested=job.include_audio,
        audio_skipped=not job.include_audio or not job.audio_present,
    )


async def fetch_terminal_result(
    job: ReadVideoJobRecord,
    request: ReadVideoEngineRequest,
    deps: ReadVideoEngineDeps,
) -> JSONDict:
    validate_cursor_identity(request, job)
    offset_frames, offset_segments = request_offsets(request)
    return await _build_result(job, deps, offset_frames, offset_segments, None)
