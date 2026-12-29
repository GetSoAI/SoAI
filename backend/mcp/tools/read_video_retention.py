"""SoAI - MCP read_video expired-job artifact retention sweep [backend/mcp/tools/read_video_retention.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from typing import TYPE_CHECKING

from core.concurrency.cancellation_cleanup import cancellation_cleanup, deliver_pending_cancellation
from core.concurrency.joined_thread_call import run_joined_thread_call
from core.errors.exception_coercion import coerce_to_soai_error
from core.errors.exception_logging import log_exception
from core.errors.recoverable_exceptions import RECOVERABLE_EXCEPTIONS
from core.filesystem.directory_removal import remove_directory_tree_if_present
from core.logging.trace import get_logger
from core.media.job_storage import build_media_job_paths
from mcp.tools.read_video_engine_lease import has_live_lease

if TYPE_CHECKING:
    from core.media.job_storage import MediaJobPaths
    from mcp.tools.read_video_engine_types import ReadVideoEngineDeps

__all__ = ("cleanup_expired_jobs",)

_LOGGER_NAME = "SoAI.mcp.tools.read_video.retention"
_OPERATION_READ_VIDEO_RETENTION = "mcp.tools.read_video.retention"


async def _expire_job(
    deps: ReadVideoEngineDeps, job_id: str, paths: MediaJobPaths, now_ms: int
) -> None:
    await run_joined_thread_call(
        remove_directory_tree_if_present,
        paths.job_root,
        task_name="expire-read-video-job",
        pool=deps.file_content_pool,
        retain_resources_until_complete=True,
        preserve_cancellation_requests=True,
    )
    await deps.repository.delete_job(job_id, now_ms)


async def cleanup_expired_jobs(deps: ReadVideoEngineDeps, *, limit: int) -> None:
    try:
        now_ms = deps.clock()
        expired = await deps.repository.list_expired_jobs(now_ms, limit)
        for job in expired:
            paths = await build_media_job_paths(deps.app_config, "read-video", job.job_id)
            async with deps.mutation_locks.lock(paths.job_root):
                current = await deps.repository.get_job_by_id(job.job_id)
                now_ms = deps.clock()
                if current is None or current.expires_at_ms >= now_ms:
                    continue
                if has_live_lease(current, now_ms):
                    continue
                await cancellation_cleanup(
                    _expire_job(deps, job.job_id, paths, now_ms),
                    retain_resources_until_complete=True,
                )
                await deliver_pending_cancellation()
    except RECOVERABLE_EXCEPTIONS as exception:
        coerced = coerce_to_soai_error(
            exception,
            operation=_OPERATION_READ_VIDEO_RETENTION,
        )
        log_exception(
            get_logger(_LOGGER_NAME),
            coerced,
            message="read_video retention sweep failed.",
            operation=_OPERATION_READ_VIDEO_RETENTION,
        )
