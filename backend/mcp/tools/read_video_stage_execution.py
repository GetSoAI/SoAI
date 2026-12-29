"""SoAI - MCP read_video parse stage execution with lease heartbeat [backend/mcp/tools/read_video_stage_execution.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import cancellation_cleanup, deliver_pending_cancellation
from core.concurrency.task_groups import cancel_and_await
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.public_projection import project_public_error
from core.logging.trace import get_logger
from core.media.speech_errors import (
    TRANSCRIPTION_MODEL_UNAVAILABLE_CODE,
    SpeechToTextUnavailableError,
)
from core.read_video.enums import ReadVideoJobStatus
from mcp.tools.error import MCPToolError
from mcp.tools.read_video_engine_lease import finalize_with_lease, require_read_video_lease_write
from mcp.tools.read_video_parse import run_parse_stages
from mcp.tools.read_video_progress_tracker import resolve_read_video_lease_ttl_ms

if TYPE_CHECKING:
    from core.media.job_storage import MediaJobPaths
    from core.read_video.records import ReadVideoJobRecord
    from mcp.tools.read_video_engine_types import ReadVideoEngineDeps
    from mcp.tools.read_video_preview import ReadVideoPreviewResult
    from mcp.tools.read_video_progress_tracker import ReadVideoProgressTracker

__all__ = ("execute_parse_stages_with_lease_heartbeat",)

_LOGGER_NAME = "SoAI.mcp.tools.read_video.stage_execution"
_OPERATION_READ_VIDEO_STAGE_EXECUTION = "mcp.tools.read_video.stage_execution"


async def _cancelled_parse_status(
    job: ReadVideoJobRecord,
    deps: ReadVideoEngineDeps,
) -> ReadVideoJobStatus:
    if job.active_task_id is None:
        return ReadVideoJobStatus.INTERRUPTED
    task = await deps.task_registry.get(job.active_task_id, force_refresh=True)
    if task is not None and task.cancellation_requested_at_ms is not None:
        return ReadVideoJobStatus.CANCELLED
    return ReadVideoJobStatus.INTERRUPTED


async def _execute_stages(
    job: ReadVideoJobRecord,
    *,
    deps: ReadVideoEngineDeps,
    tracker: ReadVideoProgressTracker,
    paths: MediaJobPaths,
    scratch_dir: str,
    preview_start: float,
    token: str,
    heartbeat: asyncio.Task[None],
    terminal_started: asyncio.Event,
    terminal_accepted: asyncio.Event,
) -> ReadVideoPreviewResult | None:
    async def finalize(
        status: ReadVideoJobStatus,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> None:
        async def settle() -> None:
            async with deps.mutation_locks.lock(paths.job_root):
                require_read_video_lease_write(
                    await finalize_with_lease(
                        deps.repository,
                        job.job_id,
                        token,
                        status,
                        deps.clock(),
                        operation_status=deps.task_registry.database_operation_status,
                        error_code=error_code,
                        error_message=error_message,
                    )
                )
                terminal_accepted.set()

        if heartbeat.done():
            await heartbeat
            raise MCPToolError(-32603, "read_video lease heartbeat stopped.")
        terminal_started.set()
        await cancellation_cleanup(settle(), retain_resources_until_complete=True)

    try:
        preview = await run_parse_stages(
            job,
            deps=deps,
            tracker=tracker,
            paths=paths,
            scratch_dir=scratch_dir,
            preview_start_seconds=preview_start,
        )
    except asyncio.CancelledError:
        if not heartbeat.done():
            await finalize(await _cancelled_parse_status(job, deps))
        raise
    except SpeechToTextUnavailableError as exception:
        await finalize(
            ReadVideoJobStatus.FAILED, TRANSCRIPTION_MODEL_UNAVAILABLE_CODE, exception.message
        )
        raise
    except MCPToolError as exception:
        await finalize(ReadVideoJobStatus.FAILED, str(exception.code), exception.message)
        raise
    except Exception as exception:
        coerced = coerce_to_soai_error(
            exception,
            operation=_OPERATION_READ_VIDEO_STAGE_EXECUTION,
        )
        log_exception(
            get_logger(_LOGGER_NAME),
            coerced,
            message="read_video stage execution failed.",
            operation=_OPERATION_READ_VIDEO_STAGE_EXECUTION,
        )
        await finalize(
            ReadVideoJobStatus.FAILED, str(coerced.code), project_public_error(coerced).message
        )
        raise
    await finalize(ReadVideoJobStatus.COMPLETED)
    await deliver_pending_cancellation()
    return preview


async def execute_parse_stages_with_lease_heartbeat(
    job: ReadVideoJobRecord,
    *,
    deps: ReadVideoEngineDeps,
    tracker: ReadVideoProgressTracker,
    paths: MediaJobPaths,
    scratch_dir: str,
    preview_start: float,
    token: str,
) -> ReadVideoPreviewResult | None:
    heartbeat_task = asyncio.create_task(
        tracker.run_lease_heartbeat(),
        name=f"read-video-lease-heartbeat-{job.job_id}",
    )
    terminal_started = asyncio.Event()
    terminal_accepted = asyncio.Event()
    stages_task = asyncio.create_task(
        _execute_stages(
            job,
            deps=deps,
            tracker=tracker,
            paths=paths,
            scratch_dir=scratch_dir,
            preview_start=preview_start,
            token=token,
            heartbeat=heartbeat_task,
            terminal_started=terminal_started,
            terminal_accepted=terminal_accepted,
        ),
        name=f"read-video-parse-stages-{job.job_id}",
    )
    try:
        wait_timeout_seconds = resolve_read_video_lease_ttl_ms(deps.config) / 1000.0
        while True:
            done, _ = await asyncio.wait(
                (heartbeat_task, stages_task),
                return_when=asyncio.FIRST_COMPLETED,
                timeout=wait_timeout_seconds,
            )
            if not done:
                continue
            if heartbeat_task in done:
                if not terminal_started.is_set():
                    await heartbeat_task
                    raise MCPToolError(-32603, "read_video lease heartbeat stopped.")
                if terminal_accepted.is_set():
                    return await stages_task
                settled, _ = await asyncio.wait((stages_task,), timeout=wait_timeout_seconds)
                if not settled:
                    continue
                if not terminal_accepted.is_set():
                    await heartbeat_task
                    raise MCPToolError(-32603, "read_video lease heartbeat stopped.")
            if stages_task in done or stages_task.done():
                return await stages_task
    finally:
        await cancellation_cleanup(
            cancel_and_await((stages_task, heartbeat_task), task_label="read_video parse tasks"),
            retain_resources_until_complete=True,
        )
        await deliver_pending_cancellation()
